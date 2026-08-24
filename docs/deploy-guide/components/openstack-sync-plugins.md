---
kustomize_paths:
- components/openstack-sync-plugins
deploy_overrides:
  helm:
    mode: none
  kustomize:
    mode: second_source
---

# openstack-sync-plugins

Deploys OpenStack sync custom resources as Kustomize/raw YAML.

It does not ship CRDs, hook code, or operator RBAC. CRDs and hook execution are owned by
`openstack-sync-operator`; this Application applies the CRs that hooks read.

Enable the Application with `site.openstack_sync_plugins.enabled`.

## Deployment Scope

- Cluster scope: site
- Values key: `site.openstack_sync_plugins`
- ArgoCD Application template: `charts/argocd-understack/templates/application-openstack-sync-plugins.yaml`

## How ArgoCD Builds It

{{ component_argocd_builds() }}

## Deployment Repo Content

{{ secrets_disclaimer }}

Shared Neutron router flavor CRs that should apply to all clusters live in the
understack repo under:

`components/openstack-sync-plugins/neutron-router-flavors/`

Ironic runbook CRs are site data today. Shared hardware runbooks can live in the
deployment repo under:

`<deploy-repo>/hardware/runbooks/`

The shared data entrypoint is:

`components/openstack-sync-plugins/kustomization.yaml`

Cluster-specific CRs live in the deployment repo under
`<deploy-repo>/<site>/openstack-sync-plugins/` and are listed by that directory's
`kustomization.yaml`.

Hook enablement is separate. Set `plugins.neutronRouterFlavors: true` or
`plugins.ironicRunbooks: true` in
`<deploy-repo>/<site>/openstack-sync-operator/values.yaml` only after the site
is pinned to an operator image built with the matching hook under `/hooks/`.

`plugins.<name>: false` does not stop this Application from creating that
plugin's CRs. It only disables the operator hook that processes those CRs. To
stop creating the CRs, disable `site.openstack_sync_plugins.enabled` or remove
the CR files from the relevant `kustomization.yaml`.

Plugin CR files use published editor schemas under `schema/openstack-sync/`.
Those schemas validate the data under `spec`, not the Kubernetes wrapper fields.
Kubernetes validates required fields, types, enums, and defaults through the
operator-owned CRD when ArgoCD applies the CR. The editor schemas are stricter
about unknown spec fields, so add new schema fields with the matching
operator hook/CRD change when a plugin needs new data.

## Running a Synced Ironic Runbook

Syncing a runbook does not execute it. Once the hook reports `Synced`, run it
against a node with whichever command matches the node's provision state:

```bash
# node in 'manageable' state
openstack baremetal node clean <node-uuid> --runbook <runbook-name>

# node in 'active' or 'available' state
openstack baremetal node service <node-uuid> --runbook <runbook-name>

# watch progress
openstack baremetal node show <node-uuid> -f value -c provision_state
```

Ironic only runs a runbook on a node that carries all of the runbook's
`spec.traits`, so add them to the node first:

```bash
openstack baremetal node add trait <node-uuid> CUSTOM_DELL_IDRAC
```

From workflow code, `understack_workflows.ironic_node.transition` wraps the same
call and waits for the node to come back to its starting state:

```python
transition(node, "clean", expected_state="manageable", runbook=runbook_uuid)
```

One coupling to be aware of when naming runbooks: the trait-driven firmware path,
`apply_firmware_updates` in `understack_workflows/ironic_node.py`, reads a node's
`CUSTOM_FIRMWARE_UPDATE_*` traits and resolves each one to a runbook **by name**.
A runbook meant to be found that way must therefore be named for the trait, even
though `spec.runbookName` otherwise accepts any URL-safe name.
