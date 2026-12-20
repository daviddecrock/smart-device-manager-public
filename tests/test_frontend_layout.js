const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");

const frontendPath = path.join(
  __dirname,
  "../custom_components/smart_device_manager/frontend/sdm-panel.js"
);
const source = fs.readFileSync(frontendPath, "utf8");
class MapStorage {
  constructor() { this.values = new Map(); }
  getItem(key) { return this.values.has(key) ? this.values.get(key) : null; }
  setItem(key, value) { this.values.set(key, String(value)); }
  removeItem(key) { this.values.delete(key); }
}

const sandbox = {
  HTMLElement: class HTMLElement {},
  customElements: {
    get() { return undefined; },
    define() {},
  },
  performance: { now: () => 1 },
  document: {
    visibilityState: "visible",
    listeners: new Map(),
    addEventListener(name, callback) { this.listeners.set(name, callback); },
    removeEventListener(name, callback) {
      if (this.listeners.get(name) === callback) this.listeners.delete(name);
    },
  },
  window: { confirm: () => true, sessionStorage: new MapStorage(), setTimeout, addEventListener() {}, removeEventListener() {}, dispatchEvent() { return true; } },
  TextEncoder,
  CustomEvent: class CustomEvent {
    constructor(type, options = {}) { this.type = type; this.detail = options.detail; }
  },
};
vm.runInNewContext(
  source + "\nglobalThis.__SdmPanelForTests = SdmPanel;",
  sandbox,
);
const SdmPanel = sandbox.__SdmPanelForTests;

test("backend terminal rollback state is shared by device cards and recovery history", () => {
  const panel = Object.create(SdmPanel.prototype);
  const completed = {
    status: "rolled_back",
    rollback_terminal: true,
    rollback_verification: { success: true, partial: true },
    backup_count: 5,
  };
  assert.equal(panel._isTerminalRollback(completed), true);
  assert.equal(panel._canRetryRollback(completed), false);

  const incomplete = {
    status: "rolled_back",
    rollback_terminal: false,
    rollback_verification: { success: true, partial: false },
    backup_count: 5,
  };
  assert.equal(panel._isTerminalRollback(incomplete), false);
  assert.equal(panel._canRetryRollback(incomplete), true);

  const legacyCompleted = {
    status: "rolled_back",
    rollback_verification: {
      success: true,
      partial: true,
      component_results: [
        { component: "file", status: "restored" },
        { component: "dashboard_runtime", status: "restored" },
        { component: "automation_runtime", status: "restored" },
      ],
    },
    backup_count: 5,
  };
  assert.equal(panel._isTerminalRollback(legacyCompleted), true);
  assert.equal(panel._canRetryRollback(legacyCompleted), false);
});

test("frontend detects a stale Python WebSocket contract and refuses rollback", async () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._data = { api_contract_version: 0 };
  assert.equal(panel._apiContractCompatible(), false);
  panel._data = {};
  assert.equal(panel._apiContractCompatible(), false);
  panel._data = { api_contract_version: 1 };
  assert.equal(panel._apiContractCompatible(), true);

  const requests = [];
  let toast = "";
  panel._hass = { async callWS(request) { requests.push(request); return {}; } };
  panel._showToast = (message) => { toast = message; };
  panel.t = (key) => key;
  panel._data = { api_contract_version: 0 };
  await panel._rollbackYamlMigration("stale-transaction");
  assert.equal(requests.length, 0);
  assert.equal(toast, "api_contract_mismatch");
});

test("panel scopes overview requests to the active tab", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._data = null;
  panel._tab = "overview";
  assert.equal(JSON.stringify(panel._overviewRequestOptions()), JSON.stringify({
    include_discovery: false,
    include_logical_details: false,
    include_logbook: false,
  }));

  panel._tab = "logical";
  assert.equal(JSON.stringify(panel._overviewRequestOptions()), JSON.stringify({
    include_discovery: false,
    include_logical_details: true,
    include_logbook: false,
  }));

  panel._tab = "migration";
  assert.equal(JSON.stringify(panel._overviewRequestOptions()), JSON.stringify({
    include_discovery: true,
    include_logical_details: true,
    include_logbook: false,
  }));

  panel._tab = "logbook";
  assert.equal(JSON.stringify(panel._overviewRequestOptions()), JSON.stringify({
    include_discovery: false,
    include_logical_details: false,
    include_logbook: true,
  }));

  panel._data = {
    discovery_loaded: true,
    logical_details_loaded: true,
    logbook_loaded: true,
  };
  panel._tab = "overview";
  assert.equal(JSON.stringify(panel._overviewRequestOptions()), JSON.stringify({
    include_discovery: false,
    include_logical_details: false,
    include_logbook: false,
  }));
});

test("overview refresh does not reload inventories and retains previously loaded sections", () => {
  const panel = Object.create(SdmPanel.prototype);
  const oldLogicalDevices = [{ entity_id: "light.sdm_test", dashboards: ["Main"] }];
  const oldDashboardReferences = { scan_status: "complete", references: [{ entity_id: "light.test" }] };
  const oldMigrationPlan = { status: "ready", total: 1 };
  const oldLogEvents = [{ id: "event-1" }];
  const oldRecovery = [{ id: "transaction-1" }];
  panel._data = {
    discovery_loaded: true,
    logical_details_loaded: true,
    logbook_loaded: true,
    logical_devices: oldLogicalDevices,
    dashboards: { scan_status: "complete", scanned: ["Main"] },
    dashboard_entity_references: oldDashboardReferences,
    configuration_discovery: { yaml_entity_references: { references: ["sensor.test"] } },
    yaml_migration_plan: oldMigrationPlan,
    ui_group_helpers: { scan_status: "complete", items: ["group.test"] },
    sdm_log_events: oldLogEvents,
    migration_recovery: oldRecovery,
  };

  const refreshed = panel._mergeOverviewData({
    discovery_loaded: false,
    logical_details_loaded: false,
    logbook_loaded: false,
    logical_devices: [],
    dashboards: { scan_status: "not_loaded", scanned: [] },
    dashboard_entity_references: { scan_status: "not_loaded", references: [] },
    configuration_discovery: {},
    yaml_migration_plan: { status: "not_loaded" },
    ui_group_helpers: { scan_status: "not_loaded", items: [] },
    sdm_log_events: [],
    migration_recovery: [],
    ha: { devices: 12, entities: 34 },
  }, {
    include_discovery: false,
    include_logical_details: false,
    include_logbook: false,
  });

  assert.deepEqual(refreshed.ha, { devices: 12, entities: 34 });
  assert.equal(refreshed.discovery_loaded, true);
  assert.equal(refreshed.logical_details_loaded, true);
  assert.equal(refreshed.logbook_loaded, true);
  assert.equal(refreshed.logical_devices, oldLogicalDevices);
  assert.equal(refreshed.dashboard_entity_references, oldDashboardReferences);
  assert.equal(refreshed.yaml_migration_plan, oldMigrationPlan);
  assert.equal(refreshed.sdm_log_events, oldLogEvents);
  assert.equal(refreshed.migration_recovery, oldRecovery);
});

test("one panel load issues one overview request with scoped options", async () => {
  const requests = [];
  const panel = Object.create(SdmPanel.prototype);
  panel._hass = {
    async callWS(request) {
      requests.push(request);
      return {
        version: "test",
        discovery_loaded: false,
        logical_details_loaded: false,
        logbook_loaded: false,
        logical_devices: [],
        zigbee_devices: [],
      };
    },
  };
  panel._renderAll = () => {};
  panel._data = null;
  panel._error = false;
  panel._tab = "overview";
  panel._loading = false;
  panel._loadInFlight = false;
  panel._loadQueued = false;
  panel._loadQueuedForceRefresh = false;
  panel._migrationBadgeLoaded = false;
  panel._migrationBadgeCount = 0;
  panel._scheduleStartupRefresh = () => {};
  panel.t = (key) => key;
  panel.shadowRoot = { getElementById: () => ({ textContent: "" }) };

  await panel._load();

  assert.equal(requests.length, 1);
  assert.deepEqual(
    [requests[0].include_discovery, requests[0].include_logical_details, requests[0].include_logbook],
    [false, false, false],
  );
  assert.equal(panel._data.discovery_loaded, false);
  assert.equal(panel._data.logical_details_loaded, false);
  assert.equal(panel._data.logbook_loaded, false);
});


test("forced logical deletion always forces a fresh overview after success", () => {
  const start = source.indexOf("async _applyLogicalDelete(");
  const end = source.indexOf("// ---------------------------------------------------------------- dialoog: verwijderen", start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  const handler = source.slice(start, end);
  assert.match(handler, /await this\._load\(true, true\)/);
  assert.doesNotMatch(handler, /await this\._refreshSoon\(true\)/);
});

test("recovery history exposes deletion only for inactive records", () => {
  assert.match(source, /item\.status === "rolled_back" && rollbackVerification\.success === true && !rollbackBusy/);
  assert.match(source, /data-action="recovery-delete"/);
  assert.match(source, /type: "smart_device_manager\/recovery_delete"/);
  assert.match(source, /confirm: true/);
});

test("recovery deletion distinguishes backend failure from overview refresh failure", () => {
  const start = source.indexOf("async _deleteRecoveryTransaction(");
  const end = source.indexOf("async _watchRollbackCompletion(", start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  const handler = source.slice(start, end);
  assert.match(handler, /Herstelgeschiedenis niet verwijderd:/);
  assert.match(handler, /Herstelgeschiedenis is verwijderd, maar het overzicht kon niet worden vernieuwd/);
  assert.doesNotMatch(handler, /Herstelgeschiedenis kon niet worden verwijderd\. De registratie is behouden\./);
});

test("logical device counters count unique parent devices, not individual capabilities", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._data = {
    logical_devices: [
      { id: "switch-left", parent_id: "wall-switch", type: "switch" },
      { id: "switch-right", parent_id: "wall-switch", type: "switch" },
      { id: "blind-position", parent_id: "blind", type: "cover" },
      { id: "standalone-light", type: "light" },
    ],
  };

  assert.equal(panel._logicalDeviceCount(), 3);

  // The overview type breakdown uses the same parent-level grouping.
  assert.equal(panel._logicalDeviceTypeCounts().get("switch").size, 1);
  assert.equal(panel._logicalDeviceTypeCounts().get("cover").size, 1);
  assert.equal(panel._logicalDeviceTypeCounts().get("light").size, 1);
});

test("source ignore and restore actions never collapse into vertical text", () => {
  const sourceRow = source.match(/\.src\s*\{([^}]+)\}/);
  const sourceButton = source.match(/\.src \.btn\s*\{([^}]+)\}/);

  assert.ok(sourceRow, "source rows must have a layout rule");
  assert.match(sourceRow[1], /flex-wrap:\s*wrap/);
  assert.ok(sourceButton, "source action buttons must have a dedicated layout rule");
  assert.match(sourceButton[1], /flex:\s*0 0 auto/);
  assert.match(sourceButton[1], /white-space:\s*nowrap/);

  // The ignored-source status chip is a separate flex item. It must keep its
  // intrinsic width instead of shrinking until the label breaks per letter.
  const ignoredChip = source.match(/\.src > \.chip\.warn\s*\{([^}]+)\}/);
  assert.ok(ignoredChip, "ignored-source status chip must have a dedicated layout rule");
  assert.match(ignoredChip[1], /flex:\s*0 0 auto/);
  assert.match(ignoredChip[1], /white-space:\s*nowrap/);
  assert.match(source, /zigbee_ignored/);
});

test("capability chips remain intact and wrap as flex items", () => {
  const row = source.match(/\.capability-row\s*\{([^}]+)\}/);
  const values = source.match(/\.capability-values\s*\{([^}]+)\}/);
  const chip = source.match(/\.capability-values \.chip\s*\{([^}]+)\}/);

  assert.ok(row, "capability row CSS must exist");
  assert.match(row[1], /display:\s*flex/);
  assert.match(row[1], /flex-wrap:\s*wrap/);
  assert.ok(values, "capability values CSS must exist");
  assert.match(values[1], /flex-wrap:\s*wrap/);
  assert.match(values[1], /min-width:\s*0/);
  assert.ok(chip, "capability chip CSS must exist");
  assert.match(chip[1], /white-space:\s*nowrap/);
  assert.match(chip[1], /flex:\s*0 0 auto/);
});

test("capability labels render separately from their wrapping chips", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel.t = (key) => ({
    capability_title: "Capabilities",
    capability_added: "Added",
    capability_removed: "Removed",
    capability_preserve: "Existing devices are preserved",
    capability_ack: "Acknowledge",
  }[key] || key);
  panel._capabilityLabel = (value) => value;

  const html = panel._capabilityReconciliationBlock({
    id: "logical-light",
    capability_reconciliation: {
      status: "changed",
      pending: true,
      added_capabilities: ["brightness", "color_temp"],
      removed_capabilities: ["effect"],
      suggested_entities: [],
    },
  });

  assert.match(
    html,
    /<div class="capability-row"><span class="muted small">Added:<\/span><div class="capability-values"><span class="chip neutral">brightness<\/span> <span class="chip neutral">color_temp<\/span><\/div><\/div>/,
  );
  assert.match(
    html,
    /<div class="capability-row" style="margin-top:5px"><span class="muted small">Removed:<\/span><div class="capability-values"><span class="chip neutral">effect<\/span><\/div><\/div>/,
  );
});

test("multi-select fields render independent checkboxes and submit every selection", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._dlg = { values: { energy_history_sources: ["sensor.import", "sensor.export"] } };
  panel.t = (key) => key;

  const html = panel._fieldHtml({
    name: "energy_history_sources",
    required: false,
    selector: {
      select: {
        multiple: true,
        options: [
          { value: "sensor.import", label: "Import" },
          { value: "sensor.export", label: "Export" },
          { value: "sensor.phase_1", label: "Phase 1" },
          { value: "sensor.phase_2", label: "Phase 2" },
        ],
      },
    },
  }, {});

  assert.match(html, /role="group" aria-label="f_energy_history_sources"/);
  assert.equal((html.match(/type="checkbox"/g) || []).length, 4);
  assert.match(html, /value="sensor\.import" checked/);
  assert.match(html, /value="sensor\.export" checked/);
  assert.doesNotMatch(html, /value="sensor\.phase_1" checked/);
  assert.doesNotMatch(html, /<select/);

  const checkboxes = [
    { dataset: { field: "energy_history_sources", multiValue: "true" }, value: "sensor.import", checked: true },
    { dataset: { field: "energy_history_sources", multiValue: "true" }, value: "sensor.export", checked: true },
    { dataset: { field: "energy_history_sources", multiValue: "true" }, value: "sensor.phase_1", checked: false },
    { dataset: { field: "energy_history_sources", multiValue: "true" }, value: "sensor.phase_2", checked: false },
  ];
  const root = { querySelectorAll: () => checkboxes };
  panel.shadowRoot = { getElementById: () => root };
  assert.equal(
    JSON.stringify(panel._collectValues()),
    JSON.stringify({ energy_history_sources: ["sensor.import", "sensor.export"] }),
  );
});

test("empty multi-select fields are omitted from submitted flow values", () => {
  const panel = Object.create(SdmPanel.prototype);
  const checkboxes = [
    { dataset: { field: "energy_history_sources", multiValue: "true" }, value: "sensor.import", checked: false },
    { dataset: { field: "energy_history_sources", multiValue: "true" }, value: "sensor.export", checked: false },
  ];
  panel.shadowRoot = { getElementById: () => ({ querySelectorAll: () => checkboxes }) };
  assert.equal(JSON.stringify(panel._collectValues()), "{}");
});

test("entity selectors render a touch-friendly searchable option list", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._dlg = { values: { source_primary: "light.kitchen" }, openSelector: null };
  panel._data = { logical_devices: [] };
  panel._hass = {
    states: {
      "light.kitchen": { attributes: { friendly_name: "Kitchen light" } },
      "light.hall": { attributes: { friendly_name: "Hall light" } },
      "switch.plug": { attributes: { friendly_name: "Plug" } },
    },
  };
  panel.t = (key) => key;

  const html = panel._fieldHtml({
    name: "source_primary",
    required: true,
    selector: { entity: { domain: ["light"] } },
  }, {});

  assert.match(html, /role="combobox"/);
  assert.match(html, /data-action="field-select-toggle" data-field="source_primary"/);
  assert.match(html, /type="hidden" data-field="source_primary" value="light\.kitchen"/);
  assert.doesNotMatch(html, /<select|<datalist|list="dl_source_primary"/);
  assert.doesNotMatch(html, /switch\.plug/);
  assert.match(source, /\.entity-select-trigger[^}]*min-height: 48px/);
  assert.match(source, /\.entity-select-menu[^}]*max-height: 38vh[^}]*overflow-y: auto/);
  assert.match(source, /\.entity-select-option[^}]*min-height: 44px/);
  assert.doesNotMatch(source, /first\.focus\(\)/, "dialog controls must not steal mobile touch focus");
  assert.match(source, /role="dialog" tabindex="-1"/);
  assert.match(source, /const dialog = host\.querySelector\("\.dialog"\);[\s\S]*?dialog\.focus\(\)/);
});

test("entity selector opens and selecting an option updates the flow values", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._dlg = { values: {}, openSelector: null };
  let renders = 0;
  panel._renderDialog = () => { renders += 1; };

  panel._onClick({ target: { closest: () => ({
    dataset: { action: "field-select-toggle", field: "source_primary" },
  }) } });
  assert.equal(panel._dlg.openSelector, "source_primary");

  panel._onClick({ target: { closest: () => ({
    dataset: { action: "field-select-option", field: "source_primary", value: "cover.living_room" },
  }) } });
  assert.equal(panel._dlg.values.source_primary, "cover.living_room");
  assert.equal(panel._dlg.openSelector, null);
  assert.equal(renders, 2);
});

test("entity selector search filters options without rebuilding the dialog", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._dlg = { values: {} };
  const options = [
    { textContent: "Kitchen light · light.kitchen", hidden: false },
    { textContent: "Hall light · light.hall", hidden: false },
  ];
  const menu = { querySelectorAll: () => options };
  panel._onInput({
    target: {
      value: "kitchen",
      dataset: { selectorSearch: "source_primary" },
      closest: (selector) => selector === ".entity-select-menu" ? menu : null,
    },
  });
  assert.equal(options[0].hidden, false);
  assert.equal(options[1].hidden, true);
  assert.match(source, /\.entity-select-option\[hidden\]\s*\{\s*display:\s*none\s*!important;/);
});
 
test("Escape closes the open entity picker before it can close the flow dialog", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._dlg = { openSelector: "source_primary" };
  let renders = 0;
  let closes = 0;
  panel._renderDialog = () => { renders += 1; };
  panel._closeDialog = () => { closes += 1; };
  let prevented = false;
  let stopped = false;

  panel._onKeyDown({
    key: "Escape",
    preventDefault: () => { prevented = true; },
    stopPropagation: () => { stopped = true; },
  });
  assert.equal(panel._dlg.openSelector, null);
  assert.equal(renders, 1);
  assert.equal(closes, 0);
  assert.equal(prevented, true);
  assert.equal(stopped, true);

  panel._onKeyDown({ key: "Escape" });
  assert.equal(closes, 1);
});

test("clicking outside an open entity picker closes only the picker", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._dlg = { openSelector: "source_primary" };
  let renders = 0;
  panel._renderDialog = () => { renders += 1; };
  panel._onClick({ target: { closest: () => null } });
  assert.equal(panel._dlg.openSelector, null);
  assert.equal(renders, 1);
});

test("clicking inside an open entity picker does not close it", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._dlg = { openSelector: "source_primary" };
  let renders = 0;
  panel._renderDialog = () => { renders += 1; };
  panel._onClick({ target: {
    closest: (selector) => selector === ".entity-select-menu, .entity-select-trigger" ? {} : null,
  } });
  assert.equal(panel._dlg.openSelector, "source_primary");
  assert.equal(renders, 0);
});

test("the overview tab does not request discovery or logbook data eagerly", () => {
  assert.match(source, /_overviewRequestOptions\(\)/);
  assert.match(source, /includeDiscovery = tab === "migration" \|\| tab === "groups"/);
  assert.doesNotMatch(source, /includeDiscovery = this\._data/);
  assert.match(source, /inventory_not_loaded/);
  assert.match(source, /migration: this\._migrationBadgeLoaded \? this\._migrationBadgeCount : "…"/);
});

test("manual attention references never enter the migration progress badge", () => {
  const method = source.match(/_migration\(\) \{([\s\S]*?)\n  \}/);
  assert.ok(method, "migration progress calculation must exist");
  assert.match(method[1], /const total = viaSource \+ viaSdm/);
  assert.doesNotMatch(method[1], /device_references|zigbee_entity_references|manual_reference_ignores/);
});

test("legacy references retain skip controls while unlinked Zigbee references stay out of migration UI", () => {
  assert.match(source, /smart_device_manager\/manual_reference_ignore/);
  assert.match(source, /data-kind="legacy_device"/);
  assert.doesNotMatch(source, /data-kind="unlinked_zigbee_entity"/);
  assert.match(source, /manual_reference_restore/);
});

test("legacy device_id references are contextualized to their matched SDM device", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._data = {
    configuration_discovery: {
      yaml_entity_references: {
        device_references: [
          { device_id: "physical-a", sdm_matches: [{ logical_device_id: "logical-a" }] },
          { device_id: "physical-a-sibling", sdm_matches: [{ logical_device_id: "logical-a-sibling" }] },
          { device_id: "physical-b", sdm_matches: [{ logical_device_id: "logical-b" }] },
          { device_id: "unlinked", sdm_matches: [] },
        ],
      },
    },
    logical_devices: [
      { id: "logical-a", parent_id: "parent-a" },
      { id: "logical-a-sibling", parent_id: "parent-a" },
      { id: "logical-b", parent_id: "parent-b" },
    ],
  };

  assert.deepEqual(
    panel._legacyDeviceReferences("logical-a").map((item) => item.device_id),
    ["physical-a", "physical-a-sibling"],
  );
  assert.deepEqual(panel._legacyDeviceReferences("logical-b").map((item) => item.device_id), ["physical-b"]);
  assert.deepEqual(panel._legacyDeviceReferences("unknown"), []);
});

test("opening a tab loads only its missing data section", async () => {
  const panel = Object.create(SdmPanel.prototype);
  const calls = [];
  panel._tab = "overview";
  panel._data = {
    discovery_loaded: false,
    logical_details_loaded: false,
    logbook_loaded: false,
  };
  panel._saveTab = () => {};
  panel._renderAll = () => {};
  panel._load = (silent) => { calls.push(silent); };

  await panel._onClick({
    target: { closest: () => ({ dataset: { action: "tab", value: "migration" } }) },
  });
  assert.deepEqual(calls, [true]);
  assert.equal(panel._tab, "migration");

  panel._data.discovery_loaded = true;
  await panel._onClick({
    target: { closest: () => ({ dataset: { action: "tab", value: "logbook" } }) },
  });
  assert.deepEqual(calls, [true, true]);
  assert.equal(panel._tab, "logbook");
});

test("loaded tab sections are retained when another section is requested", async () => {
  const requests = [];
  const panel = Object.create(SdmPanel.prototype);
  panel._hass = {
    async callWS(request) {
      requests.push(request);
      return {
        version: "test",
        discovery_loaded: request.include_discovery,
        logical_details_loaded: request.include_logical_details,
        logbook_loaded: request.include_logbook,
        logical_devices: [],
        zigbee_devices: [],
        sdm_log_events: [],
        migration_recovery: [],
      };
    },
  };
  panel._renderAll = () => {};
  panel._data = null;
  panel._error = false;
  panel._tab = "overview";
  panel._loading = false;
  panel._loadInFlight = false;
  panel._loadQueued = false;
  panel._loadQueuedForceRefresh = false;
  panel._migrationBadgeLoaded = false;
  panel._migrationBadgeCount = 0;
  panel._scheduleStartupRefresh = () => {};
  panel._migrationPhysicalGroups = () => ({ physical: [], logical: [] });
  panel.t = (key) => key;
  panel.shadowRoot = { getElementById: () => ({ textContent: "" }) };

  await panel._load();
  panel._tab = "migration";
  await panel._load(true);
  panel._tab = "logbook";
  await panel._load(true);

  assert.equal(requests.length, 3);
  assert.deepEqual(
    requests.map((request) => [
      request.include_discovery,
      request.include_logical_details,
      request.include_logbook,
    ]),
    [
      [false, false, false],
      [true, true, false],
      [false, false, true],
    ],
  );
  assert.equal(panel._data.logbook_loaded, true);
  assert.equal(panel._data.logical_details_loaded, true);
  assert.equal(panel._data.discovery_loaded, true);
  assert.equal(panel._migrationBadgeLoaded, true);
});

test("switching between tabs uses the already loaded snapshot", () => {
  const panel = Object.create(SdmPanel.prototype);
  let requests = 0;
  panel._tab = "overview";
  panel._data = {
    logical_details_loaded: true,
    discovery_loaded: true,
    logbook_loaded: true,
  };
  panel._saveTab = () => {};
  panel._renderAll = () => {};
  panel._load = () => { requests += 1; };

  for (const value of ["logical", "migration", "groups", "logbook", "overview"]) {
    panel._onClick({
      target: { closest: () => ({ dataset: { action: "tab", value } }) },
    });
  }

  assert.equal(requests, 0);
  assert.equal(panel._tab, "overview");
});

test("reconnecting an existing panel reloads its complete snapshot", () => {
  const panel = Object.create(SdmPanel.prototype);
  const calls = [];
  panel._hasConnectedOnce = true;
  panel._hass = {};
  panel._load = (silent) => calls.push(silent);
  const originalSetInterval = sandbox.setInterval;
  const originalClearInterval = sandbox.clearInterval;
  sandbox.setInterval = () => 123;
  sandbox.clearInterval = () => {};
  try {
    panel.connectedCallback();
    panel.disconnectedCallback();
  } finally {
    sandbox.setInterval = originalSetInterval;
    sandbox.clearInterval = originalClearInterval;
  }
  assert.deepEqual(calls, [true]);
});

test("returning to the visible browser tab refreshes the active SDM panel", () => {
  const panel = Object.create(SdmPanel.prototype);
  const calls = [];
  panel._hasConnectedOnce = false;
  panel._hass = {};
  panel._isPanelRouteActive = () => true;
  panel._load = (...args) => calls.push(args);

  const originalVisibility = sandbox.document.visibilityState;
  sandbox.document.visibilityState = "hidden";
  try {
    panel.connectedCallback();
    const handler = sandbox.document.listeners.get("visibilitychange");
    assert.equal(typeof handler, "function");

    // Moving to another browser tab must not issue a request.
    handler();
    assert.deepEqual(calls, []);

    // Returning to SDM forces a complete refresh, even if an earlier
    // background request failed and set the deferred-load error.
    sandbox.document.visibilityState = "visible";
    handler();
    assert.deepEqual(calls, [[true, true]]);

    panel.disconnectedCallback();
    assert.equal(sandbox.document.listeners.has("visibilitychange"), false);
  } finally {
    sandbox.document.visibilityState = originalVisibility;
  }
});

test("route changes are rechecked after Home Assistant commits the browser location", () => {
  const panel = Object.create(SdmPanel.prototype);
  const calls = [];
  const originalLocation = sandbox.window.location;
  const originalSetTimeout = sandbox.window.setTimeout;
  const originalClearTimeout = sandbox.window.clearTimeout;
  const timers = [];
  sandbox.window.location = { pathname: "/smart-device-manager" };
  sandbox.window.setTimeout = (callback) => {
    const timer = { callback, cleared: false };
    timers.push(timer);
    return timer;
  };
  sandbox.window.clearTimeout = (timer) => { if (timer) timer.cleared = true; };
  panel._hasConnectedOnce = false;
  panel._hass = {};
  panel._load = (...args) => calls.push(args);
  try {
    panel.connectedCallback();
    assert.deepEqual(calls, []);

    // The route-away event arrives before pathname changes.
    panel._onLocationChanged();
    sandbox.window.location.pathname = "/lovelace/home";
    timers.at(-1).callback();
    assert.deepEqual(calls, []);

    // The route-entry event also arrives before pathname changes. The
    // deferred check must detect entry and reload the complete snapshot.
    panel._onLocationChanged();
    sandbox.window.location.pathname = "/smart-device-manager";
    timers.at(-1).callback();
    assert.deepEqual(calls, [[true, true]]);
    panel.disconnectedCallback();
  } finally {
    sandbox.window.location = originalLocation;
    sandbox.window.setTimeout = originalSetTimeout;
    sandbox.window.clearTimeout = originalClearTimeout;
  }
});

test("panel route detection follows the configured Home Assistant url_path", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._panel = { config: { url_path: "sdm-control" } };
  const originalLocation = sandbox.window.location;
  sandbox.window.location = { pathname: "/sdm-control/logical" };
  try {
    assert.equal(panel._isPanelRouteActive(), true);
    sandbox.window.location.pathname = "/lovelace/home";
    assert.equal(panel._isPanelRouteActive(), false);
  } finally {
    sandbox.window.location = originalLocation;
  }
});

test("SDM route restoration delegates navigation to Home Assistant's global link handler", () => {
  const panel = Object.create(SdmPanel.prototype);
  const original = {
    createElement: sandbox.document.createElement,
    body: sandbox.document.body,
    MouseEvent: sandbox.MouseEvent,
  };
  let appended = null;
  let dispatched = null;
  let removed = false;
  sandbox.document.createElement = (tag) => {
    assert.equal(tag, "a");
    return {
      href: "",
      style: {},
      dispatchEvent(event) { dispatched = event; return true; },
      remove() { removed = true; },
    };
  };
  sandbox.document.body = { appendChild(anchor) { appended = anchor; } };
  sandbox.MouseEvent = class {
    constructor(type, options) { this.type = type; Object.assign(this, options); }
  };
  try {
    panel._navigate("/smart-device-manager?tab=logical");
    assert.equal(appended.href, "/smart-device-manager?tab=logical");
    assert.equal(dispatched.type, "click");
    assert.equal(dispatched.bubbles, true);
    assert.equal(dispatched.cancelable, true);
    assert.equal(dispatched.composed, true);
    assert.equal(dispatched.button, 0);
    assert.equal(removed, true);
  } finally {
    sandbox.document.createElement = original.createElement;
    sandbox.document.body = original.body;
    sandbox.MouseEvent = original.MouseEvent;
  }
});

test("panel re-entry through browser history reloads the complete snapshot", () => {
  const panel = Object.create(SdmPanel.prototype);
  const listeners = new Map();
  const timers = [];
  const calls = [];
  const original = {
    location: sandbox.window.location,
    addEventListener: sandbox.window.addEventListener,
    removeEventListener: sandbox.window.removeEventListener,
    setTimeout: sandbox.window.setTimeout,
    clearTimeout: sandbox.window.clearTimeout,
  };
  sandbox.window.location = { pathname: "/lovelace/home", search: "", hash: "" };
  sandbox.window.addEventListener = (name, callback) => listeners.set(name, callback);
  sandbox.window.removeEventListener = (name) => listeners.delete(name);
  sandbox.window.setTimeout = (callback) => {
    const timer = { callback };
    timers.push(timer);
    return timer;
  };
  sandbox.window.clearTimeout = (timer) => { if (timer) timer.cleared = true; };
  panel._hass = {};
  panel._load = (...args) => calls.push(args);
  try {
    panel.connectedCallback();
    assert.ok(listeners.has("popstate"));
    listeners.get("popstate")();
    sandbox.window.location.pathname = "/smart-device-manager";
    timers.at(-1).callback();

    assert.deepEqual(calls, [[true, true]]);
    panel.disconnectedCallback();
    assert.equal(listeners.has("popstate"), false);
  } finally {
    sandbox.window.location = original.location;
    sandbox.window.addEventListener = original.addEventListener;
    sandbox.window.removeEventListener = original.removeEventListener;
    sandbox.window.setTimeout = original.setTimeout;
    sandbox.window.clearTimeout = original.clearTimeout;
  }
});

test("post-change refresh performs one complete reload", async () => {
  const calls = [];
  const panel = Object.create(SdmPanel.prototype);
  panel._load = (...args) => calls.push(args);
  await panel._refreshSoon();
  assert.deepEqual(calls, [[true, true]]);
});

test("overview requests are serialized and queued post-change refreshes run afterward", async () => {
  const requests = [];
  const resolvers = [];
  const panel = Object.create(SdmPanel.prototype);
  panel._hass = {
    callWS(request) {
      requests.push(request);
      return new Promise((resolve) => resolvers.push(resolve));
    },
  };
  panel._renderAll = () => {};
  panel._data = null;
  panel._error = false;
  panel._tab = "overview";
  panel._loading = false;
  panel.t = (key) => key;
  panel.shadowRoot = { getElementById: () => ({ textContent: "" }) };

  const first = panel._load(true);
  // A deletion/configuration change can happen while the overview tab is
  // active and an older snapshot request is still running. This refresh must
  // be queued rather than discarded as a periodic background refresh.
  await panel._refreshSoon();

  assert.equal(requests.length, 1, "a second request must not overlap the first");
  assert.equal(panel._loadQueued, true);
  assert.equal(panel._loadQueuedForceRefresh, true);

  resolvers[0]({ version: "overview", discovery_loaded: false });
  await first;

  assert.equal(requests.length, 2, "the queued tab request must run after the first");
  assert.equal(requests[1].include_discovery, false);
  assert.equal(panel._loadInFlight, true);

  resolvers[1]({ version: "groups", discovery_loaded: true });
  await new Promise((resolve) => setImmediate(resolve));

  assert.equal(panel._loadInFlight, false);
  assert.equal(panel._loadQueued, false);
  assert.equal(panel._data.version, "groups");
});


test("initial overview keeps the loading view while an automatic retry is pending", async () => {
  const originalSetTimeout = sandbox.window.setTimeout;
  const originalClearTimeout = sandbox.window.clearTimeout;
  const originalConsole = sandbox.console;
  sandbox.window.setTimeout = () => 456;
  sandbox.window.clearTimeout = () => {};
  sandbox.console = { warn() {} };
  try {
    const panel = Object.create(SdmPanel.prototype);
    const content = { innerHTML: "", querySelector: () => null };
    panel._hass = { callWS: async () => { throw Object.assign(new Error("not ready"), { code: "not_ready" }); } };
    panel._data = null;
    panel._error = false;
    panel._deferredLoadError = false;
    panel._logbookError = false;
    panel._loadInFlight = false;
    panel._loadQueued = false;
    panel._loadQueuedForceRefresh = false;
    panel._loadRetryTimer = null;
    panel._loadRetryAttempt = 0;
    panel._tab = "overview";
    panel._built = true;
    panel._lastHtml = "";
    panel._flowErrorNotice = null;
    panel.isConnected = true;
    panel._scheduleStartupRefresh = () => {};
    panel._renderAll = () => panel._renderContent();
    panel.shadowRoot = { getElementById: () => content, activeElement: null };
    panel.t = (key) => ({ loading: "Gegevens laden…", load_error: "Fout", retry: "Opnieuw proberen" }[key] || key);

    await panel._load(true, true);

    assert.equal(panel._loadRetryAttempt, 1);
    assert.equal(panel._loadRetryTimer, 456);
    assert.equal(panel._error, false);
    assert.match(content.innerHTML, /Gegevens laden…/);
    assert.doesNotMatch(content.innerHTML, /role="alert"/);
  } finally {
    sandbox.window.setTimeout = originalSetTimeout;
    sandbox.window.clearTimeout = originalClearTimeout;
    sandbox.console = originalConsole;
  }
});

test("transient overview failure retries automatically and clears the error after success", async () => {
  const originalSetTimeout = sandbox.window.setTimeout;
  const originalClearTimeout = sandbox.window.clearTimeout;
  const originalConsole = sandbox.console;
  let retryCallback = null;
  let calls = 0;
  sandbox.window.setTimeout = (callback, delay) => {
    assert.equal(delay, 500);
    retryCallback = callback;
    return 123;
  };
  sandbox.window.clearTimeout = () => {};
  sandbox.console = { warn() {} };
  try {
    const panel = Object.create(SdmPanel.prototype);
    panel._hass = {
      async callWS() {
        calls += 1;
        if (calls === 1) throw Object.assign(new Error("temporary unavailable"), { code: "not_ready" });
        return { version: "recovered", discovery_loaded: false };
      },
    };
    panel._data = { version: "stale", api_contract_version: 1 };
    panel._error = false;
    panel._deferredLoadError = false;
    panel._logbookError = false;
    panel._migrationBadgeLoaded = true;
    panel._loadInFlight = false;
    panel._loadQueued = false;
    panel._loadQueuedForceRefresh = false;
    panel._loadRetryTimer = null;
    panel._loadRetryAttempt = 0;
    panel._tab = "overview";
    panel.isConnected = true;
    const content = { innerHTML: "", querySelector: () => null };
    panel._built = true;
    panel._lastHtml = "";
    panel._viewOverview = () => '<div>STALE SNAPSHOT</div>';
    panel._renderAll = () => panel._renderContent();
    panel._scheduleStartupRefresh = () => {};
    panel.t = (key) => key;
    panel.shadowRoot = { getElementById: () => content, activeElement: null };

    await panel._load(true, true);
    assert.equal(panel._deferredLoadError, false,
      "a transient failure must not become a visible error while retry is pending");
    assert.equal(panel._loadRetryAttempt, 1);
    assert.match(content.innerHTML, /STALE SNAPSHOT/,
      "the last known overview remains visible during the retry");
    assert.doesNotMatch(content.innerHTML, /role="alert"/,
      "the error banner is withheld until automatic retries are exhausted");
    assert.equal(typeof retryCallback, "function");

    retryCallback();
    await new Promise((resolve) => setImmediate(resolve));
    assert.equal(calls, 2);
    assert.equal(panel._deferredLoadError, false);
    assert.equal(panel._data.version, "recovered");
    assert.equal(panel._loadRetryAttempt, 0);
  } finally {
    sandbox.window.setTimeout = originalSetTimeout;
    sandbox.window.clearTimeout = originalClearTimeout;
    sandbox.console = originalConsole;
  }
});

test("parent replacement failures explain missing or ambiguous sibling capabilities", async () => {
  const panel = Object.create(SdmPanel.prototype);
  const messages = [];
  panel._hass = {
    async callWS() {
      throw new Error("parent_capability_replacement_ambiguous_or_missing");
    },
  };
  panel.t = (key) => ({
    err_replacement_ambiguous: "De vervangende hardware heeft voor minstens één functie geen unieke passende entiteit. Er is niets gewijzigd.",
  }[key] || key);
  panel._showToast = (message) => messages.push(message);
  panel._load = async () => {};

  await panel._applyReplacement(
    "logical-roller", "primary", "cover.old", "cover.new"
  );

  assert.equal(messages.length, 1);
  assert.match(messages[0], /geen unieke passende entiteit/);
  assert.match(messages[0], /Er is niets gewijzigd/);
});


test("recovery history disables retry while rollback is still running", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._data = {
    migration_recovery: [{
      id: "rollback-1",
      status: "rollback_pending",
      rollback_in_progress: true,
      rollback_blocked_by_later: false,
      scope: ["automations.yaml"],
      backup_count: 1,
      created_at: "2026-11-21T10:00:00Z",
      rollback_verification: {
        file_results: [{
          path: "automations.yaml",
          status: "failed",
          reason: "rollback_automation_reference_scope_unavailable",
        }],
      },
    }],
  };
  panel._lang = "nl";
  panel.t = (key) => key;
  panel.icon = () => "";

  const html = panel._migrationRecoveryBlock();

  assert.match(html, /mig_status_rollback_running/);
  assert.match(html, /mig_rollback_running/);
  assert.match(html, /<button class="btn small danger" disabled>/);
  assert.match(html, /SDM kon de automatisatie niet veilig aan dit apparaat koppelen/);
  assert.doesNotMatch(html, /data-action="yaml-migration-rollback"/);
});


test("opening a logical-device flow persists the originating route and tab", async () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._data = { entry_id: "entry-1" };
  panel._tab = "logical";
  panel._hass = {
    async callApi(method, endpoint, body) {
      assert.equal(method, "POST");
      assert.equal(endpoint, "config/config_entries/subentries/flow");
      assert.equal(body.handler[0], "entry-1");
      assert.equal(body.handler[1], "logical_device");
      return { type: "form", flow_id: "flow-1" };
    },
  };
  panel._renderDialog = () => {};
  panel._flowResult = () => {};
  panel._saveTab = SdmPanel.prototype._saveTab;
  const originalLocation = sandbox.window.location;
  sandbox.window.location = { pathname: "/smart-device-manager", search: "?config=1", hash: "#logical" };
  try {
    await panel._openFlow();
  } finally {
    sandbox.window.location = originalLocation;
  }

  assert.equal(sandbox.window.sessionStorage.getItem("sdm-panel-tab"), "logical");
  assert.equal(
    sandbox.window.sessionStorage.getItem("sdm-panel-return-path"),
    "/smart-device-manager?config=1#logical",
  );
  assert.equal(sandbox.window.sessionStorage.getItem("sdm-panel-return-tab"), "logical");
});

test("creating a logical device restores the originating panel route and tab", () => {
  const panel = Object.create(SdmPanel.prototype);
  const calls = [];
  panel._flowReturnPath = "/smart-device-manager";
  panel._flowReturnTab = "logical";
  panel._tab = "overview";
  panel._dlg = { kind: "flow", busy: true };
  panel._saveTab = () => calls.push(["save", panel._tab]);
  panel._navigate = (path) => calls.push(["navigate", path]);
  panel._closeDialog = (finished) => calls.push(["close", finished]);
  panel._showToast = (message) => calls.push(["toast", message]);
  panel._refreshSoon = () => calls.push(["refresh"]);
  panel.t = (key) => key;

  // Simulate HA having moved to the configured start dashboard during the
  // successful subentry flow.
  const originalLocation = sandbox.window.location;
  const originalSetTimeout = sandbox.window.setTimeout;
  const scheduledTimers = [];
  sandbox.window.location = { pathname: "/lovelace/home", search: "", hash: "" };
  // This test verifies the immediate route restoration. The separate delayed
  // route-change test below exercises the timer callback with a controlled
  // location; do not leave a real timer running after this test restores the
  // VM's window.location.
  sandbox.window.setTimeout = (callback, delay) => {
    scheduledTimers.push({ callback, delay });
    return scheduledTimers.length;
  };
  try {
    panel._flowResult({ type: "create_entry" });
  } finally {
    sandbox.window.location = originalLocation;
    sandbox.window.setTimeout = originalSetTimeout;
  }

  assert.equal(scheduledTimers.length, 1);
  assert.equal(scheduledTimers[0].delay, 8000);
  assert.equal(panel._tab, "logical");
  assert.deepEqual(calls.slice(0, 2), [["save", "logical"], ["navigate", "/smart-device-manager"]]);
  assert.ok(calls.some(([action, value]) => action === "close" && value === true));
  assert.ok(calls.some(([action]) => action === "refresh"));
});


test("flow completion resynchronizes HA when the SDM URL is already correct", () => {
  const panel = Object.create(SdmPanel.prototype);
  const listeners = new Map();
  const timers = [];
  const original = {
    location: sandbox.window.location,
    addEventListener: sandbox.window.addEventListener,
    removeEventListener: sandbox.window.removeEventListener,
    dispatchEvent: sandbox.window.dispatchEvent,
    setTimeout: sandbox.window.setTimeout,
    clearTimeout: sandbox.window.clearTimeout,
  };
  sandbox.window.location = {
    pathname: "/smart-device-manager",
    search: "",
    hash: "",
  };
  sandbox.window.addEventListener = (name, callback) => {
    const callbacks = listeners.get(name) || [];
    callbacks.push(callback);
    listeners.set(name, callbacks);
  };
  sandbox.window.removeEventListener = (name, callback) => {
    const callbacks = (listeners.get(name) || []).filter((item) => item !== callback);
    if (callbacks.length) listeners.set(name, callbacks);
    else listeners.delete(name);
  };
  sandbox.window.dispatchEvent = (event) => {
    for (const callback of [...(listeners.get(event.type) || [])]) callback(event);
    return true;
  };
  sandbox.window.setTimeout = (callback, delay) => {
    const timer = { callback, delay };
    timers.push(timer);
    return timer;
  };
  sandbox.window.clearTimeout = () => {};
  let haRoute = "/lovelace/home";
  let navigations = 0;
  // Model Home Assistant's location-changed route listener: the URL is already
  // correct, but its internal route still points at the default dashboard.
  sandbox.window.addEventListener("location-changed", () => {
    haRoute = sandbox.window.location.pathname;
  });
  panel._flowReturnPath = "/smart-device-manager";
  panel._navigate = () => { navigations += 1; };
  try {
    panel._restoreFlowLocation();
    assert.equal(haRoute, "/smart-device-manager",
      "HA must reconcile its internal route with the already-correct URL");
    assert.equal(navigations, 0,
      "same-path recovery must not add a duplicate browser-history entry");
    assert.ok(timers.some((timer) => timer.delay === 8000));
  } finally {
    sandbox.window.location = original.location;
    sandbox.window.addEventListener = original.addEventListener;
    sandbox.window.removeEventListener = original.removeEventListener;
    sandbox.window.dispatchEvent = original.dispatchEvent;
    sandbox.window.setTimeout = original.setTimeout;
    sandbox.window.clearTimeout = original.clearTimeout;
  }
});

test("a delayed Home Assistant route change is corrected back to SDM", () => {
  const panel = Object.create(SdmPanel.prototype);
  const calls = [];
  const listeners = new Map();
  const timers = [];
  const original = {
    location: sandbox.window.location,
    addEventListener: sandbox.window.addEventListener,
    removeEventListener: sandbox.window.removeEventListener,
    setTimeout: sandbox.window.setTimeout,
  };
  sandbox.window.addEventListener = (name, callback) => listeners.set(name, callback);
  sandbox.window.removeEventListener = (name) => listeners.delete(name);
  sandbox.window.setTimeout = (callback, delay) => { timers.push({ callback, delay }); };
  sandbox.window.location = { pathname: "/lovelace/home", search: "", hash: "" };
  panel._flowReturnPath = "/smart-device-manager";
  panel._navigate = (path) => {
    calls.push(path);
    sandbox.window.location = { pathname: path, search: "", hash: "" };
  };
  try {
    panel._restoreFlowLocation();
    assert.deepEqual(calls, ["/smart-device-manager"]);

    // HA may emit the event before the router commits window.location.
    listeners.get("popstate")();
    assert.deepEqual(calls, ["/smart-device-manager"]);
    assert.equal(timers.length, 2);
    assert.equal(timers[0].delay, 8000);
    assert.equal(timers[1].delay, 0);
    sandbox.window.location = { pathname: "/lovelace/home", search: "", hash: "" };
    timers[1].callback();
    assert.deepEqual(calls, ["/smart-device-manager", "/smart-device-manager"]);
  } finally {
    sandbox.window.location = original.location;
    sandbox.window.addEventListener = original.addEventListener;
    sandbox.window.removeEventListener = original.removeEventListener;
    sandbox.window.setTimeout = original.setTimeout;
  }
});



test("a deliberate navigation outside SDM cancels the delayed flow route guard", () => {
  const panel = Object.create(SdmPanel.prototype);
  const calls = [];
  const listeners = new Map();
  const timers = [];
  const original = {
    location: sandbox.window.location,
    addEventListener: sandbox.window.addEventListener,
    removeEventListener: sandbox.window.removeEventListener,
    setTimeout: sandbox.window.setTimeout,
    clearTimeout: sandbox.window.clearTimeout,
  };
  sandbox.window.location = { pathname: "/lovelace/home", search: "", hash: "" };
  sandbox.window.addEventListener = (name, callback) => listeners.set(name, callback);
  sandbox.window.removeEventListener = (name) => listeners.delete(name);
  sandbox.window.setTimeout = (callback, delay) => {
    const timer = { callback, delay, cleared: false };
    timers.push(timer);
    return timer;
  };
  sandbox.window.clearTimeout = (timer) => { if (timer) timer.cleared = true; };
  panel._flowReturnPath = "/smart-device-manager";
  panel._navigate = (path) => {
    calls.push(path);
    sandbox.window.location = { pathname: path, search: "", hash: "" };
  };
  try {
    panel._restoreFlowLocation();
    assert.deepEqual(calls, ["/smart-device-manager"]);
    assert.ok(listeners.has("pointerdown"));

    listeners.get("pointerdown")({ composedPath: () => [{ tagName: "A", getAttribute: (name) => name === "href" ? "/lovelace/other" : null }] });
    assert.equal(listeners.has("location-changed"), false);
    assert.equal(listeners.has("popstate"), false);
    assert.equal(listeners.has("pointerdown"), false);
    assert.equal(timers[0].cleared, true);

    sandbox.window.location = { pathname: "/lovelace/other", search: "", hash: "" };
    timers[0].callback();
    assert.deepEqual(calls, ["/smart-device-manager"], "stale restoration must not override newer navigation");
  } finally {
    sandbox.window.location = original.location;
    sandbox.window.addEventListener = original.addEventListener;
    sandbox.window.removeEventListener = original.removeEventListener;
    sandbox.window.setTimeout = original.setTimeout;
    sandbox.window.clearTimeout = original.clearTimeout;
  }
});

test("group exclusion refresh keeps the user on the groups tab", async () => {
  const panel = Object.create(SdmPanel.prototype);
  const calls = [];
  panel._tab = "groups";
  panel._hass = {
    async callWS(request) {
      assert.equal(request.type, "smart_device_manager/group_exclusion");
      assert.equal(request.group_entry_id, "group-1");
      assert.equal(request.excluded, true);
      return { success: true };
    },
  };
  panel._showToast = (message) => calls.push(["toast", message]);
  panel._load = async (...args) => calls.push(["load", ...args]);
  panel.t = (key) => key;

  await panel._setGroupExcluded("group-1", true);

  assert.equal(panel._tab, "groups");
  assert.deepEqual(calls, [["toast", "group_saved"], ["load", true, true]]);
});

test("source-flow API errors remain readable after the panel route is restored", async () => {
  const panel = Object.create(SdmPanel.prototype);
  const storage = new MapStorage();
  const originalStorage = sandbox.window.sessionStorage;
  sandbox.window.sessionStorage = storage;
  panel._dlg = { kind: "flow", flowId: "flow-source-1", values: {} };
  panel._collectValues = () => ({ source_primary: "light.new" });
  panel._renderDialog = () => {};
  panel._hass = {
    async callApi() {
      const error = new Error("source update rejected");
      error.status_code = 500;
      throw error;
    },
  };

  try {
    await panel._flowSubmit();
    assert.equal(panel._dlg.busy, false);
    assert.equal(panel._dlg.submitError, "HTTP 500: source update rejected");
    assert.equal(storage.getItem("sdm-panel-flow-error"), "HTTP 500: source update rejected");

    const restoredPanel = Object.create(SdmPanel.prototype);
    restoredPanel._built = false;
    restoredPanel._consumeFlowErrorNotice();
    assert.equal(restoredPanel._flowErrorNotice, "HTTP 500: source update rejected");
    assert.equal(
      storage.getItem("sdm-panel-flow-error"),
      "HTTP 500: source update rejected",
      "the notice must survive panel recreation until explicit dismissal",
    );

    restoredPanel._built = false;
    restoredPanel._renderContent = () => {};
    restoredPanel._onClick({
      target: { closest: () => ({ dataset: { action: "flow-error-dismiss" } }) },
    });
    assert.equal(storage.getItem("sdm-panel-flow-error"), null);
  } finally {
    sandbox.window.sessionStorage = originalStorage;
  }
});

test("non-success config-flow abort reasons are persisted for diagnosis", () => {
  const panel = Object.create(SdmPanel.prototype);
  const storage = new MapStorage();
  const originalStorage = sandbox.window.sessionStorage;
  sandbox.window.sessionStorage = storage;
  panel._dlg = { kind: "flow", busy: true, values: {} };
  panel._flowReturnTab = "logical";
  panel._renderDialog = () => {};
  panel.t = (key, values) => key === "abort_other" ? `Actie afgebroken: ${values.reason}` : key;
  panel._flowErrorNotice = null;

  try {
    panel._flowResult({ type: "abort", reason: "source_update_conflict" });
    assert.equal(panel._flowErrorNotice, "source_update_conflict");
    assert.equal(storage.getItem("sdm-panel-flow-error"), "source_update_conflict");

    const restoredPanel = Object.create(SdmPanel.prototype);
    restoredPanel._built = false;
    restoredPanel._consumeFlowErrorNotice();
    assert.equal(restoredPanel._flowErrorNotice, "source_update_conflict");
    assert.equal(storage.getItem("sdm-panel-flow-error"), "source_update_conflict");
  } finally {
    sandbox.window.sessionStorage = originalStorage;
  }
});

test("flow dialog renders captured API errors inline", () => {
  assert.match(source, /dlg\.submitError[\s\S]*Configuratiestap mislukt/);
  assert.match(source, /data-action="flow-error-dismiss"/);
});

test("automatic physical-device creation is treated as a successful flow result", () => {
  const panel = Object.create(SdmPanel.prototype);
  const calls = [];
  panel._flowReturnPath = "/smart-device-manager";
  panel._flowReturnTab = "logical";
  panel._tab = "overview";
  panel._dlg = { kind: "flow", busy: true };
  panel._saveTab = () => calls.push(["save", panel._tab]);
  panel._restoreFlowLocation = () => calls.push(["restore-route"]);
  panel._closeDialog = (finished) => calls.push(["close", finished]);
  panel._showToast = (message) => calls.push(["toast", message]);
  panel._refreshSoon = (forceDiscovery) => calls.push(["refresh", forceDiscovery]);
  panel.t = (key) => key;

  panel._flowResult({ type: "abort", reason: "device_created" });

  assert.equal(panel._tab, "logical");
  assert.deepEqual(calls.slice(0, 3), [
    ["save", "logical"],
    ["restore-route"],
    ["close", true],
  ]);
  assert.ok(calls.some(([action, value]) => action === "toast" && value === "created"));
  assert.ok(calls.some(([action, value]) => action === "refresh" && value === true));
});

test("successful source reconfiguration restores the originating SDM route and tab", () => {
  const panel = Object.create(SdmPanel.prototype);
  const calls = [];
  panel._flowReturnPath = "/smart-device-manager";
  panel._flowReturnTab = "groups";
  panel._tab = "overview";
  panel._dlg = { kind: "flow", busy: true };
  panel._saveTab = () => calls.push(["save", panel._tab]);
  panel._restoreFlowLocation = () => calls.push(["restore-route"]);
  panel._closeDialog = (finished) => calls.push(["close", finished]);
  panel._showToast = (message) => calls.push(["toast", message]);
  panel._refreshSoon = (forceDiscovery) => calls.push(["refresh", forceDiscovery]);
  panel.t = (key) => key;

  panel._flowResult({ type: "abort", reason: "reconfigure_successful" });

  assert.equal(panel._tab, "groups");
  assert.deepEqual(calls.slice(0, 3), [
    ["save", "groups"],
    ["restore-route"],
    ["close", true],
  ]);
  assert.ok(calls.some(([action, value]) => action === "refresh" && value === true));
});

test("logbook renders the first 100 events and offers incremental loading", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._data = {
    sdm_log_events: Array.from({ length: 105 }, (_, index) => ({
      id: `event-${index}`,
      created_at: "2026-11-24T10:00:00Z",
      event_type: "system",
      severity: "info",
      title: `Event ${index}`,
      message: "Test event",
    })),
  };
  panel._logFilters = { type: "all", severity: "all", device: "", from: "", to: "" };
  panel._logbookLimit = 100;
  panel._expanded = new Set();
  panel._lang = "nl";
  panel.t = (key) => key;
  panel.icon = () => "";
  panel._yamlMigrationBlock = () => "";
  panel._migrationRecoveryBlock = () => "";

  const html = panel._viewLogbook();

  assert.equal((html.match(/data-action="toggle"/g) || []).length, 100);
  assert.match(html, /105 \/ 105/);
  assert.match(html, /Meer gebeurtenissen laden · 105 \/ 105/);
  assert.match(html, /data-action="logbook-more"/);
});

test("logbook more action increases the visible event limit without another request", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._logbookLimit = 100;
  let renders = 0;
  panel._renderContent = () => { renders += 1; };

  panel._onClick({
    target: {
      closest: () => ({ dataset: { action: "logbook-more" } }),
    },
  });

  assert.equal(panel._logbookLimit, 200);
  assert.equal(renders, 1);
});

test("successful migration closes the busy dialog before refreshing discovery", async () => {
  const panel = Object.create(SdmPanel.prototype);
  const calls = [];
  const dlg = {
    kind: "migration",
    logicalId: "logical-1",
    busy: false,
    skipDynamicIds: new Set(),
    plan: {
      status: "ready_for_review",
      blocked: 0,
      legacy_device_references: [],
      legacy_device_references_pending: 0,
      scan_complete: true,
      group_scan_complete: true,
      dashboard_scan_status: "complete",
      scan_errors: 0,
      ready: 1,
    },
  };
  panel._dlg = dlg;
  panel._hass = {
    async callWS() {
      return { success: true, status: "verified" };
    },
  };
  panel._renderDialog = () => calls.push("render-dialog");
  panel._showToast = () => calls.push("toast");
  panel._load = async (...args) => calls.push(["load", ...args]);
  panel.t = (key) => key;

  const originalConfirm = sandbox.window.confirm;
  sandbox.window.confirm = () => true;
  try {
    await panel._applyDeviceMigration();
  } finally {
    sandbox.window.confirm = originalConfirm;
  }

  assert.equal(panel._dlg, null);
  assert.equal(dlg.busy, true);
  assert.ok(calls.includes("render-dialog"));
  assert.ok(calls.lastIndexOf("render-dialog") < calls.indexOf("toast"));
  assert.deepEqual(calls[calls.length - 1], ["load", true, true]);
});


test("failed migration closes the busy dialog before refreshing recovery and discovery", async () => {
  const panel = Object.create(SdmPanel.prototype);
  const calls = [];
  const dlg = {
    kind: "migration",
    logicalId: "logical-1",
    busy: false,
    skipDynamicIds: new Set(),
    plan: {
      status: "ready_for_review",
      blocked: 0,
      legacy_device_references: [],
      legacy_device_references_pending: 0,
      scan_complete: true,
      group_scan_complete: true,
      dashboard_scan_status: "complete",
      scan_errors: 0,
      ready: 1,
    },
  };
  panel._dlg = dlg;
  panel._hass = {
    async callWS() {
      throw new Error("controlled migration failure");
    },
  };
  panel._renderDialog = () => calls.push("render-dialog");
  panel._showToast = () => calls.push("toast");
  panel._refreshRecoveryHistory = async () => { calls.push("refresh-recovery"); return []; };
  panel._load = async (...args) => calls.push(["load", ...args]);
  panel._renderAll = () => calls.push("render-all");
  panel._saveTab = () => calls.push("save-tab");
  panel.t = (key) => key;

  const originalConfirm = sandbox.window.confirm;
  sandbox.window.confirm = () => true;
  try {
    await panel._applyDeviceMigration();
  } finally {
    sandbox.window.confirm = originalConfirm;
  }

  assert.equal(panel._dlg, null);
  assert.ok(calls.indexOf("render-dialog") < calls.indexOf("refresh-recovery"));
  assert.ok(calls.includes("refresh-recovery"));
  assert.equal(panel._tab, "recovery");
  assert.ok(panel._migrationRecoveryNotice);
  assert.ok(calls.includes("render-all"));
  assert.deepEqual(calls[calls.length - 1], ["load", true, true]);
});


test("startup initialization schedules one complete refresh when the grace period expires", () => {
  const panel = Object.create(SdmPanel.prototype);
  const timers = [];
  const originalSetTimeout = sandbox.window.setTimeout;
  const originalClearTimeout = sandbox.window.clearTimeout;
  sandbox.window.setTimeout = (callback, delay) => {
    const timer = { callback, delay, cleared: false };
    timers.push(timer);
    return timer;
  };
  sandbox.window.clearTimeout = (timer) => { if (timer) timer.cleared = true; };
  panel._startupRefreshTimer = null;
  panel.isConnected = true;
  panel._isPanelRouteActive = () => true;
  const calls = [];
  panel._load = (...args) => calls.push(args);
  try {
    panel._scheduleStartupRefresh({
      issues: [{ code: "sources_initializing" }],
      startup_grace_remaining: 12,
    });
    assert.equal(timers.length, 1);
    assert.equal(timers[0].delay, 12150);
    timers[0].callback();
    assert.deepEqual(calls, [[true, true]]);
    assert.equal(panel._startupRefreshTimer, null);
  } finally {
    sandbox.window.setTimeout = originalSetTimeout;
    sandbox.window.clearTimeout = originalClearTimeout;
  }
});

test("startup refresh timer is cleared when the overview is no longer initializing", () => {
  const panel = Object.create(SdmPanel.prototype);
  const timers = [];
  const originalSetTimeout = sandbox.window.setTimeout;
  const originalClearTimeout = sandbox.window.clearTimeout;
  sandbox.window.setTimeout = (callback, delay) => {
    const timer = { callback, delay, cleared: false };
    timers.push(timer);
    return timer;
  };
  sandbox.window.clearTimeout = (timer) => { if (timer) timer.cleared = true; };
  panel._startupRefreshTimer = null;
  try {
    panel._scheduleStartupRefresh({ issues: [{ code: "sources_initializing" }], startup_grace_remaining: 30 });
    const pending = panel._startupRefreshTimer;
    panel._scheduleStartupRefresh({ issues: [] });
    assert.equal(pending.cleared, true);
    assert.equal(panel._startupRefreshTimer, null);
  } finally {
    sandbox.window.setTimeout = originalSetTimeout;
    sandbox.window.clearTimeout = originalClearTimeout;
  }
});

test("source-change events are subscribed once and coalesced into one full refresh", async () => {
  const panel = Object.create(SdmPanel.prototype);
  const timers = [];
  const calls = [];
  const originalSetTimeout = sandbox.window.setTimeout;
  const originalClearTimeout = sandbox.window.clearTimeout;
  sandbox.window.setTimeout = (callback, delay) => {
    const timer = { callback, delay, cleared: false };
    timers.push(timer);
    return timer;
  };
  sandbox.window.clearTimeout = (timer) => { if (timer) timer.cleared = true; };
  let handler;
  let subscriptions = 0;
  const connection = {
    subscribeEvents(callback, eventType) {
      subscriptions += 1;
      assert.equal(eventType, "sdm_config_updated");
      handler = callback;
      return Promise.resolve(() => {});
    },
  };
  panel._hass = { connection };
  panel.isConnected = true;
  panel._isPanelRouteActive = () => true;
  panel._load = (...args) => calls.push(args);
  try {
    panel._ensureConfigUpdateSubscription();
    await Promise.resolve();
    await Promise.resolve();
    panel._ensureConfigUpdateSubscription();
    assert.equal(subscriptions, 1);
    handler();
    handler();
    assert.equal(timers.length, 2);
    assert.equal(timers[0].cleared, true);
    assert.equal(timers[1].delay, 350);
    timers[1].callback();
    assert.deepEqual(calls, [[true, true]]);
  } finally {
    sandbox.window.setTimeout = originalSetTimeout;
    sandbox.window.clearTimeout = originalClearTimeout;
  }
});

test("flow restoration guard ignores selector popovers but yields to actual sidebar navigation", () => {
  const panel = Object.create(SdmPanel.prototype);
  const storage = new MapStorage();
  storage.setItem("sdm-panel-return-path", "/smart-device-manager");
  const originalStorage = sandbox.window.sessionStorage;
  const originalLocation = sandbox.window.location;
  const originalSetTimeout = sandbox.window.setTimeout;
  const originalClearTimeout = sandbox.window.clearTimeout;
  const listeners = {};
  sandbox.window.sessionStorage = storage;
  sandbox.window.location = { pathname: "/smart-device-manager", search: "", hash: "" };
  sandbox.window.setTimeout = () => 1;
  sandbox.window.clearTimeout = () => {};
  sandbox.window.addEventListener = (name, callback) => { listeners[name] = callback; };
  sandbox.window.removeEventListener = (name) => { delete listeners[name]; };
  panel._flowReturnPath = null;
  panel._navigate = () => { throw new Error("route should already match"); };
  try {
    panel._restoreFlowLocation();
    listeners.pointerdown({ composedPath: () => [{ localName: "ha-selector-menu" }] });
    assert.equal(storage.getItem("sdm-panel-return-path"), "/smart-device-manager");
    listeners.pointerdown({ composedPath: () => [
      { tagName: "A", getAttribute: () => "/lovelace/home" },
      { localName: "ha-sidebar" },
    ] });
    assert.equal(storage.getItem("sdm-panel-return-path"), null);
  } finally {
    sandbox.window.sessionStorage = originalStorage;
    sandbox.window.location = originalLocation;
    sandbox.window.setTimeout = originalSetTimeout;
    sandbox.window.clearTimeout = originalClearTimeout;
  }
});

test("rollback_pending is logged as information while failed remains an error", () => {
  const storagePath = path.join(__dirname, "../custom_components/smart_device_manager/core/storage_recovery.py");
  const storageSource = fs.readFileSync(storagePath, "utf8");
  assert.match(storageSource, /severity = "error" if requested_status == "failed" else "info"/);
  assert.doesNotMatch(storageSource, /"failed", "rollback_pending"/);
  assert.match(source, /mig_status_rollback_pending: "Herstel in afwachting"/);
  assert.match(source, /mig_rollback_pending_info/);
});

test("backend source changes broadcast a content-free refresh signal", () => {
  const configFlowPath = path.join(__dirname, "../custom_components/smart_device_manager/config_flow.py");
  const replacementApiPath = path.join(__dirname, "../custom_components/smart_device_manager/api_replacement.py");
  const configFlow = fs.readFileSync(configFlowPath, "utf8");
  const replacementApi = fs.readFileSync(replacementApiPath, "utf8");
  assert.match(configFlow, /async_fire\("sdm_config_updated"\)/);
  assert.match(replacementApi, /async_fire\("sdm_config_updated"\)/);
  assert.match(source, /subscribeEvents\([\s\S]*?"sdm_config_updated"/);
  assert.match(source, /this\._load\(true, true\)/);
});

test("ignored sources are excluded from migration totals and restored sources count again", () => {
  const panel = Object.create(SdmPanel.prototype);
  const sourceUsage = {
    total: 1,
    items: {
      automations: [{ entity_id: "cover.physical_blind", name: "Open blind" }],
    },
  };
  const logicalUsage = {
    total: 1,
    items: {
      automations: [{ entity_id: "cover.sdm_blind", name: "Open blind via SDM" }],
    },
  };
  const device = {
    id: "logical-blind",
    sources: [{ entity_id: "cover.physical_blind", ignored: true, usage: sourceUsage }],
    usage: logicalUsage,
  };
  panel._data = { logical_devices: [device] };

  const ignored = panel._migration();
  assert.equal(ignored.viaSource, 0);
  assert.equal(ignored.viaSdm, 0);
  assert.equal(ignored.total, 0);
  assert.equal(ignored.pct, null);
  assert.equal(ignored.todo.length, 0);
  assert.deepEqual(
    { source: ignored.perDevice[0].source, sdm: ignored.perDevice[0].sdm },
    { source: 0, sdm: 0 },
  );

  // Restoring the source must put its physical references and the device's
  // existing SDM usage back into the progress calculation.
  device.sources[0].ignored = false;
  const restored = panel._migration();
  assert.equal(restored.viaSource, 1);
  assert.equal(restored.viaSdm, 1);
  assert.equal(restored.total, 2);
  assert.equal(restored.pct, 50);
  assert.equal(restored.todo.length, 1);
  assert.equal(restored.todo[0].item.entity_id, "cover.physical_blind");
  assert.equal(restored.todo[0].devices.get("logical-blind"), device);
  assert.deepEqual(
    { source: restored.perDevice[0].source, sdm: restored.perDevice[0].sdm },
    { source: 1, sdm: 1 },
  );
});

test("failed refreshes always expose an accessible retry action", () => {
  const tabs = ["overview", "zigbee", "logical", "migration", "groups", "logbook"];
  for (const tab of tabs) {
    const panel = Object.create(SdmPanel.prototype);
    const content = { innerHTML: "", querySelector: () => null };
    panel._built = true;
    panel._tab = tab;
    panel._data = { api_contract_version: 1, logical_details_loaded: true, discovery_loaded: true, logbook_loaded: true };
    panel._error = false;
    panel._deferredLoadError = true;
    panel._lastHtml = "";
    panel._flowErrorNotice = null;
    panel._viewOverview = () => '<div data-view="overview">Last known overview</div>';
    panel._viewZigbee = () => '<div data-view="zigbee">Last known Zigbee inventory</div>';
    panel.t = (key) => ({ load_error: "Load failed", retry: "Try again", loading: "Loading" }[key] || key);
    panel.shadowRoot = { getElementById: () => content, activeElement: null };
    panel.scrollTop = 0;

    panel._renderContent();

    assert.match(content.innerHTML, /role="alert"/, `${tab} must expose the failed refresh`);
    assert.match(content.innerHTML, /data-action="refresh"/, `${tab} must offer an explicit retry`);
    if (tab === "overview" || tab === "zigbee") {
      assert.match(content.innerHTML, /data-view=/, `${tab} may retain its last snapshot alongside the warning`);
    } else {
      assert.doesNotMatch(content.innerHTML, /data-view=/, `${tab} must fail closed instead of showing stale migration data`);
    }
  }
});


test("logische apparaatbronnen zijn standaard compact en tonen alle details na uitklappen", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._expanded = new Set();
  panel.t = (key) => key;
  panel.icon = (name) => name;
  panel._data = { zigbee: { mqtt_available: true, bridge_state: "online" } };
  panel._activeSource = () => ({ id: "sensor.hue_illuminance" });
  panel._isUp = () => true;
  panel._state = () => ({ state: "20" });
  panel._format = () => "20";
  const device = {
    id: "hue-outdoor",
    sources: [
      { id: "sensor.hue_illuminance", name: "Licht", role: "primary" },
      { id: "sensor.hue_temperature", name: "Temperatuur", role: "temperature" },
      { id: "binary_sensor.hue_motion", name: "Beweging", role: "motion" },
    ],
  };

  const collapsed = panel._sourceRows(device);
  assert.match(collapsed, /aria-expanded="false"/);
  assert.match(collapsed, /Licht/);
  assert.match(collapsed, /Temperatuur/);
  assert.match(collapsed, /Beweging/);
  assert.doesNotMatch(collapsed, /class="source-details"/);
  assert.doesNotMatch(collapsed, /sensor\.hue_temperature/);

  panel._expanded.add("sources:hue-outdoor");
  const expanded = panel._sourceRows(device);
  assert.match(expanded, /aria-expanded="true"/);
  assert.match(expanded, /class="source-details"/);
  assert.match(expanded, /sensor\.hue_temperature/);
  assert.match(expanded, /binary_sensor\.hue_motion/);
  assert.match(expanded, /primary/);
});

test("bronbalk kan met de pijl worden open- en dichtgeklapt", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._expanded = new Set();
  let renders = 0;
  panel._renderContent = () => { renders += 1; };
  const click = () => panel._onClick({
    target: {
      closest: () => ({ dataset: { action: "toggle-sources", value: "hue-outdoor" } }),
    },
  });

  click();
  assert.equal(panel._expanded.has("sources:hue-outdoor"), true);
  click();
  assert.equal(panel._expanded.has("sources:hue-outdoor"), false);
  assert.equal(renders, 2);
});

test("compacte bronstatus houdt stand-by, Zigbee-offline en genegeerde bronnen herkenbaar", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._expanded = new Set();
  panel.t = (key) => key;
  panel.icon = () => "";
  panel._data = { zigbee: { mqtt_available: true, bridge_state: "offline" } };
  panel._activeSource = () => null;
  panel._isUp = () => true;
  const html = panel._sourceRows({
    id: "mixed-device",
    sources: [
      { id: "sensor.suspended", name: "Wachtende bron", suspended: true },
      { id: "sensor.zigbee", name: "Zigbee bron", kind: "zigbee", exists: true },
      { id: "sensor.ignored", name: "Genegeerde bron", ignored: true },
    ],
  });

  assert.match(html, /standby/);
  assert.match(html, /offline/);
  assert.match(html, /zigbee_ignored/);
});


test("compacte bronstatus onderscheidt een ontbrekende Zigbee-bron van een offline bron", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._expanded = new Set();
  panel.t = (key) => key;
  panel.icon = () => "";
  panel._data = { zigbee: { mqtt_available: true, bridge_state: "online" } };
  panel._activeSource = () => null;
  const html = panel._sourceRows({
    id: "zigbee-device",
    sources: [{ id: "zigbee.missing", name: "Niet gevonden", kind: "zigbee", exists: false }],
  });
  assert.match(html, /missing/);
  assert.doesNotMatch(html, />offline</);
});


test("logische apparaatfuncties zijn standaard compact en tonen volledige kaarten na uitklappen", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._expanded = new Set();
  panel._data = {
    logical_devices: [
      { id: "blind-position", parent_id: "blind", parent_name: "Rolluik", name: "Rolluik positie", entity_id: "cover.sdm_blind", type: "cover", sources: [{ id: "cover.physical_position", kind: "entity", ignored: false }] },
      { id: "blind-tilt", parent_id: "blind", parent_name: "Rolluik", name: "Rolluik kanteling", entity_id: "cover.sdm_blind_tilt", type: "cover", sources: [{ id: "cover.physical_tilt", kind: "entity", ignored: false }] },
    ],
  };
  panel._filter = { logical: "all" };
  panel._search = { logical: "" };
  panel._replacementBlock = () => "";
  panel.typeLabel = (type) => type;
  panel.icon = () => "";
  panel.t = (key) => key;
  panel._deviceCard = (device) => `<div class="dev" data-device="${device.id}">${device.name}</div>`;

  const collapsed = panel._viewLogical();
  assert.match(collapsed, /data-action="migration-device" data-value="blind-position" data-name="Rolluik"/);
  assert.match(collapsed, /data-action="toggle"/);
  assert.match(collapsed, /data-value="functions:blind"/);
  assert.match(collapsed, /aria-expanded="false"/);
  assert.match(collapsed, /Rolluik positie/);
  assert.match(collapsed, /Rolluik kanteling/);
  assert.doesNotMatch(collapsed, /data-device="blind-position"/);
  assert.doesNotMatch(collapsed, /data-device="blind-tilt"/);

  panel._expanded.add("functions:blind");
  const expanded = panel._viewLogical();
  assert.match(expanded, /aria-expanded="true"/);
  assert.match(expanded, /data-device="blind-position"/);
  assert.match(expanded, /data-device="blind-tilt"/);
});


test("logical parent keeps group rollback on the parent card and hides child migration actions", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._expanded = new Set(["functions:blind"]);
  panel._data = {
    logical_devices: [
      { id: "blind-position", parent_id: "blind", parent_name: "Rolluik", name: "Positie", entity_id: "cover.sdm_position", type: "cover", sources: [{ id: "cover.physical_position", kind: "entity", ignored: false }] },
      { id: "blind-tilt", parent_id: "blind", parent_name: "Rolluik", name: "Kanteling", entity_id: "cover.sdm_tilt", type: "cover", sources: [{ id: "cover.physical_tilt", kind: "entity", ignored: false }] },
    ],
    migration_recovery: [{
      id: "tx-blind",
      logical_device_id: "blind",
      status: "verified",
      created_at: "2026-11-28T12:00:00Z",
      rollback_blocked_by_later: false,
    }],
  };
  panel._filter = { logical: "all" };
  panel._search = { logical: "" };
  panel._replacementBlock = () => "";
  panel.typeLabel = (type) => type;
  panel.icon = () => "";
  panel.t = (key) => key;
  panel._deviceCard = (device, options = {}) =>
    `<div class="dev" data-device="${device.id}" data-hide-migration="${Boolean(options.hideMigration)}"></div>`;

  const html = panel._viewLogical();

  assert.match(html, /data-action="yaml-migration-rollback" data-value="tx-blind"/);
  assert.doesNotMatch(html, /data-action="migration-device"/);
  assert.match(html, /data-hide-migration="true"/);
});





test("source replacement history is separate, grouped, expandable and retained after rollback", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._lang = "nl";
  panel._expanded = new Set();
  panel._data = {
    replacement_suggestions: [],
    logical_devices: [
      {
        id: "cap-power", parent_id: "device-1", parent_name: "Droogkastmeter",
        name: "Vermogen", type: "sensor", entity_id: "sensor.sdm_power", sources: [],
        replacement_history: [{
          transaction_id: "replace-1", parent_id: "device-1", transaction_size: 2,
          source_role: "primary", source_from: "sensor.old_power", source_to: "sensor.new_power",
          created_at: "2026-12-08T10:00:00+00:00", rollback_supported: true,
        }],
      },
      {
        id: "cap-energy", parent_id: "device-1", parent_name: "Droogkastmeter",
        name: "Energie", type: "sensor", entity_id: "sensor.sdm_energy", sources: [],
        replacement_history: [{
          transaction_id: "replace-1", parent_id: "device-1", transaction_size: 2,
          source_role: "primary", source_from: "sensor.old_energy", source_to: "sensor.new_energy",
          created_at: "2026-12-08T10:00:00+00:00", rollback_supported: true,
        }],
      },
    ],
  };
  panel._filter = { logical: "all" };
  panel._search = { logical: "" };
  panel.typeLabel = (type) => type;
  panel.icon = () => "";
  panel.t = (key) => key;
  panel._deviceCard = (device) => `<div data-device="${device.id}"></div>`;

  assert.equal(panel._replacementBlock(), "");
  const logicalHtml = panel._viewLogical();
  assert.doesNotMatch(logicalHtml, /Geschiedenis bronvervangingen/);

  const collapsed = panel._viewHistory();
  assert.match(collapsed, /Geschiedenis bronvervangingen/);
  assert.match(collapsed, /2\/2 functies/);
  assert.match(collapsed, /aria-expanded="false"/);
  assert.doesNotMatch(collapsed, /sensor\.old_power/);

  panel._expanded.add("source-history:replace-1");
  const expanded = panel._viewHistory();
  assert.match(expanded, /sensor\.old_power/);
  assert.match(expanded, /sensor\.new_energy/);
  assert.match(expanded, /data-action="replacement-rollback"/);

  for (const device of panel._data.logical_devices) {
    device.replacement_history[0].status = "rolled_back";
    device.replacement_history[0].rolled_back_at = "2026-12-08T10:05:00+00:00";
  }
  const rolledBack = panel._viewHistory();
  assert.match(rolledBack, /Teruggedraaid/);
  assert.doesNotMatch(rolledBack, /data-action="replacement-rollback"/);
});


test("legacy device_id warnings do not create migration groups or inflate the migration badge", () => {
  const panel = Object.create(SdmPanel.prototype);
  const sourceEntry = {
    id: "light.physical",
    device_id: "physical-device",
    device_name: "Moes",
    usage: {},
  };
  panel._data = {
    logical_devices: [{
      id: "logical-device",
      name: "Garage lamp",
      entity_id: "light.sdm_garage",
      sources: [sourceEntry],
    }],
    configuration_discovery: {
      yaml_entity_references: {
        device_references: [{
          reference_id: "legacy-reference",
          device_id: "physical-device",
          path: "automations.yaml",
          line: 42,
          sdm_matches: [{ logical_device_id: "logical-device" }],
        }],
      },
    },
  };
  panel._srcUsage = (item) => item.usage;
  panel._usageLists = (usage) => Object.entries(usage || {});

  let groups = panel._migrationPhysicalGroups();
  assert.equal(groups.physical.length, 0);
  assert.equal(groups.logical.length, 0);

  sourceEntry.usage = {
    automations: [{ entity_id: "automation.garage_lamp", name: "Garage lamp" }],
  };
  groups = panel._migrationPhysicalGroups();
  assert.equal(groups.physical.length, 1);
  assert.equal(groups.physical[0].items.length, 1);
  assert.equal(groups.physical[0].items[0].group, "automations");
  assert.equal(groups.physical[0].items[0].item.entity_id, "automation.garage_lamp");
});

test("successful YAML rollback forces a fresh discovery refresh", async () => {
  const panel = Object.create(SdmPanel.prototype);
  const calls = [];
  panel._rollbackInProgress = new Set();
  panel._renderAll = () => calls.push("render-all");
  panel._refreshRecoveryHistory = async () => {
    calls.push("refresh-recovery");
    return [{
      id: "transaction-1",
      status: "verified",
      rollback_verification: { mode: "full" },
      rollback_blocked_by_later: false,
      scope: ["automations.yaml"],
      mappings: [{ sdm_entity_id: "light.sdm_lamp", original_entity_id: "light.physical_lamp" }],
    }];
  };
  panel._askRollbackChoice = async () => true;
  panel._askRecoveryArtifactsChoice = async () => true;
  panel._hass = {
    async callWS(request) {
      calls.push(["rollback", request.transaction_id, request.revert_added_sdm_references]);
      return {
        success: true,
        status: "rolled_back",
        rollback_verification: { success: true, partial: false },
      };
    },
  };
  panel._load = async (...args) => calls.push(["load", ...args]);
  panel._showToast = (message) => calls.push(["toast", message]);
  panel.t = (key) => key;

  const originalConfirm = sandbox.window.confirm;
  sandbox.window.confirm = () => true;
  try {
    await panel._rollbackYamlMigration("transaction-1");
  } finally {
    sandbox.window.confirm = originalConfirm;
  }

  assert.ok(calls.some((call) => Array.isArray(call) && call[0] === "rollback"));
  assert.deepEqual(calls.filter((call) => Array.isArray(call) && call[0] === "load").at(-1), ["load", true, true]);
  assert.equal(panel._rollbackInProgress.has("transaction-1"), false);
});


test("failed YAML rollback opens recovery details and preserves the technical error", async () => {
  const panel = Object.create(SdmPanel.prototype);
  const calls = [];
  panel._rollbackInProgress = new Set();
  panel._tab = "migration";
  panel._renderAll = () => calls.push("render-all");
  panel._saveTab = () => calls.push("save-tab");
  let refreshes = 0;
  panel._refreshRecoveryHistory = async () => {
    refreshes += 1;
    return [{
      id: "transaction-1",
      status: refreshes === 1 ? "verified" : "rollback_pending",
      rollback_blocked_by_later: false,
      scope: ["automations.yaml"],
      mappings: [],
      rollback_verification: { mode: "full", partial: true },
    }];
  };
  panel._askRollbackChoice = async () => true;
  panel._askRecoveryArtifactsChoice = async () => true;
  panel._hass = {
    async callWS() {
      throw new Error("rollback_preexisting_choice_locked");
    },
  };
  panel._showToast = (message) => calls.push(["toast", message]);
  panel.t = (key) => key;

  const originalConfirm = sandbox.window.confirm;
  sandbox.window.confirm = () => true;
  try {
    await panel._rollbackYamlMigration("transaction-1");
  } finally {
    sandbox.window.confirm = originalConfirm;
  }

  assert.equal(panel._tab, "recovery");
  assert.equal(panel._migrationRecoveryNotice?.kind, "rollback");
  assert.equal(panel._migrationRecoveryNotice?.detail, "rollback_preexisting_choice_locked");
  assert.ok(calls.includes("save-tab"));
  assert.ok(calls.includes("render-all"));
  assert.equal(panel._rollbackInProgress.has("transaction-1"), false);
});



test("startup initialization issue uses correct singular and plural device labels", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._lang = "nl";

  assert.equal(
    panel._issueText({ code: "sources_initializing", count: 1 }),
    "Bronnen van 1 logisch apparaat worden geïnitialiseerd na het opstarten van Home Assistant.",
  );
  assert.equal(
    panel._issueText({ code: "sources_initializing", count: 7 }),
    "Bronnen van 7 logische apparaten worden geïnitialiseerd na het opstarten van Home Assistant.",
  );

  panel._lang = "en";
  assert.equal(
    panel._issueText({ code: "sources_initializing", count: 1 }),
    "Sources for 1 logical device are initializing after Home Assistant startup.",
  );
  assert.equal(
    panel._issueText({ code: "sources_initializing", count: 7 }),
    "Sources for 7 logical devices are initializing after Home Assistant startup.",
  );
});


test("badge and overview KPI count logical parents, not capability rows", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._data = {
    logical_devices: [
      { id: "living-light", parent_id: "living-room", type: "light" },
      { id: "living-brightness", parent_id: "living-room", type: "sensor" },
      { id: "living-temperature", parent_id: "living-room", type: "temperature" },
      { id: "standalone-switch", parent_id: "standalone-switch", type: "switch" },
    ],
  };

  assert.equal(panel._logicalDeviceCount(), 2);

  const typeCounts = panel._logicalDeviceTypeCounts();
  assert.equal(typeCounts.get("light").size, 1);
  assert.equal(typeCounts.get("sensor").size, 1);
  assert.equal(typeCounts.get("temperature").size, 1);
  assert.equal(typeCounts.get("switch").size, 1);

  // Both visible count locations must use the same parent-aware helper.
  assert.match(source, /logical:\s*this\._logicalDeviceCount\(\)/);
  assert.match(source, /this\._logicalDeviceCount\(\), this\.t\("kpi_logical"\)/);
});


test("whole-device replacement and logical deletion are independent parent-level workflows", () => {
  assert.match(source, /data-action="whole-replacement-start"/);
  assert.match(source, /data-action="logical-delete-start"/);
  assert.match(source, /smart_device_manager\/whole_replacement_preview/);
  assert.match(source, /smart_device_manager\/whole_replacement_apply/);
  assert.match(source, /smart_device_manager\/logical_delete_preview/);
  assert.match(source, /smart_device_manager\/logical_delete_apply/);
  assert.match(source, /hideWholeActions: true/);
  assert.match(source, /Niet aanwezig · SDM-functie behouden en opschorten/);
  assert.match(source, /whole-replacement-missing-confirm/);
  assert.match(source, /Bewaren en vervangen/);
  assert.match(source, /Verwijderen is voorlopig geblokkeerd omdat volledig herstel/);
  assert.match(source, /preview_token: dlg\.scan\.preview_token/);
});

test("forced logical deletion requires an explicit irreversible confirmation", () => {
  const methodStart = source.indexOf("async _applyLogicalDelete(force, migrationRetention = null)");
  const methodEnd = source.indexOf("// ---------------------------------------------------------------- dialoog: verwijderen", methodStart);
  assert.notEqual(methodStart, -1);
  assert.notEqual(methodEnd, -1);
  const method = source.slice(methodStart, methodEnd);
  assert.match(method, /window\.confirm/);
  assert.match(method, /confirm_irreversible:\s*true/);
  assert.match(method, /force:\s*Boolean\(force\)/);
});


test("whole-device replacement apply sends the exact preview token and capability choices", () => {
  const start = source.indexOf("async _applyWholeReplacement()");
  const end = source.indexOf("async _startLogicalDelete", start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  const method = source.slice(start, end);
  assert.match(method, /preview_token:\s*dlg\.preview\.preview_token/);
  assert.match(method, /candidate_entities:\s*dlg\.preview\?\.replacement_kind === "zigbee_button" \? \{\} : dlg\.candidateEntities/);
  assert.match(method, /missing_capability_ids:\s*skipped/);
  assert.match(source, /wholeReplacementCapability/);
  assert.match(source, /wholeReplacementDevice/);
});

test("single and grouped logical-device cards expose parent-level replacement and deletion", () => {
  assert.match(source, /const wholeActions = options\.hideWholeActions \? ""/);
  assert.match(source, /data-action="whole-replacement-start" data-value="\$\{esc\(parentId\)\}"/);
  assert.match(source, /data-action="logical-delete-start" data-value="\$\{esc\(parentId\)\}"/);
  assert.match(source, /children\.map\(\(child\) => this\._deviceCard\(child, \{ hideMigration: Boolean\(groupRecovery\), hideWholeActions: true, hideVisibilityControl: true \}\)\)/);
  assert.match(source, /<div class="foot">\$\{deviceMigrationAction\}[\s\S]*?data-action="whole-replacement-start"/);
});


test("migrated logical-device deletion offers rollback and explicit history retention choices", () => {
  assert.match(source, /data-action="logical-delete-rollback"/);
  assert.match(source, /data-action="logical-delete-keep-history"/);
  assert.match(source, /data-action="logical-delete-delete-history"/);
  assert.match(source, /migration_retention: *migrationRetention/);
  assert.match(source, /rollback_verified !== true/);
});

test("logical deletion apply sends the exact reference-scan preview token", () => {
  const start = source.indexOf("async _applyLogicalDelete(force, migrationRetention = null)");
  const end = source.indexOf("// ---------------------------------------------------------------- dialoog: verwijderen", start);
  assert.notEqual(start, -1);
  assert.notEqual(end, -1);
  assert.match(source.slice(start, end), /preview_token:\s*dlg\.scan\.preview_token/);
});


test("skipped whole-device capabilities require explicit retention confirmation before apply", async () => {
  const panel = Object.create(SdmPanel.prototype);
  const requests = [];
  panel._dlg = {
    kind: "whole-replacement",
    parentId: "logical-parent",
    selectedDeviceId: "new-device",
    preview: {
      preview_token: "fresh-preview",
      capabilities: [
        { logical_id: "cap-switch", name: "Switch", type: "switch" },
        { logical_id: "cap-light", name: "Light", type: "light" },
      ],
    },
    candidateEntities: { "cap-switch": "switch.new" },
  };
  panel._hass = {
    async callWS(request) { requests.push(request); return { success: true }; },
  };
  panel._renderDialog = () => {};
  panel._showToast = () => {};
  panel._refreshSoon = async () => {};
  panel._load = async () => {};

  await panel._applyWholeReplacement();
  assert.equal(panel._dlg.kind, "whole-replacement-missing-confirm");
  assert.deepEqual(panel._dlg.pendingMissingIds, ["cap-light"]);
  assert.equal(requests.length, 0, "no replacement may apply before the keep decision");

  await panel._commitWholeReplacement();
  assert.equal(requests.length, 1);
  assert.equal(requests[0].preview_token, "fresh-preview");
  assert.deepEqual(requests[0].missing_capability_ids, ["cap-light"]);
  assert.equal(requests[0].missing_action, "keep");
  assert.equal(requests[0].candidate_entities["cap-switch"], "switch.new");
  assert.equal(panel._dlg, null);
  assert.match(source, /Ontbrekende functies behouden\?/);
  assert.match(source, /Als je ze niet wilt behouden, annuleer je de volledige vervanging/);
});


test("whole-device replacement keeps the wizard open and displays apply errors", async () => {
  const panel = Object.create(SdmPanel.prototype);
  let toast = "";
  let renders = 0;
  panel._dlg = {
    kind: "whole-replacement-missing-confirm",
    parentId: "logical-parent",
    selectedDeviceId: "new-device",
    preview: { preview_token: "preview", capabilities: [{ logical_id: "missing-cap" }] },
    candidateEntities: { "mapped-cap": "switch.new" },
    pendingMissingIds: ["missing-cap"],
  };
  panel._hass = {
    async callWS() {
      throw { code: "parent_replacement_signature_unavailable", message: "source signature unavailable" };
    },
  };
  panel._renderDialog = () => { renders += 1; };
  panel._showToast = (message) => { toast = message; };

  await panel._commitWholeReplacement();
  assert.equal(panel._dlg.kind, "whole-replacement-missing-confirm");
  assert.equal(panel._dlg.busy, false);
  assert.equal(panel._dlg.error.code, "parent_replacement_signature_unavailable");
  assert.match(panel._dlg.error.message, /source signature unavailable/);
  assert.match(toast, /Foutcode: parent_replacement_signature_unavailable/);
  assert.ok(renders >= 1);
});

test("Zigbee button replacement preserves logical events and submits explicit action mapping", async () => {
  const panel = Object.create(SdmPanel.prototype);
  let applyRequest = null;
  panel._hass = {
    async callWS(request) {
      if (request.type.endsWith("_preview")) {
        return {
          replacement_kind: "zigbee_button",
          preview_token: "button-preview",
          capabilities: [{ logical_id: "button-cap", event_types: ["press", "double"] }],
          current_action_map: { single: "press" },
          devices: [{
            device_id: "0x02", name: "Nieuwe knop", manufacturer: "Moes",
            model: "X", actions: ["single", "toggle", "long", "quadruple"],
          }],
        };
      }
      applyRequest = request;
      return { success: true };
    },
  };
  panel._renderDialog = () => {};
  panel._showToast = () => {};
  panel._load = async () => {};

  await panel._startWholeReplacement("logical-button-parent");
  assert.equal(panel._dlg.kind, "whole-replacement-button");
  panel._onChange({ target: {
    dataset: { wholeReplacementDevice: "" },
    value: "0x02",
  } });
  assert.equal(JSON.stringify(panel._dlg.actionMapping), JSON.stringify({ press: "single" }));
  assert.equal(JSON.stringify(panel._dlg.newActions), JSON.stringify([]));
  panel._onChange({ target: {
    dataset: { wholeReplacementAction: "press" },
    value: "toggle",
  } });
  panel._onChange({ target: {
    dataset: { wholeReplacementAction: "double" },
    value: "long",
  } });
  assert.equal(JSON.stringify(panel._dlg.actionMapping), JSON.stringify({ press: "toggle", double: "long" }));

  let toast = "";
  panel._showToast = (message) => { toast = message; };
  panel._onChange({ target: {
    dataset: { wholeReplacementAction: "double" },
    value: "toggle",
  } });
  await panel._applyWholeReplacement();
  assert.match(toast, /maar aan één bestaand SDM-eventtype/);
  assert.equal(applyRequest, null);
  panel._onChange({ target: {
    dataset: { wholeReplacementAction: "double" },
    value: "long",
  } });
  panel._onChange({ target: {
    dataset: { wholeReplacementNewAction: "quadruple" },
    checked: true,
  } });
  assert.equal(JSON.stringify(panel._dlg.newActions), JSON.stringify(["quadruple"]));

  await panel._commitWholeReplacement([]);
  assert.equal(applyRequest.candidate_device_id, "0x02");
  assert.equal(JSON.stringify(applyRequest.candidate_entities), JSON.stringify({}));
  assert.equal(JSON.stringify(applyRequest.missing_capability_ids), JSON.stringify([]));
  assert.equal(JSON.stringify(applyRequest.button_action_mapping), JSON.stringify({
    toggle: "press",
    long: "double",
  }));
  assert.equal(JSON.stringify(applyRequest.button_new_event_types), JSON.stringify(["quadruple"]));
});


test("selecting a replacement device preselects its unique manual-only capability candidate", () => {
  const panel = Object.create(SdmPanel.prototype);
  let renders = 0;
  panel._dlg = {
    kind: "whole-replacement",
    selectedDeviceId: "",
    candidateEntities: {},
    preview: {
      devices: [{
        device_id: "new-device",
        capabilities: [{
          logical_id: "cap-switch",
          candidates: [{
            entity_id: "switch.new_plug",
            manual_only: true,
          }],
        }],
      }],
    },
  };
  panel._renderDialog = () => { renders += 1; };

  panel._onChange({ target: {
    dataset: { wholeReplacementDevice: "" },
    value: "new-device",
  } });

  assert.equal(panel._dlg.selectedDeviceId, "new-device");
  assert.equal(panel._dlg.candidateEntities["cap-switch"], "switch.new_plug");
  assert.equal(renders, 1);
});

test("whole-device replacement capability selection refreshes the apply control", () => {
  const panel = Object.create(SdmPanel.prototype);
  let renders = 0;
  panel._dlg = { kind: "whole-replacement", candidateEntities: {} };
  panel._renderDialog = () => { renders += 1; };

  panel._onChange({ target: {
    dataset: { wholeReplacementCapability: "cap-switch" },
    value: "switch.new",
  } });
  assert.equal(panel._dlg.candidateEntities["cap-switch"], "switch.new");
  assert.equal(renders, 1);

  panel._onChange({ target: {
    dataset: { wholeReplacementCapability: "cap-switch" },
    value: "",
  } });
  assert.equal("cap-switch" in panel._dlg.candidateEntities, false);
  assert.equal(renders, 2);
});

test("logical device cards use the exact responsive grid rule from main", () => {
  assert.ok(source.includes('return `<div class="card dev" style="--c: var(--sdm-${status.cls === "info" ? "accent" : status.cls})">'));
  assert.ok(!source.includes('status.cls})\'>'));
  assert.match(source, /\.devices \{ grid-template-columns: repeat\(auto-fill, minmax\(340px, 1fr\)\); \}/);
  assert.doesNotMatch(source, /\.devices \{ grid-template-columns: repeat\(3, minmax\(0, 1fr\)\);/);
  assert.doesNotMatch(source, /@media \(max-width: (900|600)px\) \{ \.devices/);
  assert.doesNotMatch(source, /\.devices > \.dev, \.devices > \.logical-parent-group/);
  assert.doesNotMatch(source, /\.dev > \*, \.logical-parent-group > \*/);
});


test("migration preview distinguishes device ID action references", () => {
  assert.match(source, /item\.reference_type === "device_id"/);
  assert.match(source, /item\.reference_type === "entity_registry_id"/);
  assert.match(source, /Apparaat-ID/);
  assert.match(source, /Entiteitsregister-ID/);
  assert.match(source, /reference\.migration_reason/);
});


test("logical deletion groups scan uncertainties and explains why normal deletion is blocked", () => {
  const panel = Object.create(SdmPanel.prototype);
  const host = { innerHTML: "" };
  panel._built = true;
  panel._lang = "nl";
  panel.t = (key) => key;
  panel.shadowRoot = { getElementById: () => host };
  panel._dlg = {
    kind: "logical-delete-preview",
    parentId: "logical-parent",
    scan: {
      capability_count: 2,
      reference_count: 0,
      possible_references: [],
      migration_transactions: [
        {
          id: "verified-cleanup",
          logical_device_name: "Test Device 1",
          status: "rolled_back",
          backup_count: 0,
          rollback_verified: true,
          recovery_artifacts_deleted: true,
        },
        {
          id: "missing-backups",
          logical_device_name: "Test Device 2",
          status: "rolled_back",
          backup_count: 0,
          rollback_verified: false,
          rollback_available: false,
          rollback_partial: true,
        },
      ],
      scan_status: "partial",
      scan_errors: [
        ...Array.from({ length: 23 }, () => ({
          source: "dashboards",
          reason: "dynamic_reference_cannot_be_attributed",
          dashboard: "Dashboard Alpha",
          location: "views[0].cards[0]",
        })),
        {
          source: "dashboards",
          reason: "auto_generated_dashboard_not_inspected",
          dashboard: "Tablet",
        },
      ],
    },
  };

  panel._renderDialog();

  assert.match(host.innerHTML, /2 functies/);
  assert.match(host.innerHTML, /0 bewezen/);
  assert.match(host.innerHTML, /Scan-onzekerheden: 24 meldingen in 2 groepen/);
  assert.match(host.innerHTML, /Dashboard Alpha · views\[0\]\.cards\[0\]/,
    "dashboard uncertainty should expose the exact nested config location");
  assert.match(host.innerHTML, /Normaal verwijderen is uitgeschakeld/);
  assert.match(host.innerHTML, /de scan is onvolledig en kan geen zekerheid geven/);
  assert.match(host.innerHTML, /herstelbestanden bewust verwijderd na geverifieerde rollback/);
  assert.match(host.innerHTML, /geen herstelback-ups beschikbaar — rollback kan niet veilig worden uitgevoerd/);
  assert.match(host.innerHTML, /data-action="logical-delete-normal" disabled/);
  assert.equal(
    (host.innerHTML.match(/dynamic_reference_cannot_be_attributed/g) || []).length,
    1,
    "repeated identical scan uncertainties should be summarized into one group",
  );
});


test("rollback mode dialog exposes full rollback, current-source retention and cancel", () => {
  const panel = Object.create(SdmPanel.prototype);
  const host = { innerHTML: "" };
  panel._built = true;
  panel._lang = "nl";
  panel.t = (key) => key;
  panel.shadowRoot = { getElementById: () => host };
  panel._dlg = { kind: "rollback-mode-choice" };

  panel._renderDialog();

  assert.match(host.innerHTML, /mig_rollback_mode_title/);
  assert.match(host.innerHTML, /data-action="rollback-mode-full"/);
  assert.match(host.innerHTML, /data-action="rollback-mode-current"/);
  assert.match(host.innerHTML, /data-action="rollback-mode-cancel"/);
  assert.match(host.innerHTML, /Onbekende of incompatibele verwijzingen blijven staan/);

  const outcomes = [];
  for (const [action, expected] of [
    ["rollback-mode-full", "full"],
    ["rollback-mode-current", "keep-current-source"],
    ["rollback-mode-cancel", null],
  ]) {
    panel._dlg = { kind: "rollback-mode-choice" };
    panel._rollbackChoiceResolver = (value) => outcomes.push(value);
    panel._renderDialog = () => {};
    panel._onClick({
      target: {
        closest: () => ({ dataset: { action } }),
      },
    });
    assert.equal(outcomes.at(-1), expected, action);
    assert.equal(panel._rollbackChoiceResolver, null);
  }
});


test("recovery retention choice is centered and keeps actions visible on short screens", () => {
  const panel = Object.create(SdmPanel.prototype);
  const host = { innerHTML: "" };
  panel._built = true;
  panel._lang = "nl";
  panel._dlg = { kind: "rollback-artifacts-choice" };
  panel.shadowRoot = { getElementById: () => host };

  panel._renderDialog();

  assert.match(host.innerHTML, /class="rollback-artifacts-overlay"/);
  assert.match(host.innerHTML, /role="dialog" aria-modal="true"/);
  assert.match(host.innerHTML, /class="rollback-artifacts-content"/);
  assert.match(host.innerHTML, /class="rollback-artifacts-actions"/);
  assert.match(host.innerHTML, /data-action="rollback-artifacts-cancel"/);
  assert.match(host.innerHTML, /data-action="rollback-artifacts-delete"/);
  assert.match(host.innerHTML, /data-action="rollback-artifacts-keep"/);
  assert.match(source, /\.rollback-artifacts-overlay\s*\{[^}]*position:\s*fixed;[^}]*inset:\s*0;[^}]*display:\s*grid;[^}]*place-items:\s*center;/);
  assert.match(source, /\.rollback-artifacts-dialog\s*\{[^}]*display:\s*flex;[^}]*flex-direction:\s*column;[^}]*overflow:\s*hidden;/);
  assert.match(source, /\.rollback-artifacts-content\s*\{[^}]*overflow-y:\s*auto;/);
  assert.match(source, /\.rollback-artifacts-actions\s*\{[^}]*flex:\s*0 0 auto;/);
  assert.match(source, /@media \(max-width: 600px\)\s*\{[\s\S]*?\.rollback-artifacts-actions \.btn\s*\{[^}]*flex-basis:\s*100%;/);
});


test("whole-device replacement choice list separates standard and other devices and searches metadata", () => {
  assert.match(source, /standardDevices = allDevices\.filter/);
  assert.match(source, /candidate\.manual_only/);
  assert.match(source, /data-whole-replacement-search/);
  assert.match(source, /data-search=/);
  assert.match(source, /Zoek apparaat op naam, fabrikant of model/);
  assert.match(source, /Andere apparaten tonen/);
  assert.match(source, /Zoeken controleert ook de overige kandidaten/);
});

test("whole-device replacement search can reveal a matching non-standard device", () => {
  const panel = Object.create(SdmPanel.prototype);
  const options = [
    { value: "device-sonoff", dataset: { search: "sonoff zbmini", standard: "false" }, hidden: true },
    { value: "device-ikea", dataset: { search: "ikea tradfri", standard: "true" }, hidden: false },
    { value: "device-aqara", dataset: { search: "aqara sensor", standard: "false" }, hidden: true },
  ];
  panel._dlg = { kind: "whole-replacement", showOtherDevices: false, deviceSearch: "", selectedDeviceId: "" };
  panel.shadowRoot = { querySelectorAll: () => options };

  panel._onInput({ target: { dataset: { wholeReplacementSearch: "" }, value: "sonoff" } });

  assert.equal(panel._dlg.deviceSearch, "sonoff");
  assert.equal(options[0].hidden, false, "matching non-standard result is searchable");
  assert.equal(options[1].hidden, true, "non-matching standard result is filtered");
  assert.equal(options[2].hidden, true, "non-matching other result stays hidden");
});

test("whole-device replacement other-device toggle changes list visibility state", async () => {
  const panel = Object.create(SdmPanel.prototype);
  let renders = 0;
  panel._dlg = { kind: "whole-replacement", showOtherDevices: false };
  panel._renderDialog = () => { renders += 1; };

  await panel._onClick({ target: { closest: () => ({ dataset: { action: "whole-replacement-toggle-other" } }) } });

  assert.equal(panel._dlg.showOtherDevices, true);
  assert.equal(renders, 1);
});

test("every existing replacement capability has an explicit not-present choice", () => {
  assert.match(source, /Niet aanwezig · SDM-functie behouden en opschorten/);
  assert.match(source, /Geen passende entiteit op dit apparaat\. Kies “Niet aanwezig”/);
});


test("energy history selector label exists in Dutch and English panel translations", () => {
  const nl = source.match(/const I18N = \{\s*nl: \{([\s\S]*?)\n  \},\s*en: \{/);
  const en = source.match(/\n  en: \{([\s\S]*?)\n  \},\n\};/);

  assert.ok(nl, "Dutch panel translations must exist");
  assert.ok(en, "English panel translations must exist");
  assert.match(nl[1], /f_energy_history_sources:\s*"Extra cumulatieve energiesensor per energiemeter \(optioneel\)"/);
  assert.match(en[1], /f_energy_history_sources:\s*"Additional cumulative energy history sensor per energy meter \(optional\)"/);
});
