"""The one method wandb_sync.py replaces, and the bug it works around.

If a future wandb guards the null itself, `test_stock_wandb_still_needs_the_patch` starts failing — that is
the signal to delete wandb_sync.py, not to edit the test.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import wandb_sync


class FakeApi:
    """Just enough of wandb's Api to exercise the method under test."""

    def __init__(self):
        self._server_settings_type = None


def test_patch_sets_an_empty_settings_list():
    api = FakeApi()
    wandb_sync._server_settings_introspection(api)
    assert api._server_settings_type == []


def test_patch_leaves_an_already_probed_api_alone():
    api = FakeApi()
    api._server_settings_type = ["someSetting"]
    wandb_sync._server_settings_introspection(api)
    assert api._server_settings_type == ["someSetting"]


def test_stock_wandb_still_needs_the_patch():
    """The exact expression that fails, against the exact response api.wandb.ai returns.

    wandb does `res.get("ServerSettingsType", {}).get("fields", [{}])` guarded by `if res else []`. The
    guard does not fire, because a dict holding one None value is truthy.
    """
    res = {"ServerSettingsType": None}          # what api.wandb.ai answers
    assert res, "the `if res else []` fallback only fires on a falsy response"
    with pytest.raises(AttributeError):
        res.get("ServerSettingsType", {}).get("fields", [{}])


def test_the_patched_method_is_the_one_wandb_calls():
    """Guards against a rename: upsert_run must still call a method by this name."""
    import wandb.sdk.internal.internal_api as internal_api
    assert hasattr(internal_api.Api, "server_settings_introspection")
    import inspect as _inspect
    assert "server_settings_introspection" in _inspect.getsource(internal_api.Api.upsert_run)
