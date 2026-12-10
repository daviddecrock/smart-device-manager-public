# Complete migration and guided recovery

## Goal

Keep normal SDM migration deterministic: migrate one complete logical device, including all of its capabilities and every safe reference, or make no changes. Keep selective recovery separate from migration so a conflict during rollback does not prevent other safe components from being restored.

## Migration invariants

1. A normal device migration covers every capability belonging to the selected logical-device parent.
2. All safe, exact YAML, Lovelace dashboard, and supported UI-group references in that scope are included automatically. The migration UI and WebSocket API do not expose per-reference selection or skip controls.
3. A normal migration is fail-closed. An incomplete relevant scan, scan error, unresolved dynamic reference, blocked reference, unresolved legacy device reference, ambiguous mapping, or incomplete dashboard/group inventory blocks the transaction.
4. A blocked normal migration performs no writes. YAML, dashboards, and UI groups are prepared together and applied as one recoverable transaction.
5. Apply rebuilds discovery and the plan while holding the migration lock. Stale source values, changed files, changed dashboard configuration, changed groups, ambiguous mappings, and invalid locations fail before writes.
6. A transaction is successful only after the complete prepared scope has been written and verified. A failed apply must not be reported as a partial success.
7. A normal device migration never leaves the same logical device intentionally half-migrated by letting an administrator deselect references.

## Separate-source migration

A source-specific migration is a distinct workflow, not a way to partially mutate the original logical device.

1. SDM creates or reuses a separate logical child for the selected physical source.
2. Every exact safe reference that SDM can prove belongs to that source is included automatically. There are no per-reference checkboxes.
3. References that are unscanned, dynamic, ambiguous, or otherwise blocked remain attached to the original logical device and physical source. They are not silently redirected.
4. This isolated scope may proceed when unrelated discovery is incomplete because the original logical device continues to own the source for references that were not safely migrated.
5. The child-source migration has its own recovery transaction and rollback scope. It must not be conflated with a full-device migration.

## Recovery invariants

1. Recovery is separate from migration. Selection, where offered during recovery, controls which already-applied components are restored; it never changes the original migration scope.
2. Rollback first attempts all safe remaining components. A conflict in one file or component must not prevent independent safe components from being restored.
3. Every component reports an explicit outcome: restored, failed, skipped, or not run, with a reason.
4. A failed component remains pending and retryable. A retry must not rewrite components already verified as restored.
5. Rollback compares the current value with the value written by the transaction. User edits and unrelated later changes must be preserved.
6. A transaction is never reported as fully rolled back while any component remains failed or pending.
7. Every apply, rollback, recovery choice, retry, conflict, and terminal result creates a durable logbook event.

## Reference kinds

- Static YAML entity references in supported Home Assistant configuration files.
- Lovelace storage and YAML dashboard references.
- Supported Home Assistant UI-group members.
- Dynamic or unresolved references, which remain blockers for normal full-device migration.
- Legacy `device_id` references, which remain blockers until they can be handled safely or explicitly resolved through the supported workflow.

## UI workflow

1. Preview shows the complete migration scope and the safe references that will be included.
2. Safe references are labelled as included; users cannot deselect individual YAML, dashboard, or group references during migration.
3. Blocked references and scan problems are shown with their reasons. The normal migration action remains disabled until the complete scope is safe.
4. For a source-specific migration, SDM clearly explains that it creates a separate logical child and that unknown or blocked references remain with the original logical device.
5. Recovery history shows per-component outcomes and exposes retry/recovery controls separately from migration.

## Required regression matrix

- A full logical-device migration includes every safe YAML, dashboard, and group reference.
- Four safe dashboard references are all included; duplicate or missing UI selection identifiers cannot reduce the count or omit a reference.
- A blocked item or incomplete relevant scan prevents all writes in a normal device migration.
- Dynamic references, unresolved legacy device references, and incomplete dashboard/group scans block normal migration.
- A stale source value, changed file, changed dashboard, or changed group prevents writes before the transaction begins.
- An isolated source migration automatically includes all exact safe references for that source without per-reference selection.
- An isolated source migration leaves unscanned or blocked references attached to the original logical device.
- Separate source migrations remain independently rollbackable.
- A rollback conflict in one file does not prevent safe independent files/components from being restored.
- Retry after partial rollback touches only failed or pending components.
- User edits in migrated or unrelated file locations are preserved.
- Every attempt generates a logbook event, including retries and unchanged high-level statuses.

## Current implementation status

The critical-fixes branch removes per-reference selection from the normal migration UI and apply API. All safe YAML, dashboard, and group references are included automatically. The normal full-device path requires a complete, unblocked preflight and remains fail-closed.

The separate-source workflow is retained as an isolated logical-child transaction. It automatically includes exact safe references for that source; unresolved references remain on the original logical device. This exception does not weaken the normal full-device migration path.

The dashboard reference count is based on actual reference occurrences rather than unique selection keys, so duplicate identifiers cannot under-report the number of included dashboard references.

Recovery remains a separate workstream. Partial rollback, per-component outcomes, and retry safety must continue to be tested independently from migration. Do not merge this branch into `develop` or deploy it to live Home Assistant without explicit approval.