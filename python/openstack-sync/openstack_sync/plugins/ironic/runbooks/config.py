"""Ironic runbook plugin constants."""

from __future__ import annotations

#: Env prefix the Helm chart uses for this plugin's variables.
ENV_PREFIX = "IRONIC_RUNBOOK"

#: shell-operator binding label for the CRD watch.
BINDING_NAME = "ironic-runbooks"

#: Status note while this plugin only loads CRs through the framework.
LOAD_ONLY_NOTE = "Ironic API reconciliation is pending and only the CR was loaded"
