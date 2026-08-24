#!/usr/bin/env python3
"""Shell-operator hook for Ironic runbook synchronization."""

from __future__ import annotations

import logging
import sys
from typing import Any

from openstack_sync.hooks.framework import HookConfig
from openstack_sync.hooks.framework import SyncPlugin
from openstack_sync.hooks.framework import build_crd_hook_config
from openstack_sync.hooks.framework import hook_enabled
from openstack_sync.hooks.framework import hook_inputs
from openstack_sync.hooks.framework import run_hook
from openstack_sync.hooks.framework import run_sync
from openstack_sync.plugins.ironic.runbooks import reconcile as reconcile_module
from openstack_sync.plugins.ironic.runbooks.config import BINDING_NAME
from openstack_sync.plugins.ironic.runbooks.config import ENV_PREFIX

LOG = logging.getLogger(__name__)


class IronicRunbookPlugin(SyncPlugin):
    """Load IronicRunbook CRs through the openstack-sync framework."""

    noun = "ironic runbook CR"

    def wait_for_api(self, _conn: Any) -> None:
        LOG.debug("Skipping Ironic readiness probe until API reconciliation exists")

    def reconcile(self, conn: Any, spec: dict[str, Any], cache: Any) -> list[str]:
        return reconcile_module.sync_runbook(conn, spec, cache)


def main() -> int:
    def run(contexts: list[dict[str, Any]]) -> int:
        if not hook_enabled(ENV_PREFIX):
            return 0
        config = HookConfig.from_env(ENV_PREFIX, binding_name=BINDING_NAME)
        return run_sync(IronicRunbookPlugin(config), hook_inputs(contexts, config))

    return run_hook(lambda: build_crd_hook_config(ENV_PREFIX, BINDING_NAME), run)


if __name__ == "__main__":
    sys.exit(main())
