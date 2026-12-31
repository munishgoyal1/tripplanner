"""Tests for the destination overview payload."""

from __future__ import annotations

import json

import pytest

from tripplanner import places_budget
from tripplanner.web import trip_view
from tripplanner.web.trip_view import build_destination_overview


def _patch_key(monkeypatch, value: str) -> None:
    from tripplanner import config

    # The Settings model reads os.getenv at class-definition time, so the
    # cached instance attribute is what we have to override.
    config.get_settings.cache_clear()
    instance = config.get_settings()
    monkeypatch.setattr(instance, "google_places_api_key", value)


@pytest.fixture
def configured_key(monkeypatch):
    _patch_key(monkeypatch, "fake-test-key")
    yield "fake-test-key"
    from tripplanner import config

    config.get_settings.cache_clear()


@pytest.fixture
def no_key(monkeypatch):
    _patch_key(monkeypatch, "")
    yield
    from tripplanner import config

    config.get_settings.cache_clear()


def test_overview_never_exposes_the_server_key(monkeypatch, configured_key) -> None:
    monkeypatch.setattr(
        trip_view, "_overview_places", lambda _destination: ([{"name": "Louvre"}], [], [], "")
    )
    out = build_destination_overview("Paris", include_news=False)
    assert configured_key not in json.dumps(out)


def test_overview_places_branch_keeps_request_budget(monkeypatch, no_key) -> None:
    consumed: list[bool] = []

    def overview_places(_destination: str):
        consumed.append(places_budget.consume("text_search"))
        return [], [], [], ""

    monkeypatch.setattr(trip_view, "_overview_places", overview_places)

    with places_budget.places_budget_scope("user_interaction"):
        build_destination_overview("Paris", include_news=False)

    assert consumed == [True]
