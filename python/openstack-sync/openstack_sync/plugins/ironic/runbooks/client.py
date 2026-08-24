"""Ironic runbook API calls.

Neither client library covers the whole CRD: openstacksdk's ``Runbook`` resource
models none of ``description``, ``traits`` or ``disable_ramdisk``, and
ironicclient's ``RunbookManager`` rejects ``disable_ramdisk`` on create and
offers no bulk trait write. So this module drives the runbook endpoints through
the baremetal proxy's HTTP session -- a keystoneauth ``Adapter`` -- at
:data:`RUNBOOK_MICROVERSION`.

Two things the session leaves to the caller, both handled here:
``Proxy.request`` returns a non-2xx response instead of raising, so every call
passes it through :func:`openstack.exceptions.raise_from_response` to get a typed
``NotFoundException`` or ``ConflictException``; and the microversion is
per-request, so every request states it and :func:`check_microversion` confirms
once that the cloud can serve it.

Runbooks are addressed by name, which is unique in Ironic and is what the CR
names them by.
"""

from __future__ import annotations

import logging
from typing import Any

from openstack import exceptions as openstack_exceptions
from openstack import utils as openstack_utils

from openstack_sync.plugins.common import ConfigError
from openstack_sync.plugins.common import wait_for_openstack_api
from openstack_sync.plugins.ironic.runbooks.config import RUNBOOK_MICROVERSION

LOG = logging.getLogger(__name__)

_RUNBOOKS_PATH = "/runbooks"


# ---------------------------------------------------------------------------
# Readiness
# ---------------------------------------------------------------------------


def _version_tuple(microversion: str) -> tuple[int, ...]:
    """Return *microversion* as a comparable tuple of ints."""
    try:
        return tuple(int(part) for part in str(microversion).split("."))
    except ValueError as exc:
        raise ConfigError(
            f"Ironic reported an unusable API microversion {microversion!r}"
        ) from exc


def check_microversion(conn: Any) -> None:
    """Raise unless the cloud can serve :data:`RUNBOOK_MICROVERSION`.

    Called at readiness so a cloud that cannot is named for it, rather than
    turning up as a 406 mid-reconcile.

    Raises:
        ConfigError: When the version cannot be determined or is too old.
            Neither is transient, so callers must not retry it.
    """
    supported = openstack_utils.maximum_supported_microversion(
        conn.baremetal, RUNBOOK_MICROVERSION
    )
    if supported is None:
        raise ConfigError(
            "Could not determine the Ironic API microversion; the baremetal "
            "endpoint did not report its supported versions, so the runbook "
            f"API cannot be used (requires {RUNBOOK_MICROVERSION})"
        )
    if _version_tuple(supported) < _version_tuple(RUNBOOK_MICROVERSION):
        raise ConfigError(
            f"Ironic supports API microversion {supported} but this hook "
            f"requires {RUNBOOK_MICROVERSION} for runbook descriptions and "
            "traits; upgrade Ironic or disable the ironicRunbooks hook"
        )


def wait_for_runbook_api(
    conn: Any,
    retries: int = 30,
    delay: float = 10.0,
) -> None:
    """Poll until the runbook API is reachable and listable.

    Listing, not just reaching the endpoint: a token that cannot read runbooks
    fails every reconcile that follows.
    """

    def probe() -> None:
        check_microversion(conn)
        list_runbooks(conn, limit=1)

    wait_for_openstack_api("Ironic", probe, retries=retries, delay=delay)


# ---------------------------------------------------------------------------
# Requests
# ---------------------------------------------------------------------------


def _request(conn: Any, method: str, path: str, **kwargs: Any) -> Any:
    """Send one baremetal request and raise for any non-2xx response."""
    response = conn.baremetal.request(
        path, method, microversion=RUNBOOK_MICROVERSION, **kwargs
    )
    openstack_exceptions.raise_from_response(response)
    return response


def _json_body(response: Any) -> dict[str, Any]:
    """Return the JSON body of *response*, or an empty dict when it has none."""
    if not response.content:
        return {}
    body = response.json()
    return body if isinstance(body, dict) else {}


def list_runbooks(conn: Any, limit: int | None = None) -> list[dict[str, Any]]:
    """Return every runbook visible to these credentials, with all fields."""
    params: dict[str, Any] = {"detail": "true"}
    if limit is not None:
        params["limit"] = limit
    response = _request(conn, "GET", _RUNBOOKS_PATH, params=params)
    runbooks = _json_body(response).get("runbooks", [])
    return [runbook for runbook in runbooks if isinstance(runbook, dict)]


def get_runbook(conn: Any, name: str) -> dict[str, Any] | None:
    """Return the runbook named *name*, or None when Ironic does not have it."""
    try:
        response = _request(conn, "GET", f"{_RUNBOOKS_PATH}/{name}")
    except openstack_exceptions.NotFoundException:
        return None
    return _json_body(response)


def create_runbook(conn: Any, payload: dict[str, Any]) -> dict[str, Any]:
    """Create a runbook from *payload* and return it as Ironic stored it."""
    response = _request(conn, "POST", _RUNBOOKS_PATH, json=payload)
    return _json_body(response)


def patch_runbook(conn: Any, name: str, patch: list[dict[str, Any]]) -> dict[str, Any]:
    """Apply a JSON patch to the runbook named *name*."""
    response = _request(conn, "PATCH", f"{_RUNBOOKS_PATH}/{name}", json=patch)
    return _json_body(response)


def delete_runbook(conn: Any, name: str) -> None:
    """Delete the runbook named *name*, treating an absent one as success."""
    try:
        _request(conn, "DELETE", f"{_RUNBOOKS_PATH}/{name}")
    except openstack_exceptions.NotFoundException:
        LOG.info("Runbook %s is already absent from Ironic", name)


def set_traits(conn: Any, name: str, traits: list[str]) -> None:
    """Replace every trait on the runbook named *name* with *traits*.

    One request for the whole set, so the runbook is never left matching a
    partial set of nodes. An empty list clears them.
    """
    _request(conn, "PUT", f"{_RUNBOOKS_PATH}/{name}/traits", json={"traits": traits})
