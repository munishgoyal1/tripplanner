#!/usr/bin/env pwsh
[CmdletBinding(SupportsShouldProcess)]
param(
    [Parameter(Mandatory)][string]$ConfigPath,
    [Parameter(Mandatory)][ValidateSet("preflight", "inventory", "provision", "data", "validate", "cutover", "retire")][string]$Phase,
    [Parameter(Mandatory)][string]$RunId,
    [Parameter(Mandatory)][string]$EvidenceDirectory,
    [string]$Approval = "",
    [switch]$AllowMapsBillingError
)

$ErrorActionPreference = "Stop"
$migrationRoot = Split-Path -Parent $PSScriptRoot
$repoRoot = Resolve-Path (Join-Path $migrationRoot "../..")
. "$migrationRoot/common.ps1"
. "$repoRoot/infra/deployment-common.ps1"

$config = Read-MigrationConfig -Path $ConfigPath
$azure = $config.azure
$source = $azure.source
$target = $azure.target
$smokeResult = if ($AllowMapsBillingError) { "passed; Google Maps billing error accepted" } else { "passed" }
$cosmosDatabases = @($azure.cosmosDatabases)
if ($cosmosDatabases.Count -eq 0) {
    throw "azure.cosmosDatabases must explicitly list the hosted databases to migrate."
}
if ($cosmosDatabases -contains "tripplanner-local") {
    throw "azure.cosmosDatabases must not include tripplanner-local; local development uses the Cosmos emulator."
}
$requiredProviders = @(
    "Microsoft.App", "Microsoft.CognitiveServices", "Microsoft.Communication",
    "Microsoft.DocumentDB", "Microsoft.Insights", "Microsoft.OperationalInsights",
    "Microsoft.ManagedIdentity"
)

function Get-AzureJson {
    param([Parameter(Mandatory)][string[]]$Arguments, [Parameter(Mandatory)][string]$Description, [string]$AzureConfigDirectory = "")
    $raw = Invoke-CheckedCommand -Executable "az" -Arguments ($Arguments + @("--output", "json")) -Description $Description -Capture -AzureConfigDirectory $AzureConfigDirectory
    if ([string]::IsNullOrWhiteSpace($raw)) { return @() }
    return $raw | ConvertFrom-Json
}

function Assert-AzureIdentity {
    foreach ($side in @("source", "target")) {
        $expected = $azure.$side
        $directory = [Environment]::GetEnvironmentVariable("TRIPPLANNER_MIGRATION_$($side.ToUpper())_AZURE_CONFIG_DIR")
        $accounts = @(Get-AzureJson -Description "list $side Azure subscriptions" `
            -Arguments @("account", "list", "--all") -AzureConfigDirectory $directory)
        Assert-ConfiguredValue "azure.$side.account" $expected.account
        Assert-ConfiguredValue "azure.$side.tenantId" $expected.tenantId
        Assert-ConfiguredValue "azure.$side.subscriptionId" $expected.subscriptionId
            $matchingAccounts = @($accounts | Where-Object {
            $_.id -eq $expected.subscriptionId -and $_.tenantId -eq $expected.tenantId
        })
            if ($matchingAccounts.Count -ne 1) {
            throw "Azure $side subscription $($expected.subscriptionId) in tenant $($expected.tenantId) is not available to the CLI."
        }
            if ($matchingAccounts[0].user.name -ine $expected.account) {
                throw "Azure $side subscription resolves to '$($matchingAccounts[0].user.name)', expected '$($expected.account)'."
        }
    }
    if ($source.subscriptionId -eq $target.subscriptionId) {
        throw "Source and target must be different Azure subscriptions for this migration workflow."
    }
    if (@($source.account, $target.account) -icontains "mugoy@microsoft.com") {
        throw "The prohibited work identity must not appear in migration configuration."
    }
}

function Get-SourceResources {
    return @(Get-AzureJson -Description "inventory source Azure resources" -Arguments @(
        "resource", "list", "--subscription", $source.subscriptionId,
        "--query", "[].{id:id,name:name,type:type,resourceGroup:resourceGroup,location:location,sku:sku,tags:tags}"
    ))
}

function Assert-SourceScopeComplete {
    $resources = @(Get-SourceResources)
    $outside = @($resources | Where-Object { $_.resourceGroup -notin @($source.resourceGroups) })
    if ($outside.Count -gt 0) {
        $summary = $outside | ForEach-Object { "$($_.resourceGroup)/$($_.name) [$($_.type)]" }
        if ($azure.preserveSource -eq $true -and $Phase -ne "retire") {
            # Nothing is retired from a preserved source, so unrelated projects may stay in it.
            Write-Warning "Not migrated (outside azure.source.resourceGroups): $($summary -join '; ')"
            return
        }
        throw "Source subscription has resources outside the retirement allowlist: $($summary -join '; '). Add them explicitly or migrate them separately."
    }
}

function Get-CosmosDatabases {
    param($Coordinates)
    $available = @(Get-AzureJson -Description "list Cosmos databases" -Arguments @(
        "cosmosdb", "sql", "database", "list", "--subscription", $Coordinates.subscriptionId,
        "--resource-group", $Coordinates.cosmosResourceGroup,
        "--account-name", $Coordinates.cosmosAccount, "--query", "[].name"
    ))
    $missing = @($cosmosDatabases | Where-Object { $_ -notin $available })
    if ($missing.Count -gt 0) {
        throw "Configured Cosmos databases are missing from $($Coordinates.cosmosAccount): $($missing -join ', ')."
    }
    return @($cosmosDatabases)
}

function Invoke-CosmosCopy {
    param([Parameter(Mandatory)][string]$Database, [switch]$VerifyOnly, [switch]$DryRun)
    $arguments = @(
        (Join-Path $repoRoot "scripts/cosmos_copy.py"),
        "--src-subscription", $source.subscriptionId,
        "--src-resource-group", $source.cosmosResourceGroup,
        "--src-account", $source.cosmosAccount, "--src-db", $Database,
        "--dst-subscription", $target.subscriptionId,
        "--dst-resource-group", $target.cosmosResourceGroup,
        "--dst-account", $target.cosmosAccount, "--dst-db", $Database,
        "--all-containers", "--workers", "8", "--json"
    )
    foreach ($mapping in @(@("src", "SOURCE"), @("dst", "TARGET"))) {
        $directory = [Environment]::GetEnvironmentVariable("TRIPPLANNER_MIGRATION_$($mapping[1])_AZURE_CONFIG_DIR")
        if ($directory) { $arguments += @("--$($mapping[0])-azure-config-dir", $directory) }
    }
    if (-not ($VerifyOnly -or $DryRun)) {
        $backupName = "target-before-$Database-$(Get-Date -Format 'yyyyMMddHHmmssfff')"
        $arguments += @("--target-backup-dir", (Join-Path $EvidenceDirectory $backupName))
    }
    if ($VerifyOnly) { $arguments += "--verify-only" }
    elseif ($DryRun) { $arguments += "--dry-run" }
    else {
        if ($target.matchSourceTtl -eq $true) { $arguments += "--match-target-ttl" }
    }
    if ($target.keepTargetOnlyItems -eq $true) { $arguments += "--keep-target-only" }
    Invoke-CheckedCommand -Executable (Get-MigrationPython $repoRoot) `
        -Arguments $arguments -Description "Cosmos $Database migration"
}

function Get-TargetAppUrl {
    param([Parameter(Mandatory)]$App)
    return "https://management.azure.com/subscriptions/$($target.subscriptionId)/resourceGroups/$($App.resourceGroup)/providers/Microsoft.App/containerApps/$($App.appName)"
}

function Get-TargetAppState {
    param([Parameter(Mandatory)]$App)
    # Write-Host in Invoke-CheckedCommand is not captured, so only the state is returned.
    return Invoke-CheckedCommand "az" @("rest", "--method", "get",
        "--url", "$(Get-TargetAppUrl $App)?api-version=2025-01-01",
        "--query", "properties.runningStatus", "--output", "tsv") "read $($App.appName) state" -Capture
}

function Start-TargetApp {
    param([Parameter(Mandatory)]$App)
    # The CLI has no `containerapp start`. A reused app may have been stopped at an earlier
    # cutover, and deploying a new revision does not start it.
    if ((Get-TargetAppState $App) -eq "Running") { return }
    Invoke-CheckedCommand "az" @("rest", "--method", "post",
        "--url", "$(Get-TargetAppUrl $App)/start?api-version=2025-01-01") "start $($App.appName)"
}

function Add-TargetDomains {
    param([Parameter(Mandatory)]$App)
    # Azure issues a managed certificate only for a hostname already on an app, and the domain
    # deployment creates the certificates first. Attach the names while the source still serves,
    # reusing any issued certificate so HTTPS works as soon as DNS moves.
    $url = Get-TargetAppUrl $App
    $environmentId = Invoke-CheckedCommand "az" @("rest", "--method", "get", "--url", "$url`?api-version=2025-01-01",
        "--query", "properties.managedEnvironmentId", "--output", "tsv") "read target environment" -Capture
    $certificates = @(Get-AzureJson -Description "list target certificates" -Arguments @("rest", "--method", "get",
        "--url", "https://management.azure.com$environmentId/managedCertificates?api-version=2025-01-01",
        "--query", "value[?properties.provisioningState=='Succeeded'].{id:id,name:properties.subjectName}"))
    $domains = @(foreach ($name in @($azure.dns.apex, $azure.dns.www)) {
        $certificate = $certificates | Where-Object { $_.name -eq $name } | Select-Object -First 1
        if ($certificate) { @{ name = $name; bindingType = "SniEnabled"; certificateId = $certificate.id } }
        else { @{ name = $name; bindingType = "Disabled" } }
    })
    Invoke-CheckedCommand "az" @("containerapp", "update", "--subscription", $target.subscriptionId,
        "--resource-group", $App.resourceGroup, "--name", $App.appName, "--output", "none",
        "--set-env-vars", "OAUTH_REDIRECT_BASE=https://$($azure.dns.apex)/api") "set production callback"
    $body = @{ properties = @{ configuration = @{ ingress = @{ customDomains = $domains } } } } | ConvertTo-Json -Depth 8 -Compress
    Invoke-CheckedCommand "az" @("rest", "--method", "patch", "--url", "$url`?api-version=2025-01-01",
        "--headers", "Content-Type=application/json", "--body", $body, "--output", "none") "attach production domains"
    foreach ($attempt in 1..24) {
        $state = Get-AzureJson -Description "read attached domains" -Arguments @("rest", "--method", "get",
            "--url", "$url`?api-version=2025-01-01",
            "--query", "{state:properties.provisioningState,names:properties.configuration.ingress.customDomains[].name}")
        if ($state.state -eq "Failed") { throw "Azure could not attach the production domains." }
        if ($state.state -eq "Succeeded" -and @($domains.name | Where-Object { $_ -notin @($state.names) }).Count -eq 0) { return }
        Start-Sleep -Seconds 5
    }
    throw "Timed out attaching the production domains."
}

function Stop-SourceServing {
    $allowedResourceGroups = @($source.resourceGroups)
    $apps = @(Get-AzureJson -Description "list source apps" -Arguments @(
        "resource", "list", "--subscription", $source.subscriptionId,
        "--query", "[?type=='Microsoft.App/containerApps'].{id:id,name:name,resourceGroup:resourceGroup}"
    ) | Where-Object { $_.resourceGroup -in $allowedResourceGroups })
    foreach ($app in $apps) {
        Invoke-CheckedCommand -Executable "az" -Description "stop source Container App" -Arguments @(
            "rest", "--method", "post", "--url", "https://management.azure.com$($app.id)/stop?api-version=2025-01-01"
        )
    }
    $jobs = @(Get-AzureJson -Description "list source jobs" -Arguments @(
        "resource", "list", "--subscription", $source.subscriptionId,
        "--query", "[?type=='Microsoft.App/jobs'].{id:id,name:name,resourceGroup:resourceGroup}"
    ) | Where-Object { $_.resourceGroup -in $allowedResourceGroups })
    foreach ($job in $jobs) {
        Invoke-CheckedCommand -Executable "az" -Description "make source job manual" -Arguments @(
            "resource", "update", "--ids", $job.id, "--api-version", "2025-01-01",
            "--remove", "properties.configuration.scheduleTriggerConfig",
            "--set", "properties.configuration.triggerType=Manual",
            "properties.configuration.manualTriggerConfig.parallelism=1",
            "properties.configuration.manualTriggerConfig.replicaCompletionCount=1",
            "--output", "none"
        )
        $executions = @(Get-AzureJson -Description "list running source job executions" -Arguments @(
            "containerapp", "job", "execution", "list", "--subscription", $source.subscriptionId,
            "--resource-group", $job.resourceGroup, "--name", $job.name,
            "--query", "[?properties.status=='Running'].name"
        ))
        foreach ($execution in $executions) {
            Invoke-CheckedCommand "az" @(
                "containerapp", "job", "stop", "--subscription", $source.subscriptionId,
                "--resource-group", $job.resourceGroup, "--name", $job.name,
                "--job-execution-name", $execution, "--output", "none"
            ) "stop source job execution $execution"
        }
    }
}

if ($Phase -eq 'retire') { Assert-SourceRetirementAllowed $azure }
$env:TRIPPLANNER_MIGRATION_SOURCE_SUBSCRIPTION = $source.subscriptionId
$env:TRIPPLANNER_MIGRATION_TARGET_SUBSCRIPTION = $target.subscriptionId
$oldAzureConfigDirectory = $env:AZURE_CONFIG_DIR
try {
if ($env:TRIPPLANNER_MIGRATION_TARGET_AZURE_CONFIG_DIR) {
    $env:AZURE_CONFIG_DIR = $env:TRIPPLANNER_MIGRATION_TARGET_AZURE_CONFIG_DIR
}
Assert-CommandAvailable "az"
Assert-AzureIdentity

switch ($Phase) {
    "preflight" {
        Assert-SourceScopeComplete
        Assert-ConfiguredValue "azure.imageTag" $azure.imageTag
        Assert-ConfiguredValue "azure.target.cosmosAccount" $target.cosmosAccount
        foreach ($environment in @("local", "canary", "prod")) {
            if ($environment -ne "local") {
                $secretFile = Join-Path $repoRoot ([string]$azure.sourceSecretFiles.$environment)
                if (-not (Test-Path $secretFile)) {
                    $secretFile = Join-Path (Get-PrimaryRepoRoot) (Split-Path -Leaf $secretFile)
                }
                if (-not (Test-Path $secretFile)) { throw "Required secret overlay not found: $secretFile" }
            }
            Assert-ConfiguredValue "azure.target.hosted.$environment.openAiAccount" $target.hosted.$environment.openAiAccount
            Assert-ConfiguredValue "azure.target.hosted.$environment.openAiDeployment" $target.hosted.$environment.openAiDeployment
            Assert-ConfiguredValue "azure.target.hosted.$environment.openAiModel" $target.hosted.$environment.openAiModel
            Assert-ConfiguredValue "azure.target.hosted.$environment.openAiModelVersion" $target.hosted.$environment.openAiModelVersion
        }
        $providers = @(Get-AzureJson -Description "inspect target providers" -Arguments @(
            "provider", "list", "--subscription", $target.subscriptionId,
            "--query", "[?namespace=='$($requiredProviders -join "' || namespace=='")'].{namespace:namespace,state:registrationState}"
        ))
        $freeTier = @(Get-AzureJson -Description "inspect target Cosmos free tier" -Arguments @(
            "cosmosdb", "list", "--subscription", $target.subscriptionId,
            "--query", "[?enableFreeTier].{name:name,resourceGroup:resourceGroup}"
        ))
        if ($freeTier.Count -gt 0 -and $target.cosmosAccount -notin @($freeTier.name)) {
            throw "Target subscription already has another Cosmos lifetime free-tier account."
        }
        Write-MigrationCheckpoint -EvidenceDirectory $EvidenceDirectory -Name "preflight" -Value ([ordered]@{
            sourceSubscription = $source.subscriptionId
            targetSubscription = $target.subscriptionId
            providers = $providers
            targetFreeTierAccounts = $freeTier
        })
    }
    "inventory" {
        Assert-MigrationCheckpoint $EvidenceDirectory "preflight"
        $sourceResources = @(Get-SourceResources)
        $targetResources = @(Get-AzureJson -Description "inventory target Azure resources" -Arguments @(
            "resource", "list", "--subscription", $target.subscriptionId,
            "--query", "[].{id:id,name:name,type:type,resourceGroup:resourceGroup,location:location,sku:sku,tags:tags}"
        ))
        $roles = @(Get-AzureJson -Description "inventory source role assignments" -Arguments @(
            "role", "assignment", "list", "--subscription", $source.subscriptionId, "--all"
        ))
        $databases = @(Get-CosmosDatabases ([pscustomobject]@{
            subscriptionId = $source.subscriptionId
            cosmosResourceGroup = $source.cosmosResourceGroup
            cosmosAccount = $source.cosmosAccount
        }))
        $containers = [ordered]@{}
        foreach ($database in $databases) {
            $containers[$database] = @(Get-AzureJson -Description "inventory $database containers" -Arguments @(
                "cosmosdb", "sql", "container", "list", "--subscription", $source.subscriptionId,
                "--resource-group", $source.cosmosResourceGroup, "--account-name", $source.cosmosAccount,
                "--database-name", $database,
                "--query", "[].{name:name,partitionKey:resource.partitionKey,defaultTtl:resource.defaultTtl}"
            ))
        }
        Write-MigrationJson (Join-Path $EvidenceDirectory "source-resources.json") $sourceResources
        Write-MigrationJson (Join-Path $EvidenceDirectory "target-resources-before.json") $targetResources
        Write-MigrationJson (Join-Path $EvidenceDirectory "source-role-assignments.json") $roles
        Write-MigrationJson (Join-Path $EvidenceDirectory "source-cosmos-schema.json") $containers
        Write-MigrationCheckpoint $EvidenceDirectory "inventory" ([ordered]@{
            sourceResources = $sourceResources.Count
            targetResourcesBefore = $targetResources.Count
            cosmosDatabases = $databases
        })
    }
    "provision" {
        Assert-MigrationCheckpoint $EvidenceDirectory "inventory"
        Assert-Approval $Approval "APPROVE_TARGET_PROVISIONING" "Azure target provisioning"
        if ($WhatIfPreference) { Write-Host "Would provision the Azure target estate."; break }
        foreach ($provider in $requiredProviders) {
            Invoke-CheckedCommand "az" @("provider", "register", "--subscription", $target.subscriptionId, "--namespace", $provider, "--wait") "register $provider"
        }
        & (Join-Path $repoRoot "infra/deploy-data.ps1") -SubscriptionId $target.subscriptionId `
            -Location $target.location -ResourceGroup $target.cosmosResourceGroup -AccountName $target.cosmosAccount `
            -DryRun:$WhatIfPreference
        if (-not $WhatIfPreference) {
            foreach ($environment in @("local", "canary", "prod")) {
                $hosted = $target.hosted.$environment
                & (Join-Path $repoRoot "infra/provision-aoai.ps1") -Environment $environment `
                    -SubscriptionId $target.subscriptionId -ResourceGroup "rg-tripplanner-$environment" `
                    -Location $target.location -AccountName $hosted.openAiAccount `
                    -DeploymentName $hosted.openAiDeployment -SkuName $hosted.openAiSku `
                    -Capacity $hosted.openAiCapacity `
                    -ModelName $hosted.openAiModel -ModelVersion $hosted.openAiModelVersion
            }
            $communications = $target.communications
            Invoke-CheckedCommand "az" @(
                "deployment", "group", "create", "--subscription", $target.subscriptionId,
                "--resource-group", "rg-tripplanner-canary",
                "--name", "tripplanner-communications",
                "--template-file", (Join-Path $PSScriptRoot "communications.bicep"),
                "--parameters", "communicationServiceName=$($communications.serviceName)",
                "emailServiceName=$($communications.emailServiceName)", "--output", "none"
            ) "deploy target Communication Services"
            foreach ($environment in @("canary", "prod")) {
                & (Join-Path $PSScriptRoot "Deploy-TargetEnvironment.ps1") `
                    -ConfigPath $ConfigPath -Environment $environment -EvidenceDirectory $EvidenceDirectory
            }
            $canary = Get-Content (Join-Path $EvidenceDirectory "target-canary.json") -Raw | ConvertFrom-Json
            Start-TargetApp $canary
            $prod = Get-Content (Join-Path $EvidenceDirectory "target-prod.json") -Raw | ConvertFrom-Json
            $prodJobs = @(Get-AzureJson -Description "list target production jobs" -Arguments @(
                "resource", "list", "--subscription", $target.subscriptionId,
                "--resource-group", "rg-tripplanner-prod",
                "--query", "[?type=='Microsoft.App/jobs'].id"
            ))
            foreach ($jobId in $prodJobs) {
                Invoke-CheckedCommand "az" @(
                    "resource", "update", "--ids", $jobId, "--api-version", "2025-01-01",
                    "--remove", "properties.configuration.scheduleTriggerConfig",
                    "--set", "properties.configuration.triggerType=Manual",
                    "properties.configuration.manualTriggerConfig.parallelism=1",
                    "properties.configuration.manualTriggerConfig.replicaCompletionCount=1",
                    "--output", "none"
                ) "suspend target production job before cutover"
            }
            # A stopped app already serves nothing; cutover starts it.
            $prodRevisions = if ((Get-TargetAppState $prod) -eq "Stopped") { @() } else { @(Get-AzureJson -Description "list active target production revisions" -Arguments @(
                "containerapp", "revision", "list", "--subscription", $target.subscriptionId,
                "--resource-group", $prod.resourceGroup, "--name", $prod.appName,
                "--query", "[?properties.active].name"
            )) }
            foreach ($revision in $prodRevisions) {
                Invoke-CheckedCommand "az" @(
                    "containerapp", "revision", "deactivate", "--subscription", $target.subscriptionId,
                    "--resource-group", $prod.resourceGroup, "--name", $prod.appName,
                    "--revision", $revision, "--output", "none"
                ) "deactivate target production revision before data cutover"
            }
            $guardrails = Get-Content (Join-Path $repoRoot "infra/billing-guardrails.json") -Raw | ConvertFrom-Json
            $guardrails.alertEmail = $target.failureAlertEmail
            $guardrails.azure.subscriptionId = $target.subscriptionId
            $guardrails.azure.tenantId = $target.tenantId
            $guardrails.azure.operatorAccount = $target.account
            $targetGuardrails = Join-Path $EvidenceDirectory "target-billing-guardrails.json"
            Write-MigrationJson $targetGuardrails $guardrails
            & (Join-Path $repoRoot "infra/azure/apply-billing-guardrails.ps1") -ConfigPath $targetGuardrails
            if ($LASTEXITCODE -ne 0) { throw "Target Azure billing guardrails failed." }
            & (Join-Path $repoRoot "infra/azure/deploy-budget-cutoff.ps1") `
                -ConfigPath $targetGuardrails -InstallDependencies
            if ($LASTEXITCODE -ne 0) { throw "Target Azure budget cutoff deployment failed." }
            Write-MigrationCheckpoint $EvidenceDirectory "provision" ([ordered]@{
                targetProductionUrl = $prod.url
                billingGuardrails = "alerts-and-cutoff-applied"
            })
        }
    }
    "data" {
        if (-not $WhatIfPreference) {
            Assert-MigrationCheckpoint $EvidenceDirectory "provision"
            Assert-Approval $Approval "APPROVE_DATA_COPY" "Initial Azure data copy"
        }
        if ($WhatIfPreference) {
            foreach ($database in $cosmosDatabases) { Invoke-CosmosCopy -Database $database -DryRun }
            break
        }
        $databases = @(Get-CosmosDatabases ([pscustomobject]@{
            subscriptionId = $source.subscriptionId
            cosmosResourceGroup = $source.cosmosResourceGroup
            cosmosAccount = $source.cosmosAccount
        }))
        foreach ($database in $databases) { Invoke-CosmosCopy -Database $database }
        Write-MigrationCheckpoint $EvidenceDirectory "data" ([ordered]@{ databases = $databases; verification = "exact-content" })
    }
    "validate" {
        Assert-MigrationCheckpoint $EvidenceDirectory "data"
        $canary = Get-Content (Join-Path $EvidenceDirectory "target-canary.json") -Raw | ConvertFrom-Json
        & (Join-Path $repoRoot "infra/smoke-hosted.ps1") -Environment canary `
            -BaseUrl $canary.url -ExpectedOAuthCallback "$($canary.oauthRedirectBase)/auth/callback/google" `
            -AllowMapsBillingError:$AllowMapsBillingError
        if ($LASTEXITCODE -ne 0) { throw "Target canary smoke failed." }
        foreach ($database in @(Get-CosmosDatabases ([pscustomobject]@{
            subscriptionId = $source.subscriptionId
            cosmosResourceGroup = $source.cosmosResourceGroup
            cosmosAccount = $source.cosmosAccount
        }))) { Invoke-CosmosCopy -Database $database -VerifyOnly }
        Write-MigrationCheckpoint $EvidenceDirectory "validate" ([ordered]@{ canaryUrl = $canary.url; smoke = $smokeResult; data = "verified" })
    }
    "cutover" {
        Assert-MigrationCheckpoint $EvidenceDirectory "validate"
        Assert-Approval $Approval "APPROVE_CLOUD_CUTOVER" "Azure production cutover"
        Assert-ConfiguredValue "azure.dns.cutoverHook" $azure.dns.cutoverHook
        if (-not (Test-Path $azure.dns.cutoverHook)) { throw "DNS cutover hook not found: $($azure.dns.cutoverHook)" }
        if ($WhatIfPreference) { Write-Host "Would freeze source serving, take the final backup, copy data, change DNS, and bind domains."; break }
        $prod = Get-Content (Join-Path $EvidenceDirectory "target-prod.json") -Raw | ConvertFrom-Json
        Add-TargetDomains $prod
        Stop-SourceServing
        $backupDirectory = Join-Path $EvidenceDirectory "final-prod-backup"
        $backupArgs = @(
            (Join-Path $repoRoot "scripts/cosmos_copy.py"), "--export-only", "--all-containers",
            "--src-subscription", $source.subscriptionId,
            "--src-resource-group", $source.cosmosResourceGroup,
            "--src-account", $source.cosmosAccount, "--src-db", "tripplanner-prod",
            "--backup-dir", $backupDirectory, "--json"
        )
        if ($env:TRIPPLANNER_MIGRATION_SOURCE_AZURE_CONFIG_DIR) {
            $backupArgs += @("--src-azure-config-dir", $env:TRIPPLANNER_MIGRATION_SOURCE_AZURE_CONFIG_DIR)
        }
        Invoke-CheckedCommand (Get-MigrationPython $repoRoot) $backupArgs "export final production backup"
        foreach ($database in @(Get-CosmosDatabases ([pscustomobject]@{
            subscriptionId = $source.subscriptionId
            cosmosResourceGroup = $source.cosmosResourceGroup
            cosmosAccount = $source.cosmosAccount
        }))) { Invoke-CosmosCopy -Database $database }
        Start-TargetApp $prod
        & $azure.dns.cutoverHook -TargetHostname ([uri]$prod.url).Host -Apex $azure.dns.apex -Www $azure.dns.www
        if ($LASTEXITCODE -ne 0) { throw "DNS cutover hook failed." }
        & (Join-Path $PSScriptRoot "Deploy-TargetEnvironment.ps1") `
            -ConfigPath $ConfigPath -Environment prod -EvidenceDirectory $EvidenceDirectory -BindDomains
        & (Join-Path $repoRoot "infra/smoke-hosted.ps1") -Environment production `
            -BaseUrl $prod.url -BrowserBaseUrl "https://$($azure.dns.apex)" `
            -ExpectedOAuthCallback "https://$($azure.dns.apex)/api/auth/callback/google" `
            -AllowMapsBillingError:$AllowMapsBillingError
        if ($LASTEXITCODE -ne 0) { throw "Target production smoke failed after cutover." }
        Write-MigrationCheckpoint $EvidenceDirectory "cutover" ([ordered]@{ targetUrl = $prod.url; backup = $backupDirectory; smoke = $smokeResult })
    }
    "retire" {
        Assert-SourceRetirementAllowed $azure
        Assert-MigrationCheckpoint $EvidenceDirectory "cutover"
        Assert-Approval $Approval "APPROVE_SOURCE_RETIREMENT" "Azure source retirement"
        Assert-SourceScopeComplete
        if ($WhatIfPreference) { Write-Host "Would stop and delete the allowlisted Azure source resource groups."; break }
        Stop-SourceServing
        if (-not [bool]$azure.deleteSourceResourceGroupsOnRetire) {
            throw "Disabling services does not stop fixed Azure charges. Set deleteSourceResourceGroupsOnRetire=true after accepting irreversible deletion."
        }
        foreach ($resourceGroup in @($source.resourceGroups)) {
            Invoke-CheckedCommand "az" @(
                "group", "delete", "--subscription", $source.subscriptionId,
                "--name", $resourceGroup, "--yes"
            ) "delete source resource group $resourceGroup"
        }
        $remaining = @(Get-SourceResources)
        if ($remaining.Count -ne 0) { throw "Source subscription still contains $($remaining.Count) resource(s)." }
        Write-MigrationCheckpoint $EvidenceDirectory "retire" ([ordered]@{
            remainingResources = 0
            manualAction = "Cancel the empty source subscription in Azure billing to close the account boundary."
        })
    }
}
} finally {
    $env:AZURE_CONFIG_DIR = $oldAzureConfigDirectory
}
