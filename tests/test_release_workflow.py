from __future__ import annotations

import json
import subprocess
from pathlib import Path


def test_manual_image_workflow_cannot_bypass_guarded_release() -> None:
    workflow = (Path(__file__).parents[1] / ".github" / "workflows" / "deploy.yml").read_text(
        encoding="utf-8"
    )

    assert "workflow_dispatch:" in workflow
    assert "docker/build-push-action" in workflow
    assert "${{ github.sha }}" in workflow
    assert "azure/login" not in workflow
    assert "azure/cli" not in workflow
    assert "az deployment" not in workflow
    assert "RESOURCE_GROUP" not in workflow


def test_hosted_deployments_do_not_import_local_environment() -> None:
    root = Path(__file__).parents[1]
    canary = (root / "infra" / "deploy-canary.ps1").read_text(encoding="utf-8")
    production = (root / "infra" / "deploy-prod.ps1").read_text(encoding="utf-8")

    assert '[string]$EnvFile = ".env.canary"' in canary
    assert '[string]$EnvFile = ".env.prod"' in production
    assert '[string]$ConfigFile = "config/environments/canary.env"' in canary
    assert '[string]$ConfigFile = "config/environments/prod.env"' in production
    assert "Import-DeploymentEnvironment -Path $ConfigFile" in canary
    assert "Import-DeploymentEnvironment -Path $ConfigFile" in production
    assert "Import-DeploymentEnvironment -Path $EnvFile" in canary
    assert "Import-DeploymentEnvironment -Path $EnvFile" in production
    assert canary.index("-Path $ConfigFile") < canary.index("-Path $EnvFile")
    assert production.index("-Path $ConfigFile") < production.index("-Path $EnvFile")
    assert '$OAuthRedirectBase = $env:OAUTH_REDIRECT_BASE' in canary
    assert '$OAuthRedirectBase = $env:OAUTH_REDIRECT_BASE' in production
    assert '[string]$OAuthRedirectBase = ""' in production


def test_all_runtime_profiles_authorize_only_the_personal_gmail_as_owner() -> None:
    root = Path(__file__).parents[1]

    for environment in ("local", "canary", "prod"):
        profile = (root / "config" / "environments" / f"{environment}.env").read_text(
            encoding="utf-8"
        )
        assert "OPS_DASHBOARD_OWNER_EMAIL=munishgoyal1@gmail.com" in profile
        assert "OPS_DASHBOARD_OWNER_EMAIL=munishgoyal@aitripplanner.co" not in profile


def test_every_runtime_limit_in_a_profile_reaches_the_deployed_container() -> None:
    """Deploys must push the whole throttling block, not a hand-kept subset.

    The predecessor of this test froze six literal values, which is exactly how
    the gap it now guards went unnoticed: the deploy scripts listed those six
    by hand and silently dropped the other sixteen, so canary and production ran
    limits_config.py's code defaults instead of their own profile -- production
    ran a tool-phase budget of 10 while prod.env said 50. Asserting the
    mechanism rather than the numbers means adding a limit cannot reintroduce
    the gap, and retuning one does not have to edit this file.
    """
    root = Path(__file__).parents[1]
    common = (root / "infra" / "deployment-common.ps1").read_text(encoding="utf-8")
    canary_deploy = (root / "infra" / "deploy-canary.ps1").read_text(encoding="utf-8")
    production_deploy = (root / "infra" / "deploy-prod.ps1").read_text(encoding="utf-8")

    assert "function Get-RuntimeLimitEnvArgs" in common
    for deploy in (canary_deploy, production_deploy):
        assert "Get-RuntimeLimitEnvArgs -ConfigFile $ConfigFile" in deploy
        assert "@limitEnvArgs" in deploy
        # No hand-maintained list may creep back in alongside the derived one.
        assert "CHAT_NEW_TRIP_LIMIT_DAILY=$env:" not in deploy


def test_the_spend_ceiling_is_identical_in_every_environment() -> None:
    """One INR budget governs local, canary and production alike.

    The owner sets four numbers; everything else is derived or is not a cost
    control. Per-environment ceilings would reintroduce the situation where
    canary throttles differently from local and a trip that works in one fails
    in the other for reasons unrelated to the code.
    """
    root = Path(__file__).parents[1]
    ceilings = {}
    for environment in ("local", "canary", "prod"):
        profile = (root / "config" / "environments" / f"{environment}.env").read_text(
            encoding="utf-8"
        )
        ceilings[environment] = {
            name: value
            for line in profile.splitlines()
            if line.startswith("COST_CEILING_INR_")
            for name, _, value in [line.partition("=")]
        }

    assert ceilings["local"] == ceilings["canary"] == ceilings["prod"]
    assert ceilings["local"] == {
        "COST_CEILING_INR_HOURLY": "400",
        "COST_CEILING_INR_DAILY": "1000",
        "COST_CEILING_INR_WEEKLY": "5000",
        "COST_CEILING_INR_MONTHLY": "10000",
    }


def test_retired_proxy_limits_are_gone_from_every_profile() -> None:
    """The call-counting limits the INR ceiling replaced must not linger.

    A stale name left in a profile is inert but reads as policy, and the next
    person to tune spend would edit it and see nothing change.
    """
    root = Path(__file__).parents[1]
    retired = (
        "CHAT_NEW_TRIP_LIMIT_",
        "CHAT_EXISTING_TRIP_TURN_LIMIT_",
        "MONTHLY_LLM_COST_CAP_USD",
        "MAX_TOOL_PHASES_PER_TURN",
        "MAX_INITIAL_ITINERARY_UPDATES",
        "MAX_POST_RESEARCH_UPDATES",
        "MAX_TRANSPORT_COMPARISONS_PER_",
        "GOOGLE_PLACES_MAX_TEXT_SEARCHES_PER_TRIP",
        "GOOGLE_PLACES_MAX_REVIEW_DETAILS_PER_TRIP",
        "GOOGLE_PLACES_MAX_PHOTOS_PER_TRIP",
    )
    for environment in ("local", "canary", "prod"):
        profile = (root / "config" / "environments" / f"{environment}.env").read_text(
            encoding="utf-8"
        )
        settings = [line.partition("=")[0] for line in profile.splitlines() if "=" in line]
        for name in retired:
            assert not any(setting.startswith(name) for setting in settings), (
                f"{name} still set in {environment}.env"
            )


def test_production_declares_custom_domain_and_browser_photo_smoke() -> None:
    root = Path(__file__).parents[1]
    guardrails = (root / "infra" / "billing-guardrails.json").read_text(encoding="utf-8")
    production = (root / "infra" / "deploy-prod.ps1").read_text(encoding="utf-8")
    smoke = (root / "infra" / "smoke-hosted.ps1").read_text(encoding="utf-8")
    browser_smoke = (root / "frontend" / "scripts" / "hosted-maps-smoke.mjs").read_text(
        encoding="utf-8"
    )

    assert '"https://aitripplanner.co/*"' in guardrails
    assert '"browserKey": "aitripplanner-prod-browser"' in guardrails
    assert '-BrowserBaseUrl "https://aitripplanner.co"' in production
    assert "hosted-maps-smoke.mjs" in smoke
    assert "AllowMapsBillingError" not in production
    assert "BillingNotEnabledMapError" in browser_smoke
    assert '"--environment=$Environment"' in smoke
    assert "window.gm_authFailure" in browser_smoke
    assert "new window.google.maps.Map" in browser_smoke
    assert "/api/auth/guest/session" in browser_smoke
    assert "Authorization: `Bearer ${guestToken}`" in browser_smoke
    assert "/api/destination/overview?destination=Paris&news=false" in browser_smoke
    assert "verifyDestinationPhotos(overview, environment)" in browser_smoke
    assert "Destination photo contract" in browser_smoke
    assert "context.request.get(photoUrl)" not in browser_smoke


def test_local_maps_browser_key_has_no_http_referrer_restriction() -> None:
    root = Path(__file__).parents[1]
    apply_script = (root / "infra" / "gcp" / "apply-billing-guardrails.ps1").read_text(
        encoding="utf-8"
    )
    config = json.loads((root / "infra" / "billing-guardrails.json").read_text(encoding="utf-8"))
    local = next(env for env in config["gcp"]["environments"] if env["name"] == "local")
    canary = next(env for env in config["gcp"]["environments"] if env["name"] == "canary")
    prod = next(env for env in config["gcp"]["environments"] if env["name"] == "prod")

    assert local["browserReferrers"] == []
    assert "--clear-restrictions" in apply_script
    assert canary["browserReferrers"]
    assert prod["browserReferrers"]


def test_google_api_cloud_policy_comes_from_enabled_runtime_profiles() -> None:
    root = Path(__file__).parents[1]
    guardrails_path = root / "infra" / "billing-guardrails.json"
    guardrails = guardrails_path.read_text(encoding="utf-8")
    cloud_config = json.loads(guardrails)
    apply_script = (root / "infra" / "gcp" / "apply-billing-guardrails.ps1").read_text(
        encoding="utf-8"
    )
    control_script = (root / "infra" / "gcp" / "set-google-places-access.ps1").read_text(
        encoding="utf-8"
    )
    shared_control = (root / "infra" / "gcp" / "set-google-api-access.ps1").read_text(
        encoding="utf-8"
    )
    control_contract = (
        root / "infra" / "gcp" / "google-api-control-common.ps1"
    ).read_text(encoding="utf-8")

    assert "placesEnabled" not in guardrails
    for environment in ("local", "canary", "prod"):
        profile = (root / "config" / "environments" / f"{environment}.env").read_text(
            encoding="utf-8"
        )
        assert "ENABLE_AZURE_OPENAI=1" in profile
        assert "ENABLE_GOOGLE_PLACES=1" in profile
        assert "ENABLE_GOOGLE_MAPS=1" in profile
    # Values are derived from the INR ceiling, not frozen here -- see
    # tests/test_limits_derivation.py. What this file guards is that every paid
    # SKU the application calls still carries a per-project daily AND per-minute
    # quota, so a leaked key meets a hard limit on both axes.
    quota_ids = {
        (quota["service"], quota["quotaId"]) for quota in cloud_config["gcp"]["quotas"]
    }
    for service, prefix in (
        ("places.googleapis.com", "SearchTextRequest"),
        ("places.googleapis.com", "GetPlaceRequest"),
        ("places.googleapis.com", "GetPhotoMediaRequest"),
        ("routes.googleapis.com", "ComputeRoutesRequests"),
    ):
        assert any(
            svc == service and qid.startswith(prefix) and "PerDay" in qid
            for svc, qid in quota_ids
        ), f"{service}/{prefix} has no daily quota"
        assert any(
            svc == service and qid.startswith(prefix) and "PerMinute" in qid
            for svc, qid in quota_ids
        ), f"{service}/{prefix} has no per-minute quota"
    guardrail_config = cloud_config["gcp"]
    maps_quotas = [
        quota
        for quota in guardrail_config["quotas"]
        if quota["service"] == "maps-backend.googleapis.com"
    ]
    # Maps JavaScript needs an explicit preferenceId because two services share
    # the quotaId "BillableDefaultPerDayPerProject"; without it the apply script
    # would overwrite one service's preference with the other's.
    assert [quota["quotaId"] for quota in maps_quotas] == [
        "BillableDefaultPerDayPerProject",
        "BillableDefaultPerMinutePerProject",
    ]
    assert [quota["preferenceId"] for quota in maps_quotas] == [
        "tp-mapsjs-billabledefaultperdayperproject",
        "tp-mapsjs-billabledefaultperminuteperproject",
    ]
    # Per-minute quotas are burst guards, identical everywhere; daily quotas are
    # cost-derived. Both are owned by scripts/derive_limits.py, so this asserts
    # the shape rather than the numbers.
    for quota in maps_quotas:
        assert all(isinstance(quota[env], int) for env in ("local", "canary", "prod"))
    places_javascript_quotas = [
        quota
        for quota in guardrail_config["quotas"]
        if quota["service"] == "places-backend.googleapis.com"
    ]
    assert [quota["preferenceId"] for quota in places_javascript_quotas] == [
        "tp-placesjs-billabledefaultperdayperproject",
        "tp-placesjs-billabledefaultperminuteperproject",
    ]
    # Values owned by scripts/derive_limits.py; what matters here is that the
    # distinct preferenceId keeps this service's quota separate from Places API's.
    for quota in places_javascript_quotas:
        assert all(isinstance(quota[env], int) for env in ("local", "canary", "prod"))
    callable_services = set(guardrail_config["browserServices"]) | set(
        guardrail_config["serverServices"]
    )
    assert callable_services == set(guardrail_config["requiredServices"])
    for service in callable_services:
        quota_ids = {
            quota["quotaId"]
            for quota in guardrail_config["quotas"]
            if quota["service"] == service
        }
        assert any("PerDay" in quota_id for quota_id in quota_ids), service
        assert any("PerMinutePerProject" in quota_id for quota_id in quota_ids), service
    assert "Get-GoogleApiDesiredState" in apply_script
    assert "$GooglePlacesApproval" in apply_script
    assert "$GoogleMapsApproval" in apply_script
    assert '"quotas", "preferences", "update", $preferenceId' in apply_script
    assert "$quota.preferenceId" in apply_script
    assert "kept tighter" in apply_script
    assert "$AllowQuotaIncreases" in apply_script
    assert "ConvertFrom-GcloudJson" in apply_script
    assert "--set-notification-channels=" in apply_script
    # Cloud budgets are notify-only and derived from the INR spend ceiling by
    # scripts/derive_limits.py, so the amounts are not frozen here. Each cloud
    # takes its share of the ceiling (cost-model googleShareOfDailyCeiling), and
    # the ceiling is identical in every environment -- the previous per-environment
    # split (local 800/day GCP against canary's 20) predates that single ceiling.
    #
    # Deliberately NOT asserted: monthly == daily * 30. The owner's daily figure
    # is a burst allowance and the monthly one is the binding constraint, so the
    # two are not multiples of each other by design.
    for cloud in ("azure", "gcp"):
        environments = {
            environment["name"]: environment
            for environment in cloud_config[cloud]["environments"]
        }
        assert set(environments) == {"local", "canary", "prod"}
        budgets = {environment["budget"] for environment in environments.values()}
        assert len(budgets) == 1, f"{cloud} budgets differ across environments: {budgets}"
        # The account-wide alert is only meaningful if it equals what the
        # environments can collectively spend.
        assert cloud_config[cloud]["globalBudget"]["amount"] == sum(
            environment["budget"] for environment in environments.values()
        )
    assert '$policyDisplayName = "[$($env.name)] Maps API quota exceeded"' in apply_script
    # Severity/aggregation/auto-close for the quota-exceeded alert policy are
    # config-driven (infra/billing-guardrails.json -> gcpQuotaAlertPolicies),
    # not hardcoded in the script.
    quota_alert_policy = cloud_config["gcpQuotaAlertPolicies"]
    assert quota_alert_policy["severityByEnvironment"]["prod"] == "ERROR"
    assert quota_alert_policy["severityByEnvironment"]["default"] == "WARNING"
    assert quota_alert_policy["alignmentPeriodSec"] == 300
    assert quota_alert_policy["autoCloseSec"] == 3600
    assert "$quotaAlertPolicy = $config.gcpQuotaAlertPolicies" in apply_script
    assert "$quotaAlertPolicy.severityByEnvironment" in apply_script
    assert '"alignmentPeriod": "$($quotaAlertPolicy.alignmentPeriodSec)s"' in apply_script
    assert '"autoClose": "$($quotaAlertPolicy.autoCloseSec)s"' in apply_script
    assert '"policies", "update"' in apply_script
    assert "set-google-api-access.ps1" in control_script
    assert "APPROVE_GOOGLE_PLACES_SPEND" in control_contract
    assert "APPROVE_GOOGLE_MAPS_SPEND" in control_contract
    assert "places-backend.googleapis.com" in control_contract
    assert "routes.googleapis.com" in control_contract
    assert "static-maps-backend.googleapis.com" in control_contract
    assert "maps-backend.googleapis.com" in control_contract
    assert "Set-GoogleApiDesiredState" in shared_control
    assert "No application deployment was performed." in shared_control


def test_billing_shutoff_trigger_can_invoke_its_cloud_run_service() -> None:
    root = Path(__file__).parents[1]
    guardrails = (root / "infra" / "billing-guardrails.json").read_text(encoding="utf-8")
    apply_script = (
        root / "infra" / "gcp" / "apply-billing-guardrails.ps1"
    ).read_text(encoding="utf-8")

    assert '"functions", "delete", "billing-shutoff"' in apply_script
    assert "--trigger-service-account=$sa" in apply_script
    assert "--member=serviceAccount:$triggerServiceAccount" in apply_script
    assert "APPROVE_ACCOUNT_WIDE_BILLING_SHUTOFF" in apply_script
    assert '"shutoffEnabled": false' in guardrails


def test_azure_services_control_is_scoped_reversible_and_enable_is_approval_gated() -> None:
    root = Path(__file__).parents[1]
    control = (
        root / "infra" / "azure" / "set-azure-services-access.ps1"
    ).read_text(encoding="utf-8")

    assert "APPROVE_AZURE_DISABLE" not in control
    assert "APPROVE_AZURE_SPEND" in control
    assert "$config.azure.operatorAccount" in control
    assert "$account.id -ne $script:SubscriptionId" in control
    assert "config.azure.environments" in control
    assert '[ValidateSet("all", "local", "canary", "prod")]' in control
    assert '$Environment -eq "all" -or $_.name -eq $Environment' in control
    assert '-not $ServingOnly -and $Environment -eq "all"' in control
    assert "$config.azure.actionGroupResourceGroup -notin $script:ResourceGroups" in control
    assert "Cosmos serves local, canary, and prod" in control
    assert "Get-AzureOpenAiDesiredState" in control
    assert "Set-AzureOpenAiDesiredState" in control
    assert "ENABLE_AZURE_OPENAI" in control
    assert '"DRIFT"' in control
    assert "Microsoft.App/containerApps" in control
    assert "Microsoft.App/jobs" in control
    assert "Microsoft.CognitiveServices/accounts" in control
    assert "Microsoft.DocumentDB/databaseAccounts" in control
    assert "Microsoft.Cache/redisEnterprise" in control
    assert "tripplannerControlOriginalTrigger" in control
    assert "tripplannerControlOriginalCron" in control
    assert '"--remove", "properties.configuration.scheduleTriggerConfig"' in control
    assert '"--remove", "properties.configuration.manualTriggerConfig"' in control
    assert "properties.configuration.scheduleTriggerConfig.cronExpression=$originalCron" in control
    assert "public-network-access" in control
    assert '"delete"' not in control.lower()
    assert "never deletes resources or data" in control

    main_bicep = (root / "infra" / "main.bicep").read_text(encoding="utf-8")
    assert "param enableAzureOpenAi bool = false" in main_bicep
    assert "'ENABLE_AZURE_OPENAI'" in main_bicep
    for parameters in ("main.bicepparam", "canary.bicepparam", "prod.bicepparam"):
        content = (root / "infra" / parameters).read_text(encoding="utf-8")
        assert "param enableAzureOpenAi = readEnvironmentVariable(" in content


def test_hosted_deployments_use_shared_azure_json_and_delete_guards() -> None:
    root = Path(__file__).parents[1]
    canary = (root / "infra" / "deploy-canary.ps1").read_text(encoding="utf-8")
    production = (root / "infra" / "deploy-prod.ps1").read_text(encoding="utf-8")
    common = (root / "infra" / "deployment-common.ps1").read_text(encoding="utf-8")

    for script in (canary, production):
        assert '. "$PSScriptRoot/deployment-common.ps1"' in script
        assert "ConvertFrom-AzureCliJson" in script
        assert "Assert-DeploymentHasNoDeletes" in script
        assert '[string]$SubscriptionId = "9fe3951c-d440-4d09-91f1-cb47e02f04c3"' in script
        assert '[string]$CosmosAccountName = "tripplanner-data-9fe3951c"' in script
        assert "([uri]$env:AZURE_OPENAI_ENDPOINT).Host.Split('.')[0]" in script
        assert "Get-AzureOpenAiResourceGroup" in script
        assert "--resource-group $azureOpenAiResourceGroup" in script
    assert "function ConvertFrom-AzureCliJson" in common
    assert "function Get-AzureOpenAiResourceGroup" in common

    prod_params = (root / "infra" / "prod.bicepparam").read_text(encoding="utf-8")
    assert "param apexManagedCertificateName = 'tripplanner-prod-apex-target'" in prod_params
    assert "param wwwManagedCertificateName = 'tripplanner-prod-www-target'" in prod_params
    assert "param failureAlertEmail = 'munishgoyal@aitripplanner.co'" in prod_params


def test_azure_openai_provisioning_defaults_match_deployment_accounts() -> None:
    script = (
        Path(__file__).parents[1] / "infra" / "provision-aoai.ps1"
    ).read_text(encoding="utf-8")

    assert '"aoaiprodtp9fe3951c"' in script
    assert '"aoaicanarytp9fe3951c"' in script
    assert "aoaiprodtripplanner" not in script
    assert "aoaicanarytripplanner" not in script


def test_hosted_deployments_surface_azure_cli_failures() -> None:
    root = Path(__file__).parents[1]
    canary = (root / "infra" / "deploy-canary.ps1").read_text(encoding="utf-8")
    production = (root / "infra" / "deploy-prod.ps1").read_text(encoding="utf-8")

    for script in (canary, production):
        deploy_block = script.split("$rawDeploy = az deployment group create", 1)[1]
        assert "--output json 2>&1 | Out-String" in deploy_block
        assert "$deployExitCode = $LASTEXITCODE" in deploy_block
        assert "if ($deployExitCode -ne 0)" in deploy_block

        # What-if is the only pre-deploy template validation, so its errors
        # must be captured, never discarded.
        what_if_block = script.split("$whatIfOutput = @(az deployment group what-if", 1)[1]
        what_if_block = what_if_block.split("Assert-DeploymentHasNoDeletes", 1)[0]
        assert "--output json 2>&1)" in what_if_block
        assert "2>$null" not in what_if_block
        assert "Azure CLI output:`n$whatIfErrors" in what_if_block


def test_hosted_deployments_do_not_compile_bicep_for_a_redundant_validate() -> None:
    root = Path(__file__).parents[1]
    common = (root / "infra" / "deployment-common.ps1").read_text(encoding="utf-8")

    for name in ("deploy-canary.ps1", "deploy-prod.ps1"):
        script = (root / "infra" / name).read_text(encoding="utf-8")
        # what-if runs ARM preflight validation and `create` repeats it; a
        # standalone validate only paid for another full Bicep compile.
        assert "az deployment group validate" not in script
        assert '$stageName = "Prerequisite checks"' in script
    assert '$env:AZURE_BICEP_CHECK_VERSION = "false"' in common


def test_production_cache_sync_defaults_to_approval_gated_two_way_merge() -> None:
    script = (
        Path(__file__).parents[1] / "scripts" / "prod-cache-sync.ps1"
    ).read_text(encoding="utf-8")

    approval_gate = script.index('if ($Approval -ne "APPROVE_PROD_CACHE_SYNC")')
    credential = script.index("$env:TRIPPLANNER_PROD_COSMOS_KEY = az cosmosdb keys list")

    assert '[string]$Direction = "Both"' in script
    assert '[string]$SubscriptionId = "9fe3951c-d440-4d09-91f1-cb47e02f04c3"' in script
    assert '[string]$CosmosAccountName = "tripplanner-data-9fe3951c"' in script
    assert "munishgoyal@aitripplanner.co" in script
    assert "$account.id -ne $SubscriptionId" in script
    assert '$writesProduction = $Direction -in @("Push", "Both") -and -not $WhatIf' in script
    assert approval_gate < credential
    assert '$apply = $Direction -ne "Status" -and -not $WhatIf' in script
    assert '"--checkpoint", $CheckpointPath' in script
    assert '"--watermark-overlap-seconds", $WatermarkOverlapSeconds' in script
    assert 'if ($FullScan)' in script


def test_production_repairs_missing_canary_gate_before_approval() -> None:
    production = (
        Path(__file__).parents[1] / "infra" / "deploy-prod.ps1"
    ).read_text(encoding="utf-8")

    git_resolution = production.index("git rev-parse --short HEAD")
    canary_check = production.index("$canaryImageMatches")
    canary_deploy = production.index('"$PSScriptRoot/deploy-canary.ps1"')
    approval = production.index('$approval = Read-Host "Enter approval code"')

    assert git_resolution < canary_check < canary_deploy < approval
    assert "Test-CanaryImageVerified" in production
    assert "Canary deployment or smoke verification failed" in production
    assert "Dry run cannot repair the canary gate" in production
    assert "Production cannot rebuild an image after canary verification" in production
    assert '"-NamePrefix", $CanaryNamePrefix' in production
    assert "if ($canaryImageMatches)" in production
    assert "no canary redeploy was required" in production
    assert "$uniqueCanaryImages = @($canaryImages | Select-Object -Unique)" in production


def test_canary_image_inspection_survives_a_transient_azure_cli_failure(tmp_path: Path) -> None:
    # The post-canary read-back once hit a TLS reset (WinError 10054) and threw
    # away a canary that had just deployed and passed smoke.
    harness = tmp_path / "canary-images-harness.ps1"
    harness.write_text(
        r"""
param([string]$SourcePath, [string]$Mode)
$source = Get-Content -Raw -LiteralPath $SourcePath
$definition = [regex]::Match($source, '(?ms)^function Get-CanaryImages \{.*?^\}').Value
if (-not $definition) { throw "Get-CanaryImages was not found." }
Invoke-Expression $definition

$CanaryResourceGroup = "rg-test"
$CanaryAppNamePrefix = "canary-app-"
$script:calls = 0
function Start-Sleep { param([int]$Seconds) }
function az {
    $script:calls++
    if ($Mode -eq "always-fail" -or $script:calls -eq 1) {
        $global:LASTEXITCODE = 1
        Write-Error "ConnectionResetError(10054)" 2>&1
        return
    }
    $global:LASTEXITCODE = 0
    "ghcr.io/munishgoyal1/tripplanner:abc1234"
}

try {
    $images = @(Get-CanaryImages)
    @{ images = $images; calls = $script:calls; error = "" } | ConvertTo-Json -Compress
} catch {
    @{ images = @(); calls = $script:calls; error = "$_" } | ConvertTo-Json -Compress
}
""".strip(),
        encoding="utf-8",
    )
    source = Path(__file__).parents[1] / "infra" / "deploy-prod.ps1"

    def run(mode: str) -> dict:
        result = subprocess.run(
            ["pwsh", "-NoProfile", "-File", str(harness), "-SourcePath", str(source), "-Mode", mode],
            capture_output=True,
            check=False,
            text=True,
        )
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout.strip().splitlines()[-1])

    recovered = run("fail-once")
    assert recovered["images"] == ["ghcr.io/munishgoyal1/tripplanner:abc1234"]
    assert recovered["calls"] == 2
    assert recovered["error"] == ""

    failed = run("always-fail")
    assert failed["calls"] == 3
    assert "after 3 attempts" in failed["error"]
    assert "ConnectionResetError(10054)" in failed["error"]


def test_image_push_requires_fresh_publish_authentication_before_build() -> None:
    root = Path(__file__).parents[1]
    script = (root / "infra" / "push-image.ps1").read_text(encoding="utf-8")
    common = (root / "infra" / "deployment-common.ps1").read_text(encoding="utf-8")

    resolve = script.index("Resolve-GhcrPublishCredential")
    login = script.index("docker login $Registry")
    build = script.index('Invoke-LoggedNative -FilePath "docker" -ArgumentList $buildArgs')

    assert resolve < login < build
    assert "assuming an existing session" not in script
    assert '"build", "--platform", "linux/amd64"' in script
    # The package is public, so a readable manifest passes with no credential
    # at all; it must never again stand in for push authorisation.
    assert "docker manifest inspect" not in script
    assert "docker manifest inspect" not in common
    assert "https://api.github.com/user" in common
    assert '$scopes -notcontains "write:packages"' in common
    assert "gh auth token --hostname github.com" in common
    assert "Docker credential store" in common
    assert "gh auth refresh -h github.com -s write:packages" in common


def test_image_is_built_from_the_pinned_commit_not_the_live_checkout() -> None:
    root = Path(__file__).parents[1]
    script = (root / "infra" / "push-image.ps1").read_text(encoding="utf-8")
    canary = (root / "infra" / "deploy-canary.ps1").read_text(encoding="utf-8")

    assert "git archive --format=tar -o $contextArchive $commitSha" in script
    assert "$buildArgs += $contextRoot" in script
    assert '$buildArgs += "."' not in script
    assert '"manual"' not in script

    pin = canary.index("$buildCommit = (git rev-parse --verify --quiet HEAD")
    preflight = canary.index("Resolve-GhcrPublishCredential")
    validation = canary.index("az deployment group what-if")
    push = canary.index('"$PSScriptRoot/push-image.ps1" -Tag $ImageTag -Commit $buildCommit')
    assert pin < preflight < validation < push


def test_container_app_job_name_stays_within_azure_limit() -> None:
    template = (Path(__file__).parents[1] / "infra" / "main.bicep").read_text(
        encoding="utf-8"
    )

    assert "var publicDemoJobName = '${namePrefix}-demo-refresh-${take(suffix, 8)}'" in template
    assert "var publicDemoJobName = '${namePrefix}-public-demo-refresh-${suffix}'" not in template


def test_hosted_deployments_export_the_master_recorder_flag() -> None:
    root = Path(__file__).parents[1]
    for environment in ("canary", "prod"):
        script = (root / "infra" / f"deploy-{environment}.ps1").read_text(encoding="utf-8")
        assert '"TRIPPLANNER_FLIGHT_RECORDER=$env:TRIPPLANNER_FLIGHT_RECORDER"' in script
        assert script.index("Import-DeploymentEnvironment -Path $ConfigFile") < script.index(
            '"TRIPPLANNER_FLIGHT_RECORDER=$env:TRIPPLANNER_FLIGHT_RECORDER"'
        )


def test_deployment_failure_cleanup_preserves_the_actionable_cause(tmp_path: Path) -> None:
    harness = tmp_path / "deployment-failure-harness.ps1"
    harness.write_text(
        r"""
param([string]$SourcePath)
$source = Get-Content -Raw -LiteralPath $SourcePath
$trap = [regex]::Match($source, '(?ms)^trap \{.*?^\}').Value
if (-not $trap) { throw "Deployment trap was not found." }
$ErrorActionPreference = "Stop"
$totalTimer = [Diagnostics.Stopwatch]::StartNew()
$stageTimer = [Diagnostics.Stopwatch]::StartNew()
$stageName = "Prerequisite checks"
function Complete-DeploymentTimer {
    param([string]$Name, $Timer)
    $Timer.Stop()
    Write-Host "cleanup: $Name"
}
function Stop-RunLog { Write-Host "cleanup: transcript closed" }
$failure = "No GHCR credential can publish: missing write:packages. Run gh auth refresh."
$body = $trap + "`nthrow " + "'" + $failure + "'"
& ([scriptblock]::Create($body))
""".strip(),
        encoding="utf-8",
    )
    for name in ("deploy-canary.ps1", "deploy-prod.ps1"):
        source = Path(__file__).parents[1] / "infra" / name
        result = subprocess.run(
            ["pwsh", "-NoProfile", "-File", str(harness), "-SourcePath", str(source)],
            capture_output=True, check=False, text=True,
        )
        assert result.returncode != 0
        assert "missing write:packages" in result.stderr
        assert "Run gh auth refresh" in result.stderr
        assert "ScriptHalted" not in result.stderr
        assert "cleanup: Prerequisite checks (failed)" in result.stdout
        assert "deployment total (failed)" in result.stdout
        assert "cleanup: transcript closed" in result.stdout
