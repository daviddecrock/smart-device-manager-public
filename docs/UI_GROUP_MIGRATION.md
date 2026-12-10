# UI-created Home Assistant group migration

## Scope

Extend per-logical-device migration to Home Assistant Core group config entries.
YAML-defined groups remain covered by YAML reference discovery. UI-created
groups are changed only through Home Assistant config-entry APIs; SDM must never
edit Home Assistant `.storage` files directly.

## Supported group types

Support all 13 Core group types discovered by `group_discovery.py`:
`binary_sensor`, `button`, `calendar`, `cover`, `event`, `fan`, `light`,
`lock`, `media_player`, `notify`, `sensor`, `switch`, and `valve`.
Use the same member-domain rules as the matching Home Assistant Core config
flow. Sensor groups may contain `sensor`, `number`, and `input_number`.

## Preview and exclusions

- Compatible groups containing the selected physical source are included by
  default in the per-device preview.
- The preview shows group name, entity ID, group type, member count, source
  entity, proposed SDM target, and compatibility/diagnostic status.
- A group whose type cannot accept the proposed SDM target is blocked until
  the user excludes it or changes the logical-device mapping.
- Exclusion is per group, reversible, persisted in SDM storage, and applies to
  future device migrations until the user re-includes the group.
- A central excluded-groups list shows name, entity ID, type, exclusion reason
  and current status. It provides only a re-include action, never a migrate
  action. Re-inclusion returns the group to the normal migration preview.
- Excluded groups are omitted from migration counts and transaction changes.

## Transaction and recovery

Group member changes are part of the same logical-device transaction as YAML
and dashboard changes. Before the first write, SDM validates every group entry,
checks that its options still match the preview, and creates a verified backup
of the complete original options object.

SDM updates only the `entities` option through `hass.config_entries` and reloads
the group config entry. It verifies the resulting options and loaded state.
Any failure triggers rollback of all already changed group entries, YAML files,
and dashboards. Rollback first validates every backup and checks for drift;
if any resource has been changed externally, the complete rollback is blocked
before any resource is restored.

Transaction history records the affected group entry IDs and group entity IDs.
Transactions that touch the same UI group must be rolled back newest first.
Independent groups have separate resource scopes. Independent entity
migrations in the same YAML file can also be rolled back in either order when
their source/target entity references do not overlap; genuinely overlapping
entity migrations still require reverse order. Legacy transactions without
mapping metadata remain conservatively protected.

## Required tests

- Every one of the 13 Core group types can be discovered and compatibility
  checked.
- Compatible groups are selected by default; incompatible target domains block.
- Excluding a group persists across storage reload and removes it from counts
  and transaction items; re-including restores it to preview.
- The excluded-groups list contains diagnostics and no migrate action.
- Successful migration updates only the intended member IDs and preserves
  every other config-entry option.
- Group reload and post-update options are verified.
- Failure after any partial group/file/dashboard write rolls all resources back.
- Missing entries, stale options, incompatible types, external drift, backup
  corruption, and reload failures fail closed without partial success.
