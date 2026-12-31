"""The emergency stop is run against a fake gcloud that records every call."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
SCRIPT = ROOT / "infra" / "gcp" / "google-kill-switch.sh"

FAKE_GCLOUD = r"""#!/usr/bin/env bash
echo "$*" >> "$CALLS"
case "$*" in
  *"$FAIL_ON"*) [ -n "$FAIL_ON" ] && exit 1 ;;
esac
case "$*" in
  "billing projects describe"*) [ -n "$STILL_ON" ] && echo True || echo False ;;
  "billing projects list"*) printf 'proj-prod\nunrelated\n' ;;
  "services list"*) printf '%s.googleapis.com\n' places maps-backend iam ;;
  "services api-keys list"*) echo "projects/1/locations/global/keys/abc" ;;
esac
"""

CONFIG = """{"gcp": {"operatorAccount": "owner@example.com", "billingAccount": "BILL-1",
"opsProject": "proj-ops", "environments": [{"project": "proj-local"}, {"project": "proj-prod"}]}}"""


@pytest.fixture
def run(tmp_path):
    gcloud = tmp_path / "bin" / "gcloud"
    gcloud.parent.mkdir()
    gcloud.write_text(FAKE_GCLOUD)
    gcloud.chmod(0o755)
    config = tmp_path / "config.json"
    config.write_text(CONFIG)
    calls = tmp_path / "calls"
    calls.touch()

    def _run(*args: str, stdin: str = "", fail_on: str = "", still_on: str = ""):
        result = subprocess.run(
            ["bash", str(SCRIPT), "--config", str(config), *args],
            input=stdin, capture_output=True, text=True, timeout=30,
            env={
                **os.environ, "PATH": f"{gcloud.parent}:{os.environ['PATH']}",
                "HOME": str(tmp_path), "CALLS": str(calls),
                "FAIL_ON": fail_on, "STILL_ON": still_on,
            },
        )
        return result, calls.read_text().splitlines()

    return _run


def _changes(calls: list[str]) -> list[str]:
    return [c for c in calls if any(w in c for w in ("unlink", "disable", "delete"))]


def test_default_run_changes_nothing(run) -> None:
    result, calls = run()
    assert result.returncode == 0
    assert calls and _changes(calls) == []


def test_preview_says_so_when_google_refuses_a_lookup(run) -> None:
    result, _ = run(fail_on="api-keys list")
    assert result.returncode == 1
    assert "API keys: COULD NOT READ" in result.stdout
    assert "API keys: 0" not in result.stdout


def test_stop_needs_the_typed_word(run) -> None:
    result, calls = run("--stop", stdin="yes\n")
    assert result.returncode == 1
    assert _changes(calls) == []


def test_stop_unlinks_all_billing_before_anything_else(run) -> None:
    result, calls = run("--stop", stdin="STOP\n")
    changes = _changes(calls)
    assert result.returncode == 0, result.stderr
    assert [c.split()[3] for c in changes[:3]] == ["proj-local", "proj-prod", "proj-ops"]
    assert sum("services disable places.googleapis.com" in c for c in changes) == 3
    assert not any("iam.googleapis.com" in c for c in changes)
    assert sum("api-keys delete" in c for c in changes) == 3
    assert not any("projects delete" in c for c in calls)
    assert all("--account=owner@example.com" in c for c in calls)


def test_a_failed_step_does_not_stop_the_rest_and_is_reported(run) -> None:
    result, calls = run("--stop", "--yes", fail_on="unlink proj-local")
    assert result.returncode == 1
    assert "NOT FULLY STOPPED" in result.stderr
    assert any("unlink proj-ops" in c for c in calls)
    assert sum("api-keys delete" in c for c in calls) == 3


def test_billing_still_on_is_never_reported_as_stopped(run) -> None:
    result, _ = run("--stop", "--yes", still_on="1")
    assert result.returncode == 1
    assert "Stopped." not in result.stdout


def test_whole_billing_account_also_unlinks_other_projects(run) -> None:
    _, calls = run("--stop", "--yes", "--whole-billing-account")
    assert any("billing projects unlink unrelated" in c for c in calls)
    assert not any("--project=unrelated" in c for c in calls)
