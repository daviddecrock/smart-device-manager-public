# SDM universal Home Assistant configuration discovery

Status: design baseline for Phase 2A. This document describes read-only discovery only. It does not authorize configuration edits.

## Goals

SDM must not assume a fixed Home Assistant directory layout, filename convention, package folder, or preference for UI versus YAML. The discovery layer must be reusable across installations and must rediscover configuration after users add, remove, or reorganize files and packages.

The inventory must distinguish:
- **Active and resolved**: loaded by Home Assistant or exposed through a supported runtime API.
- **Discovered but not confirmed active**: a YAML file or blueprint exists under the configuration directory, but SDM cannot prove Home Assistant loads it.
- **Partially understood**: SDM can identify a possible reference but cannot safely determine its runtime meaning.
- **Unsupported / opaque**: the integration or storage format does not expose a supported read interface.
- **Skipped**: deliberately excluded for safety or because it is generated.

A scan result must never imply complete coverage when some sources are opaque or skipped.

## Discovery layers

### 1. Home Assistant runtime and registries

Use supported Home Assistant APIs for loaded entities, entity/device registries, config entries, automation/script/scene/group usage finders, and integration-specific supported APIs where available. This covers UI-managed and loaded configuration without reading private storage formats directly.

The entity/device registry is metadata, not a complete usage index. Registry entries must not be treated as proof that an entity is referenced by an automation or script.

For static YAML `device_id` references, SDM may perform a read-only lookup by Home Assistant device ID using the public device-registry API. The result is limited to `registered`, `not_in_registry`, or a lookup-unavailable/error status. `not_in_registry` is not automatically labelled stale: it is only evidence that the ID did not resolve in the registry at scan time. Registry names, manufacturers, models, identifiers, connections, and config-entry details are never copied into the YAML discovery result. A registry match is not proof that the automation is loaded, enabled, or currently executing.

For each YAML device reference, SDM may also query Home Assistant's public runtime
finders `automations_with_device()` and `scripts_with_device()`. Store only the
matching automation/script entity IDs and an explicit lookup status. A positive
match confirms that a loaded runtime automation or script currently reports the
device ID as a reference; it does not prove that the matching entity originated
from the YAML file or line being scanned. A no-match result means only that the
queried runtime indexes did not report a match. It does not prove that the YAML
reference is unused, invalid, disabled, or stale. Missing APIs and lookup failures
must be reported separately and must not interrupt the overview.

### 2. YAML include graph (syntax-only)

The active file-reachability graph is discovered by composing YAML into syntax nodes, not by constructing configuration values. This is deliberate: Home Assistant's normal loader resolves `!secret` from secret files and `!env_var` from the process environment. Those values must never enter SDM's discovery inventory.

The syntax-only adapter follows the five Home Assistant include directives and records relative source/target paths, directive type, and source line. It never returns ordinary YAML values. It is a file-reachability graph only: it does not construct the effective configuration, validate domain schemas, or calculate package merge results.

The implementation must be tested against Home Assistant's loader behavior for every supported Core version. If include behavior changes, the graph must become partial until the adapter and tests are updated. Runtime APIs remain the source of truth for loaded resources.

### 3. Broad configuration-directory discovery

Independently enumerate YAML files below the configured Home Assistant configuration directory, including newly added subdirectories and package folders. This is a discovery fallback, not proof that every discovered file is loaded.

For every file, record a relative path, extension, parse result, and whether it is known to be active. Do not assume filenames such as `automations.yaml`, `scripts.yaml`, or `scenes.yaml`.

Do not follow symlinks outside the configuration directory. Apply file-count, file-size, directory-count, recursion-depth, and execution-time limits. The broad directory scanner uses explicit maximum file, directory, directory-entry, depth, file-size, and cooperative wall-clock scan-time budgets. Directory enumeration is streamed from an opened directory descriptor where supported, with identity and metadata checks before and after enumeration; a replaced or changing directory is discarded. Each discovered YAML path is checked against its captured file identity and metadata before it is added to the inventory. Reaching a checked budget or detecting a concurrent filesystem change marks the result partial. A single filesystem operation may still take longer than the cooperative time budget. The active YAML include graph also applies independent global limits to visited include directories and directory entries, in addition to file count, nesting depth, per-file size, and aggregate bytes; reaching a checked budget marks the result partial. Filesystem enumeration itself may take longer than the budget before control returns to the scanner. Detect duplicate paths and include cycles.

### 4. UI-managed configuration and storage

Use Home Assistant's public/runtime interfaces for UI automations, scripts, scenes, dashboards, helpers, and other supported resources. Do not write directly to `.storage` files. Do not parse private storage formats as the primary source of truth.

### 5. Dashboards

Scan all dashboards exposed by the Lovelace API, including storage and YAML dashboards where their configuration can be loaded. Traverse nested cards, sections, views, badges, headers, footers, entity rows, and custom-card configuration with an iterative walker bounded to 250,000 nodes and depth 128 per dashboard.

A textual match in Markdown, JavaScript, CSS, or custom-card code is a candidate, not automatically an executable entity reference. Keep the location and context classification so the user can review it.

Strategy-generated dashboards and dashboards that cannot be loaded must be reported as skipped with a reason. If a dashboard exceeds either traversal bound, discard all partial results from that dashboard and continue with the remaining dashboards. Apply these bounds to both the SDM-specific match scan and the broader entity-candidate inventory. After Home Assistant loads a dashboard through the Lovelace API, CPU-intensive traversal and candidate extraction run in the executor; dashboard API access remains on the event loop. Worker results are returned to the event loop before the overview is updated.

### 6. Templates, blueprints, and dynamic references

Inspect loaded automation/script/template configuration and discovered blueprint files where readable. Classify references as:
- static entity ID;
- static list or mapping of entity IDs;
- Jinja/template expression;
- variable/substitution-based value;
- device or area reference;
- free-text/code occurrence;
- unknown.

Do not evaluate templates, execute scripts, or attempt to resolve arbitrary runtime expressions. A dynamic reference must not be rewritten automatically unless its full behavior can be proven safe.

Blueprint inputs and placeholders must be preserved; a blueprint reference is not equivalent to a concrete runtime entity reference.

## YAML and include coverage

The design must account for Home Assistant include mechanisms and package merge modes, including nested includes and directory includes. Examples include `!include`, `!include_dir_list`, `!include_dir_named`, `!include_dir_merge_list`, and `!include_dir_merge_named`.

The syntax-only graph parser must not call YAML constructors. It recognizes include tags as syntax nodes and does not evaluate `!secret`, `!env_var`, templates, or other custom tags. The include-graph parser counts scalar, sequence-start, and mapping-start parser events before composing each file, with both a 50,000-node per-file limit and a 250,000-node aggregate limit across the include graph. Its node-graph traversal is iterative and alias-cycle-safe. The entity-reference reader opens each reachable YAML file through a non-following, non-blocking descriptor where supported, accepts only regular single-link files, enforces per-file and aggregate byte limits while reading, and verifies file identity and metadata before accepting the content. A concurrent replacement, mutation, or read failure makes the reference inventory partial. Directory include candidate selection is intentionally constrained to the behavior verified in Home Assistant Core: recursive visible directories, sorted YAML filenames, `.yaml` suffix, and exclusion of `secrets.yaml`. Direct includes may target `.yml` files.

This adapter reports file reachability, not merge order or effective values. All four directory include directives have the same reachable-file set for discovery purposes, but their runtime list/dictionary/merge behavior is not reconstructed. The broad directory scan supplements the graph so newly added or currently unreferenced YAML files can be surfaced without pretending they are active.

YAML anchors, aliases, custom tags, secrets, and Home Assistant-specific tags must not be flattened and rewritten by the discovery layer. Discovery is read-only.

## Safety and privacy

- Phase 2A performs no writes to user configuration.
- Never return raw YAML values or whole file contents to the frontend.
- Do not expose secret values, credentials, tokens, passwords, or contents of secret stores.
- Treat `secrets.yaml` and other secret-bearing sources as opaque; do not index their values for entity references.
- Report only safe metadata, entity IDs, classifications, and relative source locations.
- Do not follow paths outside the configured configuration directory.
- Limit scanning to avoid blocking the Home Assistant event loop; filesystem and parsing work belongs in an executor or bounded background task.
- A parse error in one file must not abort the entire inventory.
- Never silently omit a file: report scan errors and skipped sources.

## Coverage model

Each source and each reference receives an explicit status and reason. A global scan summary includes:
- discovered files and directories;
- active/resolved sources;
- unconfirmed YAML files;
- scanned runtime resources;
- static references;
- dynamic/ambiguous candidates;
- unsupported/opaque sources;
- skipped sources and parse errors;
- scan timestamp and Home Assistant version.

The UI must avoid a single misleading "100% detected" claim. It should show what was scanned, what could not be inspected, and why.

## Blueprint reference discovery

Blueprint YAML is discovered separately from the configuration-root include graph because files under the top-level `blueprints/` directory are not necessarily included by `configuration.yaml`. The read-only inventory parses only blueprint files already found by the bounded YAML directory scan.

Static `entity_id`, `entity_ids`, group-member, and device-ID fields are recorded with relative paths and source lines. Blueprint `!input` values and Jinja expressions are treated as opaque dynamic references. Input names and template contents are never returned; only the source location and a safe reason are retained. Other custom tags, including secret-bearing tags, are not interpreted or exposed.

A discovered blueprint file is not proof that the blueprint has been imported, instantiated, or used by an automation/script. Blueprint references are therefore not merged into the active include-graph references and are not assigned runtime-use claims. A missing blueprint directory is reported as `not_present` only when the broad YAML directory scan completed; an incomplete directory scan yields `partial`.

## Runtime correlation for YAML references

For each static YAML entity reference, SDM may query Home Assistant's public runtime indexes for loaded automations, scripts, groups, and Home Assistant-platform YAML scenes. The inventory stores only matching entity IDs and explicit lookup statuses. Device references are correlated with automation and script finders only. Synchronous YAML correlation is capped at 500 unique entity IDs and 500 unique device IDs per overview build; device-registry membership lookups share the device-ID cap. References beyond a cap are explicitly marked `not_checked_limit`, and the corresponding lookup summary is partial; SDM does not silently treat them as unmatched.

The group finder reports loaded group entities that contain the entity. The scene finder used here is specifically `homeassistant.components.homeassistant.scene.scenes_with_entity`: it covers scenes loaded through Home Assistant's built-in YAML scene platform, not every possible scene source. The result is therefore labelled `homeassistant_yaml_scenes`, not a generic all-scenes claim.

A positive match means a currently loaded resource reports that entity/device ID as a reference. It does not identify the source file or line from which that runtime resource was loaded. The resource may originate from YAML, the UI, a package, or another supported loader. SDM must therefore never attribute a runtime match to the YAML reference's recorded path or line.

A no-match means only that the queried loaded runtime indexes did not report a match at scan time. It does not prove the YAML reference is unused, invalid, disabled, or stale. In particular, an empty `homeassistant_yaml_scenes` result says nothing about scenes managed through other integrations or sources. Missing APIs and lookup failures remain explicit and non-fatal.

Home Assistant Core's automation, script, group, and built-in YAML scene finder APIs return entity IDs only; they do not expose YAML source provenance. Runtime correlation is evidence about loaded usage, not source attribution.

## Future migration boundary

Phase 2A is read-only. Later migration phases may modify only source types with a tested, lossless edit strategy and a successful backup. Unknown, dynamic, opaque, generated, or uneditable sources require review or remain untouched.

Before any future write:
1. create and verify a recovery backup;
2. calculate an exact change set;
3. preserve comments, formatting, anchors, aliases, and unrelated content;
4. validate the proposed result with Home Assistant's configuration validation;
5. apply atomically where possible;
6. verify the resulting runtime behavior;
7. roll back only SDM-owned changes on failure.

The existing **Dashboards meenemen** setting remains the sole dashboard migration control. Its selected value must be captured in the recovery transaction. No second dashboard toggle is to be introduced.

## Phase 2A acceptance criteria

- No fixed configuration filenames or package paths are required.
- Nested and newly added package/include directories are discovered.
- Active sources are distinguished from merely discovered files.
- UI and YAML resources are represented without double-counting.
- Static, dynamic, device-based, and textual matches are distinguished.
- Parse failures and unsupported sources are visible and non-fatal.
- Secret values and raw configuration content never leave the backend.
- Scanning is read-only, bounded, and does not block the Home Assistant event loop.
- Existing SDM functionality and recovery storage tests continue to pass.
- Tests cover different directory layouts, include styles, nested includes, package growth, malformed YAML, symlinks, duplicate references, templates, blueprints, dashboards, and unsupported sources.


## Home Assistant include semantics verified for implementation

The implementation and tests must reflect Home Assistant's documented behavior:

- Directory include directives recurse into subdirectories.
- Directory include directives select files ending in `.yaml`; `.yml` files are not selected by directory includes.
- A direct `!include` can load a `.yml` file.
- `!include_dir_list`, `!include_dir_named`, `!include_dir_merge_list`, and `!include_dir_merge_named` have different data-shaping and merge semantics. They are not interchangeable.
- With `!include_dir_named`, the filename becomes the package key. Package filenames therefore need to be unique across the included directory tree.
- Hidden files/directories and `secrets.yaml` are not ordinary directory-include inputs.

These rules are version-sensitive implementation details and must be covered by tests against the minimum and newest supported Home Assistant versions, not copied into a separate hand-maintained include implementation.

## Secret-safe YAML loading requirement

Home Assistant's YAML loader supports special tags such as `!secret` and `!env_var`. A discovery scan must not expose resolved secret or environment values, nor persist them in its inventory.

The syntax-only implementation must not use Home Assistant's value-constructing loader for discovery. It must count parser events within per-file and aggregate node budgets before composing YAML nodes, then traverse the include graph iteratively without invoking constructors. If a file or include cannot be safely inspected, the affected branch is marked partial rather than falling back to a value-resolving load.

Tests must include sentinel secrets and environment values and assert that neither value appears in logs, returned inventory, exceptions shown to the frontend, or recovery storage.


## Loader integration findings and security gate

The Home Assistant Core loader has been inspected before implementation:

- The core configuration reload helper constructs `Secrets(config_dir)` and passes it to `load_yaml_config_file`.
- The annotated YAML `!secret` constructor calls `Secrets.get`, which reads and returns the actual secret value.
- The annotated YAML `!env_var` constructor reads the process environment directly.
- Include constructors recursively load included files and directory include constructors select and merge files according to their distinct semantics.
- Annotated YAML containers and scalar wrappers can carry source filename and line metadata. This metadata is useful for source attribution, but must not be treated as proof that a value is safe to expose.

Therefore, SDM must not directly serialize, log, persist, or send the result of Home Assistant's ordinary effective-config loader to the frontend. Nor may it instantiate the normal `Secrets` provider for discovery unless a tested design proves that secret files are not read.

The syntax-only adapter has been introduced with the following initial safety contract:

1. YAML nodes are composed without invoking constructors, so `!secret` and `!env_var` are not evaluated.
2. Only relative file paths, include directive names, source line numbers, and safe error reasons are returned.
3. Paths outside the config directory and symlink-based include paths are rejected.
4. Included files are opened without following a final-component symlink where supported, then checked against the opened file descriptor before any YAML bytes are read. Files with multiple hard links are conservatively skipped because their inode may also be reachable outside the configuration tree.
5. YAML is read from the opened descriptor in bounded chunks, with a strict byte limit. File identity, size, and modification metadata are checked again after reading; files that disappear or change during the read are skipped, and read failures are reported without exposing OS error details.
6. Only regular files are read. Descriptors are opened non-blocking where supported so FIFOs and other special filesystem objects cannot stall discovery; non-regular candidates are skipped with a safe reason. Directory traversal has independent global limits for visited directories and entries. Where supported, directories are enumerated through an opened directory descriptor and their identity/metadata are checked before and after enumeration; entries are discarded if the directory is replaced or changes during the scan.
4. Missing files, malformed YAML, include cycles, and configured resource limits produce partial results.
5. Sentinel tests verify that secret values, environment values, secret keys, and malformed source text do not occur in the returned inventory.

The adapter does not reproduce effective configuration values or merge results. It is a reachability index only. This boundary is intentional and must remain explicit in the UI and later migration gates. Tests against the supported Home Assistant Core versions must verify that the graph matches the files selected by Home Assistant's include directives. Any mismatch or unsupported syntax must mark the affected branch partial.


## Opaque YAML template-field inventory

For reachable YAML files and separately discovered blueprint YAML, the syntax-only
reference scanner records the source path, line, and field path of scalar values
containing Jinja delimiters. This broader inventory includes template fields such
as sensor state templates and automation conditions, not only templated
`entity_id` or `device_id` values.

Template source text, literal entity-looking strings inside templates, rendered
values, and evaluated results are never returned. Existing `dynamic_fields`
continues to identify templates specifically used in entity/device/group
reference positions. The separate `template_fields` inventory is only a
location index: it does not prove that a template is loaded, executed, or
currently references a particular entity. Templates are never evaluated.


## Read-only dashboard entity-candidate inventory

In addition to matching known SDM entities, the dashboard scanner builds a separate
inventory of entity-ID-shaped strings found in every loadable Lovelace dashboard.
It traverses nested views, cards, sections, badges, headers, footers, rows, and
custom-card configuration exposed by the Lovelace runtime API.

Each result contains only the candidate entity ID, dashboard/view metadata,
a structural location, card context, and an edit path. The source text, Markdown,
JavaScript, CSS, and template contents are not returned. Candidate detection is
bounded to 20,000 references; reaching the limit marks the inventory partial.
Dashboards that cannot be loaded or are strategy-generated are listed as skipped.

A candidate may be a configured entity, a template literal, a Markdown example,
or a code/text occurrence. It is not proof that the dashboard renders, executes,
or actively uses that entity. The inventory is separate from existing SDM
dashboard matches and does not change dashboard configuration. If the Lovelace
runtime API is unavailable, the inventory reports that it could not be performed.



## Runtime correlation for dashboard entity candidates

After the read-only Lovelace candidate scan, SDM may correlate candidate entity
IDs with Home Assistant's supported runtime indexes for loaded automations,
scripts, groups, and Home Assistant-platform YAML scenes. This is additional
evidence attached to each dashboard candidate; it does not change the candidate's
source classification or prove that the dashboard card itself executes or uses
the entity.

A positive match means only that one of the queried loaded resources currently
reports the entity ID. It does not prove that the matching automation, script,
group, or scene was configured by the dashboard, nor does it establish a link
between that runtime resource and the dashboard path, view, card, or source
location. A no-match result means only that the queried runtime indexes did not
report a match at scan time. It does not prove that the dashboard candidate is
unused, invalid, or stale.

Dashboard correlation is deduplicated by entity ID so repeated appearances in
different cards do not repeat the same runtime lookup. To bound work on large
dashboards, at most 500 unique entity IDs are queried per overview build.
Candidates beyond that budget are explicitly marked `not_checked_limit`, and
the aggregate lookup status becomes `partial`. Missing runtime APIs and lookup
errors remain explicit and non-fatal. Each candidate is classified as
`matched` when any available finder reports a match, even if another finder
fails; a positive match is retained rather than downgraded by an unrelated
lookup failure. A confirmed match remains `matched` even if another finder
fails; that finder-level error is counted separately and still makes the
aggregate lookup status `partial`. Without a match, a candidate is `partial` when at least one
finder is available but another is unavailable or errors, `lookup_error` when
all finders fail with errors, and `unavailable` when no finder can run. A
candidate is `not_found_in_loaded_resources` only when every finder completes
without a match. Aggregate counts distinguish partial candidates from explicit
lookup errors, and the aggregate status is `partial` whenever any candidate is
partial, has a lookup error, or exceeds the unique-entity budget. The runtime classification is labelled
`loaded_automation_script_group_and_homeassistant_yaml_scene_references_not_dashboard_source_attribution`
to prevent source-attribution claims.

This dashboard runtime correlation is separate from the existing YAML runtime
correlation. Both use the same read-only runtime finders, but their source
inventories and interpretation remain separate.


### YAML reference traversal failure handling

YAML reference extraction treats each reachable file as an atomic inventory unit.
If parsing or recursive traversal exceeds the supported nesting depth, SDM records
a safe per-file error and continues with later files. Any references or template
locations collected from the failing file before the traversal error are discarded;
therefore partial per-file traversal cannot be mistaken for a complete inventory.
The overall YAML reference scan is marked partial when such an error occurs.


### YAML parser complexity and alias safety

Each reachable YAML file is limited to 50,000 parser nodes. SDM counts scalar,
sequence-start, and mapping-start events before composing the YAML node graph,
so many tiny values cannot bypass the file-byte budget. Graph traversal is
iterative and has its own 50,000-visit budget to bound repeated alias expansion.
The traversal tracks the current ancestry to stop recursive aliases while still
preserving distinct, legitimate alias paths in the inventory. If either budget
is exceeded, the file is treated atomically: all candidates collected from that
file are discarded, a safe `yaml_complexity_limit_exceeded` error is recorded,
and later files continue to be scanned. YAML parser recursion failures remain
a separate per-file `yaml_nesting_limit_exceeded` condition.


### Replacement-candidate scan efficiency and safety

Replacement detection remains read-only and only proposes candidates; it never
changes an SDM source mapping. When at least one non-button source has been
unavailable long enough to qualify for review, the scan builds one local snapshot
of eligible, available entity-registry entries. Entity states and device-registry
metadata are reused for the duration of that scan. The snapshot is lazy: when all
configured sources are healthy, candidate entities are not enumerated.

Before building the snapshot, SDM determines which non-button sources actually
need review and collects the union of their allowed domains. Registry entries
outside that union are skipped before their state or device metadata is read.
Snapshot entries are grouped by Home Assistant entity domain and indexed
by strong technical signatures: normalized manufacturer/model and
device-class/unit pairs. Each source retrieves only the matching signature
buckets within domains allowed by its logical-device type (for example,
temperature sensors are compared with the `sensor` domain, while switches may
compare `switch` and `light`). The existing compatibility check remains
authoritative, including exclusion of candidates on the same physical device. A matching
manufacturer/model is never allowed to override a conflicting device class or known
unit of measurement; for example, a pressure entity or °F sensor is not proposed as
a replacement for a °C temperature source merely because the hardware model matches.
Entity names alone are never sufficient evidence. The snapshot and indexes are
discarded after the scan and are not persistent caches.

Zigbee2MQTT-knopvervangers gebruiken eveneens een scan-lokale index. De
apparaatlijst en ruwe knopacties worden één keer ingelezen en per actie
geïndexeerd. Per logische knop wordt de event-mapping omgekeerd om alleen
apparaten te selecteren die alle vereiste acties kunnen leveren. De bestaande
uitsluitingen blijven daarna gelden: de huidige bron, reeds aan SDM gekoppelde
apparaten en offline kandidaten worden niet voorgesteld. De index leeft alleen
tijdens de detectieronde.
