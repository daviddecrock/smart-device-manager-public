# SDM migration recovery

## Scope and safety model

SDM migrates one logical device per transaction. Every supported static
reference to every active physical source of that device is part of the same
transaction. YAML files, Lovelace storage dashboards and Lovelace YAML
dashboards are mandatory; there is no dashboard skip path or global YAML-only
bulk action.

The dashboard inventory is deliberately conservative:
- Exact references in supported entity fields are candidates for migration.
- Templates and executable card code are never evaluated or text-replaced.
- Unresolved dynamic dashboard templates/code, skipped dashboards, incomplete
  scans, ambiguous mappings, unknown entity fields or unsupported dashboard
  structures block the entire device migration.
- YAML dashboard references must map to exact source spans in the active file.
  References coming from includes or other untraceable structures are blocked.

## Persistent recovery register

The separate `migration_recovery` section in the existing Home Assistant
Store persists transactions and backups. The existing storage version remains
unchanged; older SDM storage receives the missing structure additively.

A transaction stores:
- immutable scope, source-to-SDM mappings and dashboard inclusion;
- affected UI group config-entry IDs with original and migrated option snapshots;
- backup IDs and migration status;
- every affected file, its original and migrated SHA-256, file mode and
  rollback verification details.

Backups are normalized to strict JSON and receive a SHA-256 checksum. A
transaction cannot move to `backed_up` or `applying` until every backup
exists, belongs to the transaction and passes integrity validation. The same
integrity check is performed again immediately before the first write.

## Per-device transaction

The admin-only apply action performs a fresh scan and revalidates the complete
per-device plan. The execution layer then:

1. Requires a complete YAML and dashboard scan, zero blocked items, zero
   unresolved dynamic references, zero scan errors and at least one safe YAML, dashboard or UI-group
   change. A group-only transaction is valid when its group changes have passed
   the same preflight and backup checks.
2. Resolves every affected path inside the Home Assistant configuration
   directory. Absolute paths, path traversal, symlinks, hardlinks and
   non-regular files are rejected.
3. Builds exact before/after snapshots for all affected YAML files and
   dashboards. Storage dashboards are serialized using Home Assistant's JSON
   storage format; YAML dashboards are edited at exact scalar source spans.
4. Checks the full file set and dashboard runtime identities before creating
   any changes. Duplicate paths are rejected.
5. Persists and verifies all backups before marking the transaction
   `backed_up`.
6. Rechecks every original SHA-256 immediately before writing. All affected
   YAML and dashboard files are written through the same atomic file
   transaction. A failure in any file triggers rollback of the complete set.
7. Independently reads every written file, verifies its SHA-256 and refreshes
   the in-memory Lovelace configuration. YAML dashboards are reloaded from
   their written files; storage dashboards receive the verified configuration
   in their runtime cache.
8. Marks the transaction `verified` only after the complete file set,
   dashboard runtime configuration and UI group configuration pass verification.

When the migrated YAML references affect Home Assistant automations, SDM
reloads automations after the file and dashboard/group changes have passed
verification. SDM does not automatically reload scripts or restart Home
Assistant. The active behavior of automations, scripts and devices must still
be checked separately during the practical test.

## Rollback

Rollback validates the complete backup set before changing files or runtime
configuration:
- every backup must exist, belong to the transaction and pass its checksum;
- a file or configuration already matching its original state is treated as
  already restored;
- SDM reverses only the exact changes recorded in the transaction;
- independent edits made after migration are retained;
- if an SDM-owned reference was itself changed, removed or made ambiguous,
  rollback fails closed and reports a conflict instead of overwriting it.

The rollback strategy is specific to each persisted resource:
- ordinary YAML files and YAML dashboards use a conservative three-way text
  merge based on original, SDM-migrated and current content;
- storage dashboards reverse only the recorded entity-reference paths in the
  current dashboard config, retaining edits to other card properties and cards;
- UI-created groups reverse the exact migrated member-list edits while
  preserving independent options and member additions.

All file replacements are atomic and retain the original file mode. Dashboard
runtime state is refreshed from the actual restored file, including any
independent edits retained by the merge. Group entries are reloaded and
verified. A transaction becomes `rolled_back` only after every affected file,
group and dashboard runtime object has passed verification.

If an apply operation fails, SDM attempts an immediate rollback. If rollback
also fails or Home Assistant is interrupted, the transaction remains
`rollback_pending` and can be retried from the migration history after review.

### Recovery after a Home Assistant restart

At SDM startup, recovery metadata is reconciled once per Home Assistant process.
A transaction left in `preparing` is marked `failed` with the reason
`interrupted_before_apply`: the apply phase is not entered until the complete
backup set has been committed as `backed_up`, so no migration file writes have
started in `preparing`. This is a fail-closed classification, not a rollback.

Transactions in `backed_up`, `applying`, `verified` or `rollback_pending` are
preserved unchanged and remain visible in the migration history. SDM does not
automatically restore them during startup. An administrator must review the
transaction and explicitly retry its validated rollback from the panel. Backup
integrity, manifest validity, current file contents and rollback ordering are
checked again before any file is changed. The startup reconciliation is
idempotent and is not repeated by an SDM config-entry reload in the same HA
process.
Independent migrations of different entity references in the same YAML file
may be rolled back in either order. Transactions that overlap an entity
mapping or modify the same UI group must be rolled back newest first. Older
transactions without mapping metadata retain the conservative file-scope guard.

## Current verification boundary

- Migration is per logical device; the former global YAML-only apply action is
  disabled.
- Dashboard references are mandatory and cannot be skipped.
- Dynamic templates and executable dashboard code are never evaluated.
  Unresolved dynamic dashboard content blocks migration until it is reviewed.
- YAML dashboard includes or source positions that cannot be proven exact are
  blocked.
- `verified` confirms the complete on-disk file set by SHA-256, dashboard
  runtime configuration refresh and the expected UI group configuration.
  It does not prove that every automation, script, custom card or physical
  device behaves correctly.
- When automation YAML references are migrated, SDM reloads automations after
  the configuration changes pass verification. Scripts are not automatically
  reloaded and Home Assistant is not restarted. Runtime behavior still belongs
  to the controlled practical test.
- Recovery backups remain in local Home Assistant storage and are not
  included in SDM diagnostics. After a fully verified `rolled_back`
  transaction, the user may choose to keep recovery files or remove them.
  When kept, the backup artifacts are automatically pruned after 7 days,
  measured from the transaction's `updated_at` timestamp (or
  `created_at` when absent). When the user chooses not to keep them, cleanup
  runs after full rollback verification. Only backups explicitly owned by
  that transaction are removed.
- The rollback audit record and its result remain in migration history after
  recovery backup artifacts are removed. This separates the audit trail from
  the files needed to retry recovery.
- `verified` migrations retain their backups because they are still eligible
  for rollback. Failed, pending, preparing, applying and other non-terminal
  recovery states are never automatically pruned. Malformed or timezone-naive
  timestamps are retained rather than guessed. Older transactions without a
  saved choice use the safe default: keep recovery files for the 7-day period.
- Retention is optional housekeeping: if its storage write fails, SDM logs a
  warning, retains the existing recovery records and continues startup.

The full practical test on the user's live Home Assistant installation has
not yet been performed. Use only `docs/controlled-migration-test-plan.md` for
that test. The live test is authorized only after the CI checks are green and
every live safety prerequisite in that plan is satisfied. This authorization
does not permit merging the draft PR, publishing a release, or performing
unrelated live changes.
