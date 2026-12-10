# Rollback while retaining the current physical source

Status: implemented on `develop`. This is an opt-in rollback mode and does
not replace or change the default full-rollback path.

## User-visible choices

The rollback flow offers three explicit choices:

1. **Full rollback** — restore the original physical references using the
   existing rollback behavior.
2. **Rollback while keeping the current source** — restore safe configuration
   references to the physical source currently assigned to the SDM logical
   capability, rather than to the source recorded when migration ran.
3. **Cancel** — make no changes.

The current-source mode is opt-in. The selected SDM-to-physical source
assignment is never changed by this mode.

## Implemented behavior

- A read-only preview is available through the
  `smart_device_manager/yaml_migration_rollback_current_source_preview`
  WebSocket command. It reports references that are compatible and references
  that require manual review; preview does not modify files.
- Execution uses the normal rollback command with
  `keep_current_source: true`.
- The current source must be uniquely resolved and available. Compatibility
  checks compare domain, device class and unit, then verify the capabilities
  required by the reference or action.
- Supported static service actions are checked against an explicit
  service-to-capability map. Dynamic, generic or unmapped actions are unknown
  and require manual review rather than being assumed compatible.
- Device-target actions require a complete physical-device inventory and a
  proven compatible action capability. Entity references use the selected
  entity's signature; unrelated unavailable sibling entities do not
  automatically invalidate that entity-level check.
- YAML automations/scripts, supported Lovelace storage and YAML dashboard
  references, and supported UI-group references use their recorded migration
  manifests. This does not imply coverage of arbitrary templates, scenes,
  blueprints, custom integrations, executable card code or unsupported
  storage formats.
- The mode does not change the SDM logical entity ID, unique ID or current
  physical source assignment.
- Safe independent components can be restored while incompatible or unknown
  references are left untouched for manual review.
- A partial result remains `rollback_pending`; it is not reported as a
  successful complete rollback. The per-reference/component results and
  recovery material are persisted so a retry can process remaining work
  without rewriting components already verified.
- User edits, unrelated configuration and deleted automations are not
  overwritten or recreated. Ambiguous changes fail closed rather than using
  whole-file replacement.

## Outcome reporting

Rollback verification records the affected resource and its outcome. Depending
on the resource, statuses distinguish restored, skipped for manual review,
failed and work not run. Manual-review results include a machine-readable
reason and, where available, the missing capabilities and exact reference
location. A rollback containing unresolved manual-review work remains partial
and retryable.

## Verification

The automated test suite covers the registered preview/execution WebSocket
path, a compatible replacement source, preservation of the logical entity
identity and current source assignment, indexed YAML action-path parsing, and
a partial rollback followed by a retry that processes only the remaining
incompatible reference after its required capability becomes available.

The full CI matrix has passed on Home Assistant 2026.9.2 and 2026.11.1,
including Ruff, Hassfest and HACS validation.

These automated checks do not replace the controlled practical test on a
separate Home Assistant installation. No live Home Assistant test or
deployment is implied by this implementation status.

## Safety boundary

- Full rollback remains the default unless the user explicitly selects
  current-source retention.
- No automatic fallback source is selected.
- Unknown or incomplete compatibility data is never treated as proof.
- No live Home Assistant configuration is changed by the automated tests.
