#!/usr/bin/env pwsh
[CmdletBinding(SupportsShouldProcess)]
param(
    [Parameter(Mandatory)][string]$ConfigPath,
    [Parameter(Mandatory)][ValidateSet("canary", "prod")][string]$Environment,
    [Parameter(Mandatory)][string]$EvidenceDirectory,
    [switch]$BindDomains
)

$ErrorActionPreference = "Stop"
$migrationRoot = Split-Path -Parent $PSScriptRoot
$repoRoot = Resolve-Path (Join-Path $migrationRoot "../..")
. "$migrationRoot/common.ps1"
. "$repoRoot/infra/deployment-common.ps1"

$config = Read-MigrationConfig -Path $ConfigPath
$azure = $config.azure
$target = $azure.target
$environmentConfig = $target.hosted.$Environment
$resourceGroup = "rg-tripplanner-$Environment"
$prefix = if ($Environment -eq "prod") { "prod" } else { "canary" }
$profile = Join-Path $repoRoot "config/environments/$Environment.env"
$secretFile = Join-Path $repoRoot ([string]$azure.sourceSecretFiles.$Environment)
$parametersFile = Join-Path $repoRoot "infra/$Environment.bicepparam"
$templateFile = Join-Path $repoRoot "infra/main.bicep"

Import-DeploymentEnvironment -Path $profile
Import-DeploymentEnvironment -Path $secretFile
$env:TRIPPLANNER_MIGRATION_SOURCE_SUBSCRIPTION = $azure.source.subscriptionId
$env:TRIPPLANNER_MIGRATION_TARGET_SUBSCRIPTION = $target.subscriptionId

function Get-AppEnvironment {
    param([Parameter(Mandatory)][string]$AppId)
    $raw = Invoke-CheckedCommand -Executable "az" -Capture -Description "read app settings" -Arguments @(
        "rest", "--method", "get", "--url", "https://management.azure.com$AppId`?api-version=2025-01-01",
        "--query", "properties.template.containers[0].env", "--output", "json"
    )
    return @($raw | ConvertFrom-Json)
}

# The local overlays can lag the running app, and main.bicep silently omits a secret whose
# value is empty. Take secrets from the live source app; values stay in process memory.
$sourceAppIds = @((Invoke-CheckedCommand -Executable "az" -Capture -Description "find source $Environment app" -Arguments @(
    "resource", "list", "--subscription", $azure.source.subscriptionId, "--resource-group", $resourceGroup,
    "--resource-type", "Microsoft.App/containerApps", "--query", "[].id", "--output", "tsv"
)) -split "\r?\n" | Where-Object { $_ })
if ($sourceAppIds.Count -ne 1) { throw "Expected one source $Environment app; found $($sourceAppIds.Count)." }
$sourceEnvironment = @(Get-AppEnvironment $sourceAppIds[0])
$secretsRaw = Invoke-CheckedCommand -Executable "az" -Capture -Description "read source $Environment secrets" -Arguments @(
    "rest", "--method", "post", "--url", "https://management.azure.com$($sourceAppIds[0])/listSecrets?api-version=2025-01-01",
    "--output", "json"
)
$sourceSecrets = @{}
foreach ($secret in @(($secretsRaw | ConvertFrom-Json).value)) { $sourceSecrets[$secret.name] = $secret.value }
$secretsRaw = $null
foreach ($entry in @($sourceEnvironment | Where-Object { $_.secretRef })) {
    $value = [string]$sourceSecrets[$entry.secretRef]
    if ([string]::IsNullOrWhiteSpace($value)) { throw "Source secret for $($entry.name) could not be read." }
    [Environment]::SetEnvironmentVariable($entry.name, $value, "Process")
}
$sourceSecrets = $null

$openAiKey = Invoke-CheckedCommand -Executable "az" -Capture -Description "read target OpenAI key" -Arguments @(
    "cognitiveservices", "account", "keys", "list",
    "--subscription", $target.subscriptionId,
    "--resource-group", $resourceGroup,
    "--name", $environmentConfig.openAiAccount,
    "--query", "key1", "--output", "tsv"
)
$openAiEndpoint = Invoke-CheckedCommand -Executable "az" -Capture -Description "read target OpenAI endpoint" -Arguments @(
    "cognitiveservices", "account", "show",
    "--subscription", $target.subscriptionId,
    "--resource-group", $resourceGroup,
    "--name", $environmentConfig.openAiAccount,
    "--query", "properties.endpoint", "--output", "tsv"
)
$env:AZURE_OPENAI_API_KEY = $openAiKey
$env:AZURE_OPENAI_ENDPOINT = $openAiEndpoint
$env:AZURE_OPENAI_DEPLOYMENT = [string]$environmentConfig.openAiDeployment
$env:COSMOS_ACCOUNT_NAME = [string]$target.cosmosAccount
$env:COSMOS_RESOURCE_GROUP = [string]$target.cosmosResourceGroup
$env:COSMOS_DATABASE = "tripplanner-$Environment"
$communication = $target.communications
$communicationId = "/subscriptions/$($target.subscriptionId)/resourceGroups/rg-tripplanner-canary/providers/Microsoft.Communication/communicationServices/$($communication.serviceName)"
$connectionString = Invoke-CheckedCommand -Executable "az" -Capture -Description "read target Communication Services key" -Arguments @(
    "rest", "--method", "post",
    "--url", "https://management.azure.com$communicationId/listKeys?api-version=2023-04-01",
    "--query", "primaryConnectionString", "--output", "tsv"
)
$senderDomain = Invoke-CheckedCommand -Executable "az" -Capture -Description "read target email sender domain" -Arguments @(
    "deployment", "group", "show", "--subscription", $target.subscriptionId,
    "--resource-group", "rg-tripplanner-canary", "--name", "tripplanner-communications",
    "--query", "properties.outputs.senderDomain.value", "--output", "tsv"
)
$env:AZURE_COMMUNICATION_CONNECTION_STRING = $connectionString
$env:AZURE_COMMUNICATION_EMAIL_SENDER = "DoNotReply@$senderDomain"

# An environment accepts one managed certificate per hostname, so keep the name of one it already has.
$certificateNames = @{
    $azure.dns.apex = $target.apexManagedCertificateName
    $azure.dns.www = $target.wwwManagedCertificateName
}
if ($BindDomains -and $Environment -eq "prod") {
    $certificateRaw = Invoke-CheckedCommand -Executable "az" -Capture -Description "read target certificates" -Arguments @(
        "resource", "list", "--subscription", $target.subscriptionId, "--resource-group", $resourceGroup,
        "--resource-type", "Microsoft.App/managedEnvironments/managedCertificates", "--query", "[].id", "--output", "tsv"
    )
    foreach ($id in @($certificateRaw -split "\s+" | Where-Object { $_ })) {
        $subject = Invoke-CheckedCommand -Executable "az" -Capture -Description "read certificate hostname" -Arguments @(
            "rest", "--method", "get", "--url", "https://management.azure.com$id`?api-version=2025-01-01",
            "--query", "properties.subjectName", "--output", "tsv"
        )
        if ($certificateNames.ContainsKey([string]$subject)) { $certificateNames[[string]$subject] = ($id -split "/")[-1] }
    }
}
$domainParameters = if ($BindDomains -and $Environment -eq "prod") {
    @(
        "apexCustomDomain=$($azure.dns.apex)",
        "apexManagedCertificateName=$($certificateNames[$azure.dns.apex])",
        "wwwCustomDomain=$($azure.dns.www)",
        "wwwManagedCertificateName=$($certificateNames[$azure.dns.www])"
    )
} else {
    @(
        "apexCustomDomain=",
        "apexManagedCertificateName=",
        "wwwCustomDomain=",
        "wwwManagedCertificateName="
    )
}
# A release can land mid-run; this changes the image without invalidating bound checkpoints.
$imageTag = if ($env:TRIPPLANNER_MIGRATION_IMAGE_TAG) { $env:TRIPPLANNER_MIGRATION_IMAGE_TAG } else { $azure.imageTag }
$overrides = @(
    "namePrefix=$prefix",
    "containerImage=ghcr.io/munishgoyal1/tripplanner:$imageTag",
    "cosmosResourceGroupName=$($target.cosmosResourceGroup)",
    "cosmosAccountName=$($target.cosmosAccount)",
    "failureAlertEmail=$($target.failureAlertEmail)",
    $(if ($BindDomains -and $Environment -eq "prod") {
        "oauthRedirectBase=https://$($azure.dns.apex)/api"
    } else {
        "oauthRedirectBase="
    })
) + $domainParameters

Invoke-CheckedCommand -Executable "az" -Description "ensure target resource group" -Arguments @(
    "group", "create", "--subscription", $target.subscriptionId,
    "--name", $resourceGroup, "--location", $target.location, "--output", "none"
)
$validationArguments = @(
    "deployment", "group", "validate", "--subscription", $target.subscriptionId,
    "--resource-group", $resourceGroup, "--template-file", $templateFile,
    "--parameters", $parametersFile, "--parameters"
) + $overrides
Invoke-CheckedCommand -Executable "az" -Description "validate target $Environment" -Arguments $validationArguments

$whatIfArguments = @(
    "deployment", "group", "what-if", "--subscription", $target.subscriptionId,
    "--resource-group", $resourceGroup, "--template-file", $templateFile,
    "--parameters", $parametersFile, "--parameters"
) + $overrides + @("--result-format", "ResourceIdOnly", "--output", "json")
$whatIfArguments += "--no-pretty-print"
$whatIfRaw = Invoke-CheckedCommand -Executable "az" -Capture -Description "preview target $Environment" -Arguments $whatIfArguments
$whatIf = ConvertFrom-AzureCliJson -Output $whatIfRaw -Action "Target $Environment what-if"
Assert-DeploymentHasNoDeletes -WhatIf $whatIf -EnvironmentName "Target $Environment"

if ($WhatIfPreference) {
    Write-Host "Target $Environment preview contains no deletes."
    exit 0
}

$deploymentArguments = @(
    "deployment", "group", "create", "--subscription", $target.subscriptionId,
    "--resource-group", $resourceGroup, "--template-file", $templateFile,
    "--parameters", $parametersFile, "--parameters"
) + $overrides + @("--query", "properties.outputs", "--output", "json")
$deploymentRaw = Invoke-CheckedCommand -Executable "az" -Capture -Description "deploy target $Environment" -Arguments $deploymentArguments
$deployment = $deploymentRaw | ConvertFrom-Json
$url = [string]$deployment.containerAppUrl.value
$appName = [string]$deployment.containerAppName.value
$oauthBase = if ($BindDomains -and $Environment -eq "prod") {
    "https://$($azure.dns.apex)/api"
} else {
    "$($url.TrimEnd('/'))/api"
}

# main.bicep does not set the runtime limits. Apply them after every deployment, including the
# domain cutover, exactly as deploy-canary.ps1 and deploy-prod.ps1 do.
$runtimeSettings = @(Get-RuntimeLimitEnvArgs -ConfigFile $profile) +
    "TRIPPLANNER_FLIGHT_RECORDER=$env:TRIPPLANNER_FLIGHT_RECORDER"
if (-not ($BindDomains -and $Environment -eq "prod")) { $runtimeSettings += "OAUTH_REDIRECT_BASE=$oauthBase" }
Invoke-CheckedCommand -Executable "az" -Description "set target $Environment runtime settings" -Arguments (@(
    "containerapp", "update", "--subscription", $target.subscriptionId,
    "--resource-group", $resourceGroup, "--name", $appName, "--output", "none", "--set-env-vars"
) + $runtimeSettings)

$targetAppId = "/subscriptions/$($target.subscriptionId)/resourceGroups/$resourceGroup/providers/Microsoft.App/containerApps/$appName"
$targetNames = @((Get-AppEnvironment $targetAppId).name)
$missingNames = @($sourceEnvironment.name | Where-Object { $_ -notin $targetNames } | Sort-Object)
if ($missingNames.Count -gt 0) {
    throw "Target $Environment app is missing settings the source app has: $($missingNames -join ', ')."
}

Write-MigrationJson -Path (Join-Path $EvidenceDirectory "target-$Environment.json") -Value ([ordered]@{
    environment = $Environment
    subscriptionId = $target.subscriptionId
    resourceGroup = $resourceGroup
    appName = $appName
    url = $url
    oauthRedirectBase = $oauthBase
    domainsBound = [bool]$BindDomains
})
Write-Host "Target $Environment URL: $url"