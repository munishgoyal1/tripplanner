from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).parents[1]
MIGRATION_ROOT = ROOT / "infra" / "migration"


def test_hosted_cosmos_excludes_local_emulator_database() -> None:
    data_template = (ROOT / "infra" / "data.bicep").read_text(encoding="utf-8")
    manifest = json.loads(
        (MIGRATION_ROOT / "migration.example.json").read_text(encoding="utf-8")
    )

    assert manifest["azure"]["cosmosDatabases"] == [
        "tripplanner-canary",
        "tripplanner-prod",
    ]
    assert "'tripplanner-local'" not in data_template
    assert "'tripplanner-canary'" in data_template
    assert "'tripplanner-prod'" in data_template


def test_azure_migration_copies_only_configured_hosted_databases() -> None:
    script = (
        MIGRATION_ROOT / "azure" / "Invoke-AzureMigration.ps1"
    ).read_text(encoding="utf-8")

    assert "$cosmosDatabases = @($azure.cosmosDatabases)" in script
    assert "must not include tripplanner-local" in script
    assert "return @($cosmosDatabases)" in script


def test_azure_migration_defers_redis_provisioning() -> None:
    script = (
        MIGRATION_ROOT / "azure" / "Invoke-AzureMigration.ps1"
    ).read_text(encoding="utf-8")
    manifest = json.loads(
        (MIGRATION_ROOT / "migration.example.json").read_text(encoding="utf-8")
    )

    assert "localRedisName" not in manifest["azure"]["target"]
    assert "local-stack.bicep" not in script
    assert "Microsoft.Cache" not in script


def test_return_manifest_reverses_accounts_and_preserves_source() -> None:
    def load(name: str) -> dict:
        return json.loads((MIGRATION_ROOT / name).read_text(encoding="utf-8"))["azure"]

    outbound, back = load("cloud-account-migration.json"), load("azure-return-migration.json")
    for field in ("account", "tenantId", "subscriptionId", "cosmosAccount"):
        assert back["source"][field] == outbound["target"][field]
        assert back["target"][field] == outbound["source"][field]
    assert back["preserveSource"] is True
    assert back["deleteSourceResourceGroupsOnRetire"] is False
    assert back["target"]["removeArchivedTargetOnlyItems"] is False
    assert (ROOT / back["dns"]["cutoverHook"]).is_file()


def test_cutover_starts_apps_through_the_management_api() -> None:
    script = (
        MIGRATION_ROOT / "azure" / "Invoke-AzureMigration.ps1"
    ).read_text(encoding="utf-8")

    assert '"containerapp", "start"' not in script
    assert "/start?" in script
