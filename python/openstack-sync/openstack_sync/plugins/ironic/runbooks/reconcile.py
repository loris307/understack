"""Load IronicRunbook CRs through the openstack-sync framework."""

from __future__ import annotations

import logging
from typing import Any

from openstack_sync.plugins.ironic.runbooks.config import LOAD_ONLY_NOTE

LOG = logging.getLogger(__name__)


def sync_runbook(_conn: Any, spec: dict[str, Any], _cache: Any) -> list[str]:
    """Record that one IronicRunbook CR was consumed by the framework.

    Ironic API create/update/delete will be added in a separate step. Keeping
    this phase load-only lets the CRD, CR placement, hook registration, RBAC,
    and status feedback loop be validated first.
    """
    LOG.info(
        "Loaded IronicRunbook %s with %s step(s)",
        spec["runbookName"],
        len(spec["steps"]),
    )
    return [LOAD_ONLY_NOTE]
