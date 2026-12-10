# Capability discovery and reconciliation

## Product rule

SDM may expose only behavior the currently configured physical device supports.
Replacing a physical source must not change an existing SDM entity's identity or
silently introduce unsafe behavior.

## Required behavior

1. **Preserve identity.** Existing SDM entity IDs and unique IDs remain stable
   when a source is replaced or its capabilities change.
2. **Reflect current supported features.** Existing logical entity platforms
   derive supported features, modes, and optional attributes from the live source.
   A feature that disappears from an available source is no longer offered.
3. **Discover sibling capabilities.** When a physical source belongs to a
   Home Assistant device, inspect its other enabled operational entities. New
   sensor or control entities on that device may represent additional
   capabilities not covered by the existing logical entity.
4. **Suggest, never silently create.** Newly discovered capabilities may be
   shown as suggested additional logical devices. SDM must not create extra
   logical entities or change a logical device's type without user approval.
5. **Distinguish absence from outage.** Unknown/unavailable states, missing
   state, a disconnected integration, or an incomplete device inventory are
   not proof that a capability was permanently removed. Keep the last known
   capability snapshot and defer reconciliation until the source is confirmed
   available.
6. **Treat confirmed changes explicitly.** Once the source is available and its
   current metadata is complete, report added and removed capabilities. Do not
   delete existing logical entities or rewrite automations automatically.
7. **Require review for ambiguity.** If entity-to-device identity, capability
   semantics, or source metadata are ambiguous, report the uncertainty and do
   not infer equivalence from names or domains alone.
8. **No automatic failover.** Capability discovery never chooses another
   physical source. Ordinary logical devices retain exactly one configured
   source. A second independent button source remains a button-only exception.

## Snapshot model

A snapshot is tied to the logical subentry and the selected physical source. It
contains the source entity ID, Home Assistant device ID when known, a sorted
capability set, and the operational sibling entities that support those
capabilities. It is updated only from a confirmed available source and a
complete registry view.

A comparison has one of these outcomes:

- `baseline`: first confirmed snapshot; no change is inferred.
- `unchanged`: same source and same capability set.
- `changed`: confirmed additions and/or removals; persist a pending review.
- `temporarily_unavailable`: keep the prior snapshot and make no change claim.
- `source_missing`: keep the prior snapshot and require the user to repair the
  source mapping.
- `incomplete`: keep the prior snapshot and defer comparison.

The pending review remains visible until acknowledged. The panel offers an explicit
add flow for newly discovered sibling entities, prefilled with the suggested
source; the user must still confirm the logical-device type and submit the flow.
Acknowledgement is bound to a snapshot review token. The server re-discovers the
source before accepting it, so a stale panel cannot acknowledge a newer change.
Acknowledgement updates the baseline; it does not create or delete logical entities.

## Initial implementation boundary

The first implementation should:
- discover capabilities from the selected source and enabled sibling entities;
- compare confirmed snapshots and persist pending changes;
- expose additions/removals and suggested source entities in the SDM overview;
- preserve snapshots during outages and incomplete inventories;
- add tests for source replacement, feature addition/removal, temporary
  unavailability, missing source, incomplete inventory, and stable entity IDs.

It must not:
- auto-create or auto-delete logical devices;
- change an existing logical device's type;
- migrate YAML or dashboard references as a side effect;
- treat an unavailable entity as a removed capability.
