"""Tests for the Ironic runbook hook wiring.

The hook is intentionally load-only for now. These tests keep that phase honest:
it registers the right CRD watch, delegates through the plugin package, and
processes CRs through the shared framework without doing Ironic API CRUD.
"""

from __future__ import annotations

import importlib
import json
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from openstack_sync.hooks import ironic_runbooks as hook
from openstack_sync.hooks.framework import HookConfig
from openstack_sync.plugins.ironic.runbooks.config import BINDING_NAME
from openstack_sync.plugins.ironic.runbooks.config import ENV_PREFIX
from openstack_sync.plugins.ironic.runbooks.config import LOAD_ONLY_NOTE

CRD_API_VERSION = "baremetal.ironicproject.org/v1alpha1"
CRD_KIND = "IronicRunbook"
CRD_RESOURCE = "ironicrunbooks.baremetal.ironicproject.org"

ENV_NAMES = (
    "BINDING_CONTEXT_PATH",
    f"{ENV_PREFIX}_ENABLED",
    f"{ENV_PREFIX}_SYNC_CRONTAB",
    f"{ENV_PREFIX}_PRUNE",
    f"{ENV_PREFIX}_STATUS_ENABLED",
    f"{ENV_PREFIX}_READY_RETRIES",
    f"{ENV_PREFIX}_READY_DELAY",
    f"{ENV_PREFIX}_CRD_API_VERSION",
    f"{ENV_PREFIX}_CRD_KIND",
    f"{ENV_PREFIX}_CRD_RESOURCE",
    "POD_NAMESPACE",
)


def clear_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)


def set_crd_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(f"{ENV_PREFIX}_CRD_API_VERSION", CRD_API_VERSION)
    monkeypatch.setenv(f"{ENV_PREFIX}_CRD_KIND", CRD_KIND)
    monkeypatch.setenv(f"{ENV_PREFIX}_CRD_RESOURCE", CRD_RESOURCE)


def make_ironic_config(**overrides: Any) -> HookConfig:
    defaults = {
        "prefix": ENV_PREFIX,
        "crd_api_version": CRD_API_VERSION,
        "crd_kind": CRD_KIND,
        "crd_resource": CRD_RESOURCE,
        "binding_name": BINDING_NAME,
        "namespace": "openstack",
        "status_enabled": True,
        "prune": False,
        "sync_crontab": "",
        "ready_retries": 30,
        "ready_delay": 10.0,
    }
    return HookConfig(**{**defaults, **overrides})


def ironic_runbook_object(name: str, spec: dict[str, Any] | None = None) -> dict:
    runbook_spec: dict[str, Any] = {
        "cloudCredentialsRef": {
            "secretName": "infrasetup",
            "cloudName": "understack",
        },
        "runbookName": name,
        "description": f"{name} description",
        "public": True,
        "traits": ["CUSTOM_DELL_POWEREDGE_R740XD"],
        "steps": [
            {
                "interface": "firmware",
                "step": "update",
                "args": {"settings": [{"component": "bios", "wait": 1200}]},
                "order": 1,
            }
        ],
    }
    runbook_spec.update(spec or {})
    return {
        "apiVersion": CRD_API_VERSION,
        "kind": CRD_KIND,
        "metadata": {"name": name, "namespace": "openstack", "generation": 3},
        "spec": runbook_spec,
    }


def write_binding_context(path: Path, contexts: list[dict[str, Any]]) -> str:
    context_path = path / "binding-context.json"
    context_path.write_text(json.dumps(contexts), encoding="utf-8")
    return str(context_path)


def schedule_context(*names: str) -> list[dict[str, Any]]:
    return [
        {
            "binding": BINDING_NAME,
            "type": "Schedule",
            "snapshots": {
                BINDING_NAME: [{"object": ironic_runbook_object(n)} for n in names]
            },
        }
    ]


def test_module_import_is_safe_with_bad_runtime_env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv(f"{ENV_PREFIX}_READY_RETRIES", "not-a-number")
    monkeypatch.setenv(f"{ENV_PREFIX}_ENABLED", "not-a-bool")

    importlib.reload(hook)


def test_config_flag_prints_disabled_startup_config(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    clear_env(monkeypatch)
    monkeypatch.setattr(hook.sys, "argv", ["ironic_runbooks.py", "--config"])

    assert hook.main() == 0
    assert json.loads(capsys.readouterr().out)["onStartup"] == 10


def test_enabled_config_flag_watches_ironic_runbook_crd(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    clear_env(monkeypatch)
    set_crd_identity(monkeypatch)
    monkeypatch.setenv(f"{ENV_PREFIX}_ENABLED", "true")
    monkeypatch.setenv("POD_NAMESPACE", "openstack")
    monkeypatch.setattr(hook.sys, "argv", ["ironic_runbooks.py", "--config"])

    assert hook.main() == 0
    config = json.loads(capsys.readouterr().out)
    (binding,) = config["kubernetes"]
    assert binding["name"] == BINDING_NAME
    assert binding["apiVersion"] == CRD_API_VERSION
    assert binding["kind"] == CRD_KIND
    assert binding["namespace"] == {"nameSelector": {"matchNames": ["openstack"]}}
    assert "schedule" not in config


def test_enabled_config_flag_adds_schedule_when_configured(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    clear_env(monkeypatch)
    set_crd_identity(monkeypatch)
    monkeypatch.setenv(f"{ENV_PREFIX}_ENABLED", "true")
    monkeypatch.setenv(f"{ENV_PREFIX}_SYNC_CRONTAB", "*/10 * * * *")
    monkeypatch.setattr(hook.sys, "argv", ["ironic_runbooks.py", "--config"])

    assert hook.main() == 0
    config = json.loads(capsys.readouterr().out)
    (schedule,) = config["schedule"]
    assert schedule["crontab"] == "*/10 * * * *"
    assert schedule["includeSnapshotsFrom"] == [BINDING_NAME]
    assert schedule["queue"] == BINDING_NAME


def test_plugin_reconcile_delegates_to_sync_runbook():
    plugin = hook.IronicRunbookPlugin(make_ironic_config())
    conn = mock.MagicMock()
    cache: dict[str, Any] = {}
    spec = {"runbookName": "bios-r740xd-2.23.0", "steps": []}

    with mock.patch.object(
        hook.reconcile_module, "sync_runbook", return_value=["a note"]
    ) as sync_runbook:
        notes = plugin.reconcile(conn, spec, cache)

    assert notes == ["a note"]
    sync_runbook.assert_called_once_with(conn, spec, cache)


def test_main_returns_zero_when_hook_disabled(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    clear_env(monkeypatch)
    set_crd_identity(monkeypatch)
    monkeypatch.setenv(
        "BINDING_CONTEXT_PATH",
        write_binding_context(tmp_path, schedule_context("bios-r740xd-2.23.0")),
    )

    with (
        mock.patch.object(hook.sys, "argv", ["ironic_runbooks.py"]),
        mock.patch(
            "openstack_sync.hooks.framework.get_openstack_connection"
        ) as connect,
        mock.patch("openstack_sync.hooks.framework.patch_resource_status") as status,
    ):
        assert hook.main() == 0

    connect.assert_not_called()
    status.assert_not_called()


def test_main_processes_runbook_as_load_only(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    clear_env(monkeypatch)
    set_crd_identity(monkeypatch)
    monkeypatch.setenv(f"{ENV_PREFIX}_ENABLED", "true")
    monkeypatch.setenv(f"{ENV_PREFIX}_STATUS_ENABLED", "true")
    monkeypatch.setenv(
        "BINDING_CONTEXT_PATH",
        write_binding_context(tmp_path, schedule_context("bios-r740xd-2.23.0")),
    )

    with (
        mock.patch.object(hook.sys, "argv", ["ironic_runbooks.py"]),
        mock.patch(
            "openstack_sync.hooks.framework.get_openstack_connection",
            return_value=mock.MagicMock(),
        ) as connect,
        mock.patch("openstack_sync.hooks.framework.patch_resource_status") as status,
    ):
        assert hook.main() == 0

    connect.assert_called_once_with("infrasetup", "understack")
    assert status.call_args.kwargs["sync_status"] == "Synced"
    assert status.call_args.kwargs["crd_kind"] == CRD_KIND
    assert status.call_args.kwargs["crd_resource"] == CRD_RESOURCE
    assert status.call_args.kwargs["message"] == (
        "Successfully reconciled ironic runbook CR; "
        f"needs manual action: {LOAD_ONLY_NOTE}"
    )
