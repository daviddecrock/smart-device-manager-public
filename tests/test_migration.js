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

const sandbox = {
  window: { confirm: () => true, setTimeout: global.setTimeout, clearTimeout: global.clearTimeout },
  HTMLElement: class HTMLElement {},
  customElements: {
    get() {
      return undefined;
    },
    define() {},
  },
  performance: { now: () => 1 },
  TextEncoder,
  setTimeout: global.setTimeout,
};

vm.runInNewContext(
  `${source}\nglobalThis.__SdmPanelForTests = SdmPanel;`,
  sandbox,
);

const SdmPanel = sandbox.__SdmPanelForTests;

function usage(entityIds) {
  return {
    total: entityIds.length,
    items: {
      automations: entityIds.map((entity_id) => ({
        entity_id,
        name: entity_id,
      })),
    },
  };
}

function createDevice(id, ignored = false) {
  return {
    id,
    name: `Testapparaat ${id}`,
    type: "switch",
    entity_id: `switch.sdm_${id}`,
    sources: [
      {
        id: `switch.physical_${id}`,
        role: "primary",
        ignored,
        usage: usage([
          "automation.verlichting",
          "automation.verwarming",
        ]),
      },
      {
        id: `switch.backup_${id}`,
        role: "fallback",
        ignored,
        usage: usage([
          "automation.verlichting",
        ]),
      },
    ],
    usage: usage([]),
  };
}

function calculateMigration(devices) {
  const panel = Object.create(SdmPanel.prototype);
  panel._data = { logical_devices: devices };
  return panel._migration();
}

test("meerdere bronnen tellen dezelfde verwijzing niet dubbel per logisch apparaat", () => {
  const result = calculateMigration([createDevice("lamp")]);

  assert.equal(result.viaSource, 2);
  assert.equal(result.viaSdm, 0);
  assert.equal(result.total, 2);
  assert.equal(result.todo.length, 2);
  assert.equal(result.perDevice[0].source, 2);
});

test("genegeerd apparaat telt niet mee in migratieteller of migratielijst", () => {
  const device = createDevice("lamp", true);
  device.usage = usage(["automation.already_migrated"]);
  const result = calculateMigration([device]);

  assert.equal(result.viaSource, 0);
  assert.equal(result.viaSdm, 0);
  assert.equal(result.total, 0);
  assert.equal(result.pct, null);
  assert.equal(result.todo.length, 0);
  assert.equal(result.perDevice[0].source, 0);
  assert.equal(result.perDevice[0].sdm, 0);
});

test("SDM-gebruik blijft meetellen als minstens één fysieke bron actief is", () => {
  const device = createDevice("lamp", false);
  device.sources[1].ignored = true;
  device.usage = usage(["automation.already_migrated"]);

  const result = calculateMigration([device]);

  assert.equal(result.viaSource, 2);
  assert.equal(result.viaSdm, 1);
  assert.equal(result.total, 3);
});

test("hersteld apparaat telt opnieuw mee voor migratie", () => {
  const device = createDevice("lamp", true);

  const ignoredResult = calculateMigration([device]);
  assert.equal(ignoredResult.total, 0);

  for (const source of device.sources) {
    source.ignored = false;
  }

  const restoredResult = calculateMigration([device]);

  assert.equal(restoredResult.viaSource, 2);
  assert.equal(restoredResult.total, 2);
  assert.equal(restoredResult.todo.length, 2);
  assert.equal(restoredResult.perDevice[0].source, 2);
});

test("dezelfde verwijzing bij meerdere logische apparaten blijft aan beide gekoppeld", () => {
  const first = createDevice("eerste");
  const second = createDevice("tweede");

  const result = calculateMigration([first, second]);

  assert.equal(result.viaSource, 4);
  assert.equal(result.todo.length, 2);

  const sharedAutomation = result.todo.find(
    (item) => item.item.entity_id === "automation.verlichting",
  );

  assert.ok(sharedAutomation);
  assert.equal(sharedAutomation.devices.size, 2);
});


test("YAML migration preview warns about uninspected templates", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._lang = "nl";
  panel._data = {
    logical_devices: [{ id: "logical-1" }],
    yaml_migration_plan: {
      status: "ready_for_review",
      ready: 1,
      blocked: 0,
      dashboard_blocked: 0,
      dashboard_dynamic_blocked: 0,
      dashboard_scan_status: "complete",
      skipped_ignored: 0,
      scan_complete: true,
      unresolved_dynamic_references: 0,
      unresolved_template_fields: 2,
      scan_errors: 0,
      items: [],
    },
  };

  const html = panel._yamlMigrationBlock();
  assert.match(html, /2 YAML-sjabloonveld\(en\) niet inhoudelijk gecontroleerd/);
  assert.match(html, /Klaar voor controle/);
  assert.match(html, /2 YAML-sjabloonveld\(en\) niet inhoudelijk gecontroleerd/);
  assert.doesNotMatch(html, /data-action="yaml-migration-apply"/);
});


test("YAML migration preview is visible and explicitly read-only", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._lang = "nl";
  panel._data = {
    yaml_migration_plan: {
      status: "ready_for_review",
      ready: 1,
      blocked: 0,
      skipped_ignored: 0,
      scan_complete: true,
      unresolved_dynamic_references: 0,
      scan_errors: 0,
      items: [{
        path: "automations.yaml",
        line: 4,
        field: "action.target.entity_id",
        entity_id: "light.old_lamp",
        replacement: '"light.sdm_lamp"',
        status: "ready",
      }],
    },
  };

  const html = panel._yamlMigrationBlock();
  assert.match(html, /Automatisch YAML-migratievoorstel/);
  assert.match(html, /light\.old_lamp/);
  assert.match(html, /light\.sdm_lamp/);
  assert.match(html, /Uitgevoerde wijzigingen: 0/);
});


test("legacy global YAML preview cannot bypass per-device migration", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._lang = "nl";
  panel._data = {
    logical_devices: [{ id: "logical-1" }],
    yaml_migration_plan: {
      status: "ready_for_review",
      ready: 1,
      blocked: 0,
      dashboard_blocked: 0,
      dashboard_dynamic_blocked: 0,
      dashboard_scan_status: "complete",
      skipped_ignored: 0,
      scan_complete: true,
      unresolved_dynamic_references: 0,
      unresolved_template_fields: 0,
      scan_errors: 0,
      items: [],
      writes_performed: 0,
    },
  };

  const html = panel._yamlMigrationBlock();
  assert.doesNotMatch(html, /Veilige YAML-migratie uitvoeren/);
  assert.doesNotMatch(html, /data-action="yaml-migration-apply"/);
});

test("unsafe YAML migration preview never offers apply action", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._lang = "nl";
  panel._data = {
    logical_devices: [{ id: "logical-1" }],
    yaml_migration_plan: {
      status: "review_required",
      ready: 1,
      blocked: 0,
      dashboard_blocked: 0,
      dashboard_dynamic_blocked: 0,
      dashboard_scan_status: "complete",
      skipped_ignored: 0,
      scan_complete: true,
      unresolved_dynamic_references: 1,
      unresolved_template_fields: 0,
      scan_errors: 0,
      items: [],
      writes_performed: 0,
    },
  };

  const html = panel._yamlMigrationBlock();
  assert.doesNotMatch(html, /data-action="yaml-migration-apply"/);
});

test("migration history offers rollback only for rollbackable transactions", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._lang = "nl";
  panel._data = {
    migration_recovery: [
      {
        id: "verified-id",
        status: "verified",
        created_at: "2026-11-16T12:00:00Z",
        scope: ["automations.yaml"],
        backup_count: 1,
      },
      {
        id: "rolled-back-id",
        status: "rolled_back",
        created_at: "2026-11-16T12:01:00Z",
        scope: ["scripts.yaml"],
        backup_count: 1,
        rollback_verification: { success: true },
      },
    ],
  };
  panel.t = (key) => key;
  panel.icon = () => "";

  const html = panel._migrationRecoveryBlock();
  assert.match(html, /data-action="yaml-migration-rollback" data-value="verified-id"/);
  assert.doesNotMatch(html, /data-action="yaml-migration-rollback" data-value="rolled-back-id"/);
  assert.match(html, /data-action="recovery-delete" data-value="rolled-back-id"/);
  assert.match(html, /<details class="migration-history">/);
  assert.match(html, /Volledig teruggedraaide transacties/);
});



test("logical function card exposes a per-source migration action for entity sources", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._lang = "nl";
  panel._hass = {
    states: {
      "light.physical_lamp": { state: "on", attributes: {} },
      "light.sdm_lamp": { state: "on", attributes: {} },
    },
  };
  panel._data = { logical_devices: [] };
  panel._expanded = new Set();
  panel._migration = () => ({ perDevice: [{ dev: { id: "logical-lamp" }, source: 0, sdm: 0 }] });

  const html = panel._deviceCard({
    id: "logical-lamp",
    name: "Lamp",
    type: "light",
    platform: "light",
    entity_id: "light.sdm_lamp",
    entity_state: "on",
    event_types: [],
    sources: [{
      id: "light.physical_lamp",
      kind: "entity",
      role: "primary",
      ignored: false,
      exists: true,
      available: true,
      usage: { total: 0, items: {} },
    }],
    usage: { total: 0, items: {} },
  });

  assert.match(html, /data-action="migration-source" data-value="logical-lamp"/);
  assert.match(html, /Per bron migreren/);
  assert.match(html, /mdi:auto-fix/);
});


test("migrated logical device replaces migrate action with rollback action", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._lang = "nl";
  panel._hass = { states: { "light.sdm_lamp": { state: "on", attributes: {} } } };
  panel._data = {
    logical_devices: [],
    migration_recovery: [{
      id: "tx-lamp",
      logical_device_id: "logical-lamp",
      status: "verified",
      created_at: "2026-11-18T12:00:00Z",
      rollback_blocked_by_later: false,
    }],
  };
  panel._expanded = new Set();
  panel._migration = () => ({ perDevice: [{ dev: { id: "logical-lamp" }, source: 0, sdm: 0 }] });

  const html = panel._deviceCard({
    id: "logical-lamp",
    name: "Lamp",
    type: "light",
    platform: "light",
    entity_id: "light.sdm_lamp",
    event_types: [],
    sources: [{ id: "light.physical_lamp", kind: "entity", role: "primary", ignored: true, usage: { total: 0, items: {} } }],
    usage: { total: 0, items: {} },
  });

  assert.match(html, /data-action="yaml-migration-rollback" data-value="tx-lamp"/);
  assert.match(html, /Migratie terugdraaien/);
  assert.doesNotMatch(html, /data-action="migration-device"/);
});

test("logical device uses the newest rollbackable transaction when several exist", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._lang = "nl";
  panel._hass = { states: { "light.sdm_lamp": { state: "on", attributes: {} } } };
  panel._data = {
    logical_devices: [],
    migration_recovery: [
      {
        id: "tx-new",
        logical_device_id: "logical-lamp",
        status: "verified",
        created_at: "2026-11-18T13:00:00Z",
        rollback_blocked_by_later: false,
      },
      {
        id: "tx-old",
        logical_device_id: "logical-lamp",
        status: "verified",
        created_at: "2026-11-18T12:00:00Z",
        rollback_blocked_by_later: false,
      },
    ],
  };
  panel._expanded = new Set();
  panel._migration = () => ({ perDevice: [{ dev: { id: "logical-lamp" }, source: 0, sdm: 0 }] });

  const html = panel._deviceCard({
    id: "logical-lamp",
    name: "Lamp",
    type: "light",
    platform: "light",
    entity_id: "light.sdm_lamp",
    event_types: [],
    sources: [{ id: "light.physical_lamp", kind: "entity", role: "primary", ignored: false, usage: { total: 0, items: {} } }],
    usage: { total: 0, items: {} },
  });

  assert.match(html, /data-action="yaml-migration-rollback" data-value="tx-new"/);
  assert.doesNotMatch(html, /data-value="tx-old"/);
});

test("logical device keeps rollback unavailable when a newer migration must be reverted first", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._lang = "nl";
  panel.t = (key) => key;
  panel.icon = () => "";
  panel._hass = { states: { "light.sdm_lamp": { state: "on", attributes: {} } } };
  panel._data = {
    logical_devices: [],
    migration_recovery: [{
      id: "tx-lamp",
      logical_device_id: "logical-lamp",
      status: "verified",
      created_at: "2026-11-18T12:00:00Z",
      rollback_blocked_by_later: true,
    }],
  };
  panel._expanded = new Set();
  panel._migration = () => ({ perDevice: [{ dev: { id: "logical-lamp" }, source: 0, sdm: 0 }] });

  const html = panel._deviceCard({
    id: "logical-lamp",
    name: "Lamp",
    type: "light",
    platform: "light",
    entity_id: "light.sdm_lamp",
    event_types: [],
    sources: [{ id: "light.physical_lamp", kind: "entity", role: "primary", ignored: false, usage: { total: 0, items: {} } }],
    usage: { total: 0, items: {} },
  });

  assert.match(html, /disabled title="mig_rollback_order"/);
  assert.match(html, /mig_rollback_order/);
  assert.doesNotMatch(html, /data-action="migration-device"/);
  assert.doesNotMatch(html, /data-action="yaml-migration-rollback"/);
});

test("rolled back logical device shows the migration action again", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._lang = "nl";
  panel._hass = { states: { "light.sdm_lamp": { state: "on", attributes: {} } } };
  panel._data = {
    logical_devices: [],
    migration_recovery: [{
      id: "tx-lamp",
      logical_device_id: "logical-lamp",
      status: "rolled_back",
      rollback_verification: { success: true, partial: false },
      created_at: "2026-11-18T12:00:00Z",
    }],
  };
  panel._expanded = new Set();
  panel._migration = () => ({ perDevice: [{ dev: { id: "logical-lamp" }, source: 0, sdm: 0 }] });

  const html = panel._deviceCard({
    id: "logical-lamp",
    name: "Lamp",
    type: "light",
    platform: "light",
    entity_id: "light.sdm_lamp",
    event_types: [],
    sources: [{ id: "light.physical_lamp", kind: "entity", role: "primary", ignored: false, usage: { total: 0, items: {} } }],
    usage: { total: 0, items: {} },
  });

  assert.match(html, /data-action="migration-source" data-value="logical-lamp"/);
  assert.doesNotMatch(html, /data-action="yaml-migration-rollback"/);
});

test("logical device card hides wand action when no active entity source exists", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._lang = "nl";
  panel._hass = { states: {} };
  panel._data = { logical_devices: [], zigbee: { mqtt_available: true, bridge_state: "online" } };
  panel._expanded = new Set();
  panel._migration = () => ({ perDevice: [{ dev: { id: "logical-button" }, source: 0, sdm: 0 }] });

  const html = panel._deviceCard({
    id: "logical-button",
    name: "Button",
    type: "button",
    platform: "event",
    entity_id: "event.sdm_button",
    entity_state: null,
    event_types: ["single"],
    sources: [{
      id: "zigbee_button",
      kind: "zigbee",
      role: "primary",
      ignored: false,
      usage: { total: 0, items: {} },
    }],
    usage: { total: 0, items: {} },
  });

  assert.doesNotMatch(html, /data-action="migration-source"/);
});test("migration list groups all capabilities by physical Home Assistant device", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._lang = "nl";
  panel._expanded = new Set();
  panel._data = {
    logical_devices: [
      {
        id: "logical-lamp",
        name: "Testlamp",
        entity_id: "light.sdm_lamp",
        sources: [{
          id: "light.physical",
          kind: "entity",
          device_id: "ha-hue-sensor",
          device_name: "Hue Outdoor Sensor",
          ignored: false,
          usage: { total: 1, items: { automations: [
            { name: "Lamp automation", entity_id: "automation.lamp", edit: "/config/automation/edit/a1" },
          ] } },
        }],
      },
      {
        id: "logical-temperature",
        name: "Temperatuur",
        entity_id: "sensor.sdm_temperature",
        sources: [{
          id: "sensor.physical_temperature",
          kind: "entity",
          device_id: "ha-hue-sensor",
          device_name: "Hue Outdoor Sensor",
          ignored: false,
          usage: { total: 1, items: { dashboards: [
            { name: "Temperatuurkaart", entity_id: "sensor.temperature", edit: "/config/lovelace/dashboard" },
          ] } },
        }, {
          id: "hue_remote",
          kind: "zigbee",
          device_id: "ha-hue-sensor",
          device_name: "Hue Outdoor Sensor",
          ignored: false,
          usage: { total: 1, items: { automations: [
            { name: "Hue remote action", entity_id: "automation.hue_remote" },
          ] } },
        }],
      },
      {
        id: "logical-legacy",
        name: "Legacy remote",
        entity_id: "event.sdm_legacy_remote",
        sources: [{
          id: "legacy_remote",
          kind: "zigbee",
          device_id: "ha-legacy",
          device_name: "Legacy remote",
          ignored: false,
          usage: { total: 0, items: {} },
        }],
      },
      {
        id: "logical-cover",
        name: "Testrolluik",
        entity_id: "cover.sdm_rolluik",
        sources: [{
          id: "cover.physical",
          kind: "entity",
          device_id: "ha-roller",
          device_name: "Rolluik",
          ignored: false,
          usage: { total: 1, items: { automations: [
            { name: "Rolluik automation", entity_id: "automation.cover", edit: "/config/automation/edit/a2" },
          ] } },
        }],
      },
    ],
    dashboards: { scanned: [], skipped: [] },
    configuration_discovery: {
      yaml_entity_references: {
        device_references: [{
          reference_id: "legacy-remote-ref",
          device_id: "ha-legacy",
          path: "automations.yaml",
          line: 22,
          ignored: false,
          sdm_matches: [{ logical_device_id: "logical-legacy" }],
        }],
      },
    },
  };
  panel._migration = () => ({
    todo: [],
    pct: 0,
    total: 3,
    viaSdm: 0,
    viaSource: 3,
    perDevice: [],
  });
  panel._yamlMigrationBlock = () => "";
  panel._migrationRecoveryBlock = () => "";
  panel._usageLists = (usage) => Object.entries(usage?.items || {});
  panel._srcUsage = (source) => source.usage;
  panel._chips = () => "";
  panel.t = (key, values = {}) => key === "mig_device_title" ? `Migrate ${values.name}` : key;
  panel.icon = (name) => name;

  const html = panel._viewMigration();

  assert.match(html, /data-action="migration-physical" data-value="ha-hue-sensor"/);
  assert.match(html, /data-action="migration-physical" data-value="ha-roller"/);
  // Legacy device_id references are review warnings, not actionable entity migrations.
  // They appear only inside the selected device preview, never as migration-list groups.
  assert.doesNotMatch(html, /data-action="migration-physical" data-value="ha-legacy"/);
  assert.doesNotMatch(html, /Legacy remote/);
  assert.match(html, /Hue Outdoor Sensor/);
  assert.doesNotMatch(html, /data-action="migration-device"/);
  assert.doesNotMatch(html, /data-value="migration:physical:ha-hue-sensor" aria-expanded="true"/);
  panel._expanded.add("migration:physical:ha-hue-sensor");
  const expandedHtml = panel._viewMigration();
  assert.match(expandedHtml, /data-action="copy" data-value="light.sdm_lamp"/);
  assert.match(expandedHtml, /data-action="copy" data-value="sensor.sdm_temperature"/);
  assert.match(expandedHtml, /Lamp automation/);
  assert.match(expandedHtml, /Temperatuurkaart/);
  assert.match(expandedHtml, /Hue remote action/);
  assert.doesNotMatch(expandedHtml, /Oude device_id-verwijzing/);
  assert.doesNotMatch(expandedHtml, /automations.yaml:22/);
  assert.doesNotMatch(expandedHtml, /Rolluik automation/);
});

test("per-device migration never exposes per-reference selection", () => {
  assert.doesNotMatch(source, /data-migration-item/);
  assert.doesNotMatch(source, /selected_item_ids/);
  assert.match(source, /Migrate all references for this device/);
  assert.match(source, /Alle verwijzingen worden samen gemigreerd/);
  assert.match(source, /All references are migrated together/);
});



test("dashboard references are always included in migration usage", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel.t = (key) => key;
  const result = panel._usage(
    { total: 0, items: {} },
    [{
      dashboard: "lovelace",
      view_index: 0,
      dashboard_title: "Home",
      view_title: "Rolluiken",
      card_type: "custom:enhanced-shutter-card",
      location: "views[0].cards[0].entity",
      entity_id: "cover.physical",
      edit: "/lovelace/home?edit=1",
    }]
  );
  assert.equal(result.total, 1);
  assert.equal(result.items.dashboards.length, 1);
  assert.equal(result.items.dashboards[0].entity_id, "dash:lovelace:0:views[0].cards[0].entity");
});


function createLogbookPanel(events) {
  const panel = Object.create(SdmPanel.prototype);
  panel._lang = "nl";
  panel._data = { sdm_log_events: events };
  panel._logFilters = {
    type: "all",
    severity: "all",
    device: "",
    from: "",
    to: "",
  };
  panel._expanded = new Set();
  panel.t = (key) => key;
  panel.icon = (name) => `<icon name="${name}"></icon>`;
  panel._yamlMigrationBlock = () => "<yaml-proposals></yaml-proposals>";
  panel._migrationRecoveryBlock = () => "<migration-history></migration-history>";
  return panel;
}

test("Logboekfilters combineren type, ernst, apparaat en datum", () => {
  const panel = createLogbookPanel([
    {
      id: "event-warning",
      created_at: "2026-11-16T10:00:00Z",
      event_type: "migration",
      severity: "warning",
      title: "Migratie geblokkeerd",
      message: "Controle vereist",
      logical_device_name: "Keuken rolluik",
    },
    {
      id: "event-info",
      created_at: "2026-11-15T10:00:00Z",
      event_type: "system",
      severity: "info",
      title: "SDM gestart",
      message: "Integratie geladen",
    },
  ]);
  panel._logFilters = {
    type: "migration",
    severity: "warning",
    device: "keuken",
    from: "2026-11-16",
    to: "2026-11-16",
  };

  const html = panel._viewLogbook();
  assert.match(html, /Migratie geblokkeerd/);
  assert.doesNotMatch(html, /SDM gestart/);
  assert.match(html, /1 \/ 2/);
});

test("Logboekgebeurtenis toont details alleen na uitklappen", () => {
  const panel = createLogbookPanel([
    {
      id: "event-detail",
      created_at: "2026-11-16T10:00:00Z",
      event_type: "system",
      severity: "error",
      title: "Fysieke bron ontbreekt",
      message: "De primaire bron is niet beschikbaar.",
      logical_device_name: "Keuken rolluik",
      reference: "source_missing",
    },
  ]);

  const collapsed = panel._viewLogbook();
  assert.doesNotMatch(collapsed, /De primaire bron is niet beschikbaar/);
  panel._expanded.add("log:event-detail");
  const expanded = panel._viewLogbook();
  assert.match(expanded, /De primaire bron is niet beschikbaar/);
  assert.match(expanded, /source_missing/);
  assert.match(expanded, /event-detail/);
});

test("ignored physical entity source is visibly marked and can be restored", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._data = { zigbee: { mqtt_available: true, bridge_state: "online" } };
  panel._activeSource = () => null;
  panel._isUp = () => false;
  panel._state = () => null;
  panel._format = () => "";
  panel.t = (key) => ({
    zigbee_ignored: "Wordt overgeslagen bij migratie",
    zigbee_restore: "Niet meer negeren",
    primary: "Hoofdbron",
    missing: "Ontbreekt",
  }[key] || key);

  const html = panel._sourceRows({
    sources: [{
      kind: "entity",
      id: "switch.physical_lamp",
      name: "Lamp bureau",
      role: "primary",
      device_id: "physical-device-1",
      ignored: true,
    }],
  });

  assert.match(html, /class="chip warn">Wordt overgeslagen bij migratie</);
  assert.match(html, /data-action="device-ignore"/);
  assert.match(html, /data-ignored="false"/);
  assert.match(html, /Niet meer negeren/);
});

test("ignored Zigbee source is visibly marked and can be restored", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._data = { zigbee: { mqtt_available: true, bridge_state: "online" } };
  panel._activeSource = () => null;
  panel.t = (key) => ({
    zigbee_ignored: "Wordt overgeslagen bij migratie",
    zigbee_restore: "Niet meer negeren",
    primary: "Hoofdbron",
    online: "online",
  }[key] || key);

  const html = panel._sourceRows({
    sources: [{
      kind: "zigbee",
      id: "Knop hal",
      name: "Knop hal",
      role: "primary",
      device_id: "zigbee-device-1",
      ignored: true,
      exists: true,
      state: "online",
    }],
  });

  assert.match(html, /class="chip warn">Wordt overgeslagen bij migratie</);
  assert.match(html, /data-action="device-ignore"/);
  assert.match(html, /data-ignored="false"/);
  assert.match(html, /Niet meer negeren/);
});



test("dashboard migration dialog renders blocked dashboards without undefined variables", () => {
  const panel = Object.create(SdmPanel.prototype);
  const host = { innerHTML: "" };
  panel._built = true;
  panel.shadowRoot = { getElementById: () => host };
  panel._dlg = {
    kind: "migration",
    logicalId: "logical-cover",
    name: "Testrolluik",
    loading: false,
    busy: false,
    skipDynamicIds: new Set(),
    plan: {
      status: "review_required",
      ready: 1,
      blocked: 0,
      scan_complete: true,
      scan_errors: 0,
      unresolved_dynamic_references: 0,
      dynamic_references: [],
      dashboard_scan_status: "complete",
      dashboard_blocked: 1,
      dashboard_references: [{
        dashboard: "home",
        dashboard_title: "Home",
        view_title: "Rolluiken",
        card_type: "tile",
        location: "views[0].cards[0].entity",
        entity_id: "cover.physical",
        target_entity_id: "cover.sdm_rolluik",
      }],
    },
  };
  panel.t = (key, values = {}) => key === "mig_device_title" ? values.name : key;
  panel.icon = () => "";

  assert.doesNotThrow(() => panel._renderDialog());
  assert.match(host.innerHTML, /mig_device_dashboard_blocked/);
  assert.match(host.innerHTML, /0 veilige dashboardverwijzing\(en\) worden meegenomen/);
});


test("dashboard migration dialog includes every safe reference without selection controls", () => {
  const panel = Object.create(SdmPanel.prototype);
  const host = { innerHTML: "" };
  panel._built = true;
  panel._lang = "nl";
  panel.shadowRoot = { getElementById: () => host };
  panel._dlg = {
    kind: "migration",
    logicalId: "logical-cover",
    name: "Testrolluik",
    loading: false,
    busy: false,
    skipDynamicIds: new Set(),
    selectedYamlIds: new Set(),
    selectedDashboardIds: new Set(["dashboard-ref-1"]),
    plan: {
      status: "ready_for_review",
      ready: 2,
      blocked: 0,
      scan_complete: true,
      group_scan_complete: true,
      scan_errors: 0,
      unresolved_dynamic_references: 0,
      dynamic_references: [],
      dashboard_scan_status: "complete",
      dashboard_blocked: 0,
      dashboard_references: [
        {
          item_id: "dashboard-ref-1",
          status: "ready",
          dashboard_title: "Home",
          view_title: "Rolluiken",
          card_type: "tile",
          location: "views[0].cards[0].entity",
          entity_id: "cover.physical",
          target_entity_id: "cover.sdm_rolluik",
        },
        {
          item_id: "dashboard-ref-2",
          status: "ready",
          dashboard_title: "Home",
          view_title: "Rolluiken",
          card_type: "tile",
          location: "views[0].cards[1].entity",
          entity_id: "cover.physical",
          target_entity_id: "cover.sdm_rolluik",
        },
        {
          // Duplicate or missing UI selection IDs must not collapse reference counts.
          item_id: "dashboard-ref-1",
          status: "ready",
          dashboard_title: "Home",
          view_title: "Rolluiken",
          card_type: "tile",
          location: "views[0].cards[2].entity",
          entity_id: "cover.physical",
          target_entity_id: "cover.sdm_rolluik",
        },
        {
          item_id: "dashboard-ref-1",
          status: "ready",
          dashboard_title: "Home",
          view_title: "Rolluiken",
          card_type: "tile",
          location: "views[0].cards[3].entity",
          entity_id: "cover.physical",
          target_entity_id: "cover.sdm_rolluik",
        },
      ],
      group_migration: { items: [] },
    },
  };
  panel.t = (key, values = {}) => key === "mig_device_title" ? values.name : key;
  panel.icon = () => "";

  panel._renderDialog();

  assert.doesNotMatch(host.innerHTML, /data-dashboard-reference-select/);
  assert.equal((host.innerHTML.match(/Included in migration|Wordt gemigreerd/g) || []).length, 4);
  assert.match(host.innerHTML, /4 veilige dashboardverwijzing\(en\) worden meegenomen/);
});


test("group migration dialog includes every safe member without selection controls", () => {
  const panel = Object.create(SdmPanel.prototype);
  const host = { innerHTML: "" };
  panel._built = true;
  panel._lang = "nl";
  panel.shadowRoot = { getElementById: () => host };
  panel._dlg = {
    kind: "migration",
    logicalId: "logical-cover",
    name: "Testrolluik",
    loading: false,
    busy: false,
    skipDynamicIds: new Set(),
    selectedYamlIds: new Set(),
    selectedDashboardIds: new Set(),
    selectedGroupIds: new Set(["group-ref-1"]),
    plan: {
      status: "ready_for_review",
      ready: 1,
      blocked: 0,
      scan_complete: true,
      group_scan_complete: true,
      scan_errors: 0,
      unresolved_dynamic_references: 0,
      dynamic_references: [],
      dashboard_scan_status: "complete",
      dashboard_blocked: 0,
      dashboard_references: [],
      group_ready: 1,
      group_migration: {
        items: [{
          status: "ready",
          name: "Rolluiken groep",
          config_entry_id: "group-entry",
          member_count: 2,
          source_entity_ids: ["cover.physical_1", "cover.physical_2"],
          target_entity_ids: ["cover.sdm_1", "cover.sdm_2"],
          member_references: [
            {
              item_id: "group-ref-1",
              status: "ready",
              member_index: 0,
              original_member_entity_id: "cover.physical_1",
              target_entity_id: "cover.sdm_1",
            },
            {
              item_id: "group-ref-2",
              status: "ready",
              member_index: 1,
              original_member_entity_id: "cover.physical_2",
              target_entity_id: "cover.sdm_2",
            },
          ],
        }],
      },
    },
  };
  panel.t = (key) => key;
  panel.icon = () => "";

  panel._renderDialog();

  assert.doesNotMatch(host.innerHTML, /data-group-reference-select/);
  assert.match(host.innerHTML, /options\.entities\[0\]/);
  assert.match(host.innerHTML, /options\.entities\[1\]/);
  assert.match(host.innerHTML, /2 veilige groepsverwijzing\(en\) worden meegenomen/);
  assert.equal((host.innerHTML.match(/Included in migration|Wordt gemigreerd/g) || []).length, 2);
});


test("per-device migration is disabled while legacy device references remain unresolved", () => {
  const panel = Object.create(SdmPanel.prototype);
  const host = { innerHTML: "" };
  panel._built = true;
  panel.shadowRoot = { getElementById: () => host };
  panel._dlg = {
    kind: "migration",
    logicalId: "logical-cover",
    name: "Testrolluik",
    loading: false,
    busy: false,
    skipDynamicIds: new Set(),
    plan: {
      status: "review_required",
      ready: 1,
      blocked: 0,
      scan_complete: true,
      group_scan_complete: true,
      scan_errors: 0,
      unresolved_dynamic_references: 0,
      legacy_device_references_pending: 1,
      legacy_device_references: [{
        reference_id: "legacy-reference",
        ignored: false,
        path: "automations.yaml",
        line: 22,
        field: "device_id",
        device_id: "old-device-id",
        sdm_matches: [{ logical_device_id: "logical-cover" }],
        runtime_usage: { automations: { entity_ids: ["automation.old"] } },
      }],
      dynamic_references: [],
      dashboard_scan_status: "complete",
      dashboard_blocked: 0,
      dashboard_references: [],
      group_migration: { items: [] },
    },
  };
  panel._hass = { states: {} };
  panel.t = (key, values = {}) => key === "mig_device_title"
    ? values.name
    : key === "legacy_device_pending"
      ? `${values.n} legacy references remain`
      : key;
  panel.icon = () => "";

  panel._renderDialog();

  assert.match(host.innerHTML, /1 legacy references remain/);
  assert.match(host.innerHTML, /data-action="migration-device-apply"\s+disabled/);
});


test("capability review offers an explicit add flow for newly discovered entities", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._lang = "en";
  panel.t = (key) => key;
  const html = panel._capabilityReconciliationBlock({
    id: "logical-cover",
    capability_reconciliation: {
      status: "changed",
      pending: true,
      added_capabilities: ["cover_tilt", "power"],
      removed_capabilities: [],
      suggested_entities: [{
        entity_id: "sensor.new_power",
        name: "New power",
        domain: "sensor",
        enabled: true,
      }],
    },
  });
  assert.match(html, /data-action="capability-add"/);
  assert.match(html, /data-source-entity="sensor.new_power"/);
  assert.match(html, /data-review-token=/);
  assert.match(html, /capability_ack/);
});


test("genegeerd logisch apparaat wordt niet gekoppeld aan gedeelde openstaande verwijzing", () => {
  const ignored = createDevice("ignored", true);
  const active = createDevice("active", false);

  const result = calculateMigration([ignored, active]);
  const sharedAutomation = result.todo.find(
    (item) => item.item.entity_id === "automation.verlichting",
  );

  assert.ok(sharedAutomation);
  assert.equal(sharedAutomation.devices.has("ignored"), false);
  assert.equal(sharedAutomation.devices.has("active"), true);
  assert.equal(result.perDevice[0].source, 0);
  assert.equal(result.perDevice[1].source, 2);
  assert.equal(result.viaSource, 2);
  assert.equal(result.total, 2);
});

test("migration page does not duplicate recovery history from the recovery tab", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._lang = "nl";
  panel._expanded = new Set();
  panel.t = (key) => key;
  panel.icon = () => "";
  panel.typeLabel = (value) => value;
  panel._migration = () => ({
    todo: [],
    pct: null,
    viaSdm: 0,
    viaSource: 0,
    total: 0,
    perDevice: [],
  });
  panel._migrationRecoveryBlock = () => "<migration-history></migration-history>";
  panel._data = {
    dashboards: { scanned: [], skipped: [] },
    migration_recovery: [{
      id: "verified-id",
      status: "verified",
      created_at: "2026-11-18T08:00:00Z",
      scope: ["automations.yaml"],
      backup_count: 1,
    }],
  };

  const html = panel._viewMigration();
  assert.doesNotMatch(html, /migration-history/);
  assert.doesNotMatch(html, /mig_recovery_title/);
});

test("group overview keeps active and stale exclusions visible and reversible", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._lang = "nl";
  panel.t = (key) => key;
  panel._data = {
    ui_group_helpers: {
      items: [
        {
          name: "Keukenverlichting",
          config_entry_id: "active-group",
          group_type: "light",
          entity_ids: ["light.sdm_keuken"],
          member_count: 3,
          excluded: true,
          exclusion_reason: "user_excluded",
          compatibility: { status: "compatible" },
        },
        {
          name: "Garageverlichting",
          config_entry_id: "included-group",
          group_type: "light",
          entity_ids: ["light.sdm_garage"],
          member_count: 2,
          excluded: false,
          compatibility: { status: "compatible" },
        },
      ],
      excluded_items: [{
        name: "Verwijderde groep",
        config_entry_id: "stale-group",
        entity_id: "light.oude_groep",
        group_type: "light",
        reason: "user_excluded",
        stale: true,
      }],
      excluded_count: 2,
    },
  };

  const html = panel._viewGroups();
  assert.match(html, /Keukenverlichting/);
  assert.match(html, /active-group/);
  assert.match(html, /light\.sdm_keuken/);
  assert.match(html, /data-group-entry-id="active-group" data-excluded="false"/);
  assert.match(html, /Garageverlichting/);
  assert.match(html, /data-group-entry-id="included-group" data-excluded="true"/);
  assert.match(html, /Verwijderde groep/);
  assert.match(html, /stale-group/);
  assert.match(html, /data-group-entry-id="stale-group" data-excluded="false"/);
});

test("rapid duplicate rollback clicks send only one request", async () => {
  const panel = Object.create(SdmPanel.prototype);
  panel.t = (key) => key;
  panel._data = {
    api_contract_version: 1,
    migration_recovery: [{
      id: "verified-id",
      status: "verified",
      rollback_verification: { mode: "full" },
      scope: ["automations.yaml"],
      mappings: [],
    }],
  };
  panel._showToast = () => {};
  panel._renderAll = () => {};
  panel._refreshRecoveryHistory = async () => panel._data.migration_recovery;
  panel._askRollbackChoice = async () => true;
  panel._askRecoveryArtifactsChoice = async () => true;

  let resolveRequest;
  let signalCallStarted;
  const callStarted = new Promise((resolve) => { signalCallStarted = resolve; });
  let rollbackCalls = 0;
  panel._hass = {
    callWS: async (message) => {
      assert.equal(message.transaction_id, "verified-id");
      if (message.type === "smart_device_manager/yaml_migration_rollback_missing_components_preview") {
        return { success: true, missing_components: [], can_skip: false };
      }
      assert.equal(message.type, "smart_device_manager/yaml_migration_rollback");
      rollbackCalls += 1;
      signalCallStarted();
      return new Promise((resolve) => { resolveRequest = resolve; });
    },
  };

  const first = panel._rollbackYamlMigration("verified-id");
  // The in-progress lock must be set synchronously, even though recovery
  // history refresh is asynchronous and the WebSocket call has not started.
  assert.equal(panel._rollbackInProgress.has("verified-id"), true);
  const second = panel._rollbackYamlMigration("verified-id");
  assert.equal(rollbackCalls, 0);
  await callStarted;
  assert.equal(rollbackCalls, 1);

  resolveRequest({ success: true, status: "rolled_back", rollback_verification: {} });
  await Promise.all([first, second]);
  assert.equal(rollbackCalls, 1);
  assert.equal(panel._rollbackInProgress.has("verified-id"), false);
});

test("rollback reports success when the WebSocket confirmation is lost after durable completion", async () => {
  const panel = Object.create(SdmPanel.prototype);
  const toasts = [];
  panel.t = (key) => key;
  panel._showToast = (message) => toasts.push(message);
  panel._data = {
    api_contract_version: 1,
    migration_recovery: [{
      id: "tx-rollback",
      status: "verified",
      rollback_verification: { mode: "full" },
      scope: ["automations.yaml"],
      mappings: [],
    }],
  };
  panel._renderAll = () => {};
  const refreshes = [];
  panel._load = async (...args) => refreshes.push(args);
  panel._refreshRecoveryHistory = async () => {
    panel._data.migration_recovery[0].status = "rolled_back";
    panel._data.migration_recovery[0].rollback_verification = {
      mode: "full", success: true, partial: false,
    };
    return panel._data.migration_recovery;
  };
  panel._askRollbackChoice = async () => true;
  panel._askRecoveryArtifactsChoice = async () => true;
  panel._hass = {
    callWS: async (message) => {
      if (message.type === "smart_device_manager/yaml_migration_rollback_missing_components_preview") {
        return { success: true, missing_components: [], can_skip: false };
      }
      assert.equal(message.type, "smart_device_manager/yaml_migration_rollback");
      throw new Error("websocket confirmation lost");
    },
  };

  await panel._rollbackYamlMigration("tx-rollback");
  assert.deepEqual(toasts, ["mig_rollback_success"]);
  assert.deepEqual(refreshes, [[true, true]]);
  assert.equal(panel._rollbackInProgress.has("tx-rollback"), false);
});

test("successful rollback retry refreshes migration discovery after restoring groups", async () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._rollbackInProgress = new Set();
  panel._data = {
    api_contract_version: 1,
    migration_recovery: [{
      id: "group-rollback",
      status: "verified",
      rollback_verification: { mode: "full" },
      scope: [],
      mappings: [],
    }],
  };
  panel.t = (key) => key;
  panel._renderAll = () => {};
  panel._showToast = () => {};
  panel._refreshRecoveryHistory = async () => panel._data.migration_recovery;
  panel._askRollbackChoice = async () => true;
  panel._askRecoveryArtifactsChoice = async () => true;
  const refreshes = [];
  panel._load = async (...args) => refreshes.push(args);
  panel._hass = {
    callWS: async (message) => {
      assert.equal(message.transaction_id, "group-rollback");
      if (message.type === "smart_device_manager/yaml_migration_rollback_missing_components_preview") {
        return { success: true, missing_components: [], can_skip: false };
      }
      assert.equal(message.type, "smart_device_manager/yaml_migration_rollback");
      return {
        success: true, status: "rolled_back",
        rollback_verification: { success: true, partial: false },
      };
    },
  };

  await panel._rollbackYamlMigration("group-rollback");

  assert.deepEqual(refreshes, [[true, true]]);
  assert.equal(panel._rollbackInProgress.has("group-rollback"), false);
});

test("rollback preview maps SDM entities back to their original entities", () => {
  assert.match(source, /item\.sdm_entity_id} → \$\{item\.original_entity_id/);
  assert.doesNotMatch(source, /item\.original_entity_id} → \$\{item\.sdm_entity_id/);
});

test("overview requests are serialized and the queued refresh supplies the final data", async () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._data = null;
  panel._error = false;
  panel._loading = false;
  panel.t = (key) => key;
  panel.shadowRoot = { getElementById: () => ({ textContent: "" }) };
  let renders = 0;
  panel._renderAll = () => { renders += 1; };

  const pending = [];
  panel._hass = {
    callWS: (message) => {
      assert.equal(message.type, "smart_device_manager/overview");
      return new Promise((resolve, reject) => pending.push({ resolve, reject }));
    },
  };

  const firstRequest = panel._load(false);
  const queuedRefresh = panel._load(true);
  assert.equal(pending.length, 1);
  assert.equal(panel._loadQueued, true);

  pending[0].resolve({ version: "first", logical_devices: [] });
  await firstRequest;
  assert.equal(pending.length, 2, "the queued refresh starts after the first request");
  assert.equal(panel._data.version, "first");

  pending[1].resolve({ version: "newer", logical_devices: [] });
  await new Promise((resolve) => setImmediate(resolve));
  await queuedRefresh;
  assert.equal(panel._data.version, "newer");
  assert.equal(panel._loading, false);
  assert.equal(panel._loadInFlight, false);
  // Initial loading render, first response render, then queued refresh response render.
  assert.equal(renders, 3);
});


test("rapid duplicate replacement requests send only one preview and one apply", async () => {
  const panel = Object.create(SdmPanel.prototype);
  panel.t = (key) => key;
  panel._showToast = () => {};
  panel._load = async () => {};
  panel._load = async () => {};
  sandbox.window = { confirm: () => true, setTimeout: global.setTimeout, clearTimeout: global.clearTimeout };

  let resolvePreview;
  let resolveApply;
  let calls = 0;
  panel._hass = {
    callWS: async (message) => {
      calls += 1;
      if (message.type === "smart_device_manager/replacement_preview") {
        assert.equal(message.logical_id, "logical-1");
        assert.equal(message.source_role, "primary");
        assert.equal(message.source_entity, "light.old");
        assert.equal(message.candidate_entity, "light.new");
        return new Promise((resolve) => { resolvePreview = resolve; });
      }
      assert.equal(message.type, "smart_device_manager/replacement_apply");
      assert.equal(message.logical_id, "logical-1");
      assert.equal(message.source_role, "primary");
      assert.equal(message.source_entity, "light.old");
      assert.equal(message.candidate_entity, "light.new");
      assert.deepEqual(message.missing_capability_ids, []);
      return new Promise((resolve) => { resolveApply = resolve; });
    },
  };

  const first = panel._applyReplacement("logical-1", "primary", "light.old", "light.new");
  assert.equal(calls, 1);
  const second = panel._applyReplacement("logical-1", "primary", "light.old", "light.new");
  assert.equal(calls, 1);

  resolvePreview({ missing_capabilities: [], missing_capability_ids: [] });
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(calls, 2);

  resolveApply({ success: true, updated_capabilities: [] });
  await Promise.all([first, second]);
  assert.equal(calls, 2);
  assert.equal(panel._replacementInProgress.size, 0);
});

test("rapid duplicate capability acknowledgements send only one request", async () => {
  const panel = Object.create(SdmPanel.prototype);
  panel.t = (key) => key;
  panel._showToast = () => {};
  panel._load = async () => {};

  let resolveRequest;
  let calls = 0;
  panel._hass = {
    callWS: async (message) => {
      calls += 1;
      assert.equal(message.type, "smart_device_manager/capability_acknowledge");
      assert.equal(message.logical_id, "logical-1");
      assert.equal(message.review_token, "review-1");
      return new Promise((resolve) => { resolveRequest = resolve; });
    },
  };

  const first = panel._acknowledgeCapabilityChanges("logical-1", "review-1");
  assert.equal(calls, 1);
  const second = panel._acknowledgeCapabilityChanges("logical-1", "review-1");
  assert.equal(calls, 1);

  resolveRequest({ success: true });
  await Promise.all([first, second]);
  assert.equal(calls, 1);
  assert.equal(panel._capabilityAckInProgress.size, 0);
});


test("sluiten of Escape laat een lopende migratiedialoog open", () => {
  const panel = Object.create(SdmPanel.prototype);
  const dialog = { kind: "migration", busy: true };
  panel._dlg = dialog;
  panel.t = (key) => key;
  panel._showToast = () => {};
  panel._renderDialog = () => {};
  panel._closeDialog();
  assert.equal(panel._dlg, dialog);
});


test("Escape of sluiten annuleert de rollbackkeuze zonder herstelactie", async () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._dlg = null;
  panel._rollbackChoiceResolver = null;
  panel._renderDialog = () => {};

  const choice = panel._askRollbackChoice();
  assert.equal(panel._dlg.kind, "rollback-choice");

  panel._closeDialog();

  assert.equal(await choice, null);
  assert.equal(panel._dlg, null);
  assert.equal(panel._rollbackChoiceResolver, null);
});


test("source migration opens a capability-only preview", async () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._data = { logical_devices: [{ id: "cover-position", name: "Rolluik positie" }] };
  panel._renderDialog = () => {};
  let request;
  panel._hass = {
    callWS: async (message) => {
      request = message;
      return { status: "ready_for_review", ready: 1, blocked: 0 };
    },
  };

  await panel._openDeviceMigration("cover-position", true);

  assert.equal(request.type, "smart_device_manager/yaml_migration_preview_device");
  assert.equal(request.logical_id, "cover-position");
  assert.equal(request.capability_only, true);
  assert.equal(panel._dlg.capabilityOnly, true);
  assert.equal(panel._dlg.name, "Rolluik positie");
});


test("successful device migration forces a fresh discovery refresh", async () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._dlg = {
    kind: "migration",
    busy: false,
    logicalId: "logical-group",
    skipDynamicIds: [],
    selectedYamlIds: new Set(["yaml-ref-1"]),
    selectedDashboardIds: new Set(["dashboard-ref-1"]),
    selectedGroupIds: new Set(["group-ref-1"]),
    plan: {
      status: "ready_for_review",
      blocked: 0,
      legacy_device_references: [],
      legacy_device_references_pending: 0,
      scan_complete: true,
      group_scan_complete: true,
      scan_errors: 0,
      ready: 1,
      items: [{ item_id: "yaml-ref-1", status: "ready" }],
      dashboard_references: [{ item_id: "dashboard-ref-1", status: "ready" }],
      dashboard_scan_status: "complete",
      dashboard_blocked: 0,
      unresolved_dynamic_references: 0,
      group_reference_ready: 1,
      group_migration: {
        items: [{
          status: "ready",
          member_references: [{ item_id: "group-ref-1", status: "ready" }],
        }],
      },
    },
  };
  panel.t = (key) => key;
  panel._renderDialog = () => {};
  panel._showToast = () => {};
  panel._hass = {
    callWS: async (message) => {
      assert.equal(message.type, "smart_device_manager/yaml_migration_apply_device");
      assert.equal(message.logical_id, "logical-group");
      assert.equal(Object.hasOwn(message, "selected_yaml_reference_ids"), false);
      assert.equal(Object.hasOwn(message, "selected_dashboard_reference_ids"), false);
      assert.equal(Object.hasOwn(message, "selected_group_reference_ids"), false);
      assert.equal(Object.hasOwn(message, "skip_dynamic_reference_ids"), false);
      return { success: true, status: "verified" };
    },
  };
  const refreshes = [];
  panel._load = async (...args) => refreshes.push(args);

  await panel._applyDeviceMigration();

  assert.deepEqual(refreshes, [[true, true]]);
  assert.equal(panel._dlg, null);
});

test("migratie toont pas succes na een geverifieerde backendtransactie", () => {
  assert.match(source, /result\?\.success !== true \|\| result\.status !== "verified"/);
  assert.match(source, /mig_device_success/);
});


test("lopende apparaatmigratie kan niet worden gesloten alsof annuleren de backend stopt", () => {
  assert.match(source, /dlg\?\.kind === "migration" && dlg\.busy/);
  assert.match(source, /data-action="dlg-cancel" \$\{dlg\.busy \? "disabled" : ""\}/);
  assert.doesNotMatch(source, /migration-device-check/);
  assert.doesNotMatch(source, /async _checkDeviceMigrationStatus\(\)/);
});

test("annuleren van een migratiedialoog laat een latere response geen nieuw dialoog sluiten", () => {
  assert.match(source, /if \(this\._dlg === dlg\) \{/);
  assert.match(source, /if \(this\._dlg !== dlg\) return;/);
});


test("opening the logbook requests and loads logbook data", async () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._tab = "logbook";
  panel._data = null;
  panel._error = false;
  panel._loading = false;
  panel._loadInFlight = false;
  panel._loadQueued = false;
  panel._loadQueuedForceRefresh = false;
  panel._migrationBadgeLoaded = false;
  panel._migrationBadgeCount = 0;
  panel._migration = () => ({ todo: [] });
  panel._renderAll = () => {};
  panel.t = (key) => key;
  panel.shadowRoot = { getElementById: () => ({ textContent: "" }) };
  let request;
  panel._hass = {
    callWS: async (message) => {
      request = message;
      return {
        version: "test",
        discovery_loaded: true,
        logical_details_loaded: true,
        logbook_loaded: true,
        logical_devices: [],
        zigbee_devices: [],
        sdm_log_events: [{ id: "new-event", title: "Nieuwe gebeurtenis" }],
        migration_recovery: [{ id: "transaction-1", status: "verified" }],
      };
    },
  };

  await panel._load(true);

  assert.equal(request.type, "smart_device_manager/overview");
  assert.equal(request.include_discovery, false);
  assert.equal(request.include_logical_details, false);
  assert.equal(request.include_logbook, true);
  assert.equal(panel._data.sdm_log_events[0].id, "new-event");
  assert.equal(panel._data.migration_recovery[0].id, "transaction-1");
  assert.equal(panel._migrationBadgeLoaded, true);
  assert.equal(panel._logbookError, false);
});

test("failed logbook refresh keeps last known data and discovery badge", async () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._tab = "logbook";
  panel._data = {
    version: "test",
    logbook_loaded: true,
    sdm_log_events: [{ id: "last-good-event" }],
    migration_recovery: [{ id: "last-good-transaction" }],
  };
  panel._renderAll = () => {};
  panel._loading = false;
  panel._loadInFlight = false;
  panel._loadQueued = false;
  panel._loadQueuedForceRefresh = false;
  panel._migrationBadgeLoaded = true;
  panel.shadowRoot = { getElementById: () => ({ textContent: "" }) };
  panel._hass = { callWS: async () => { throw new Error("temporary websocket failure"); } };

  await panel._load(true);

  assert.equal(panel._data.sdm_log_events[0].id, "last-good-event");
  assert.equal(panel._data.migration_recovery[0].id, "last-good-transaction");
  assert.equal(panel._logbookError, true);
  assert.equal(panel._migrationBadgeLoaded, true);
});

test("complete refresh requests are coalesced and fetch again after completion", async () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._tab = "logbook";
  panel._data = null;
  panel._renderAll = () => {};
  panel._loading = false;
  panel._loadInFlight = false;
  panel._loadQueued = false;
  panel._loadQueuedForceRefresh = false;
  panel._migrationBadgeLoaded = false;
  panel._migrationBadgeCount = 0;
  panel._migration = () => ({ todo: [] });
  panel.t = (key) => key;
  panel.shadowRoot = { getElementById: () => ({ textContent: "" }) };
  let resolveFirst;
  let calls = 0;
  panel._hass = {
    callWS: () => {
      calls += 1;
      if (calls === 1) return new Promise((resolve) => { resolveFirst = resolve; });
      return Promise.resolve({
        version: "test",
        discovery_loaded: true,
        logical_details_loaded: true,
        logbook_loaded: true,
        logical_devices: [],
        zigbee_devices: [],
        sdm_log_events: [{ id: "latest" }],
        migration_recovery: [],
      });
    },
  };

  const first = panel._load(true);
  const queued = panel._load(true);
  assert.equal(calls, 1);
  resolveFirst({
    version: "test",
    discovery_loaded: true,
    logical_details_loaded: true,
    logbook_loaded: true,
    logical_devices: [],
    zigbee_devices: [],
    sdm_log_events: [],
    migration_recovery: [],
  });
  await Promise.all([first, queued]);
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(calls, 2);
  assert.equal(panel._data.sdm_log_events[0].id, "latest");
});

test("opening logbook uses the already loaded complete snapshot", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._tab = "overview";
  panel._data = { logbook_loaded: true, logical_devices: [], zigbee_devices: [] };
  let calls = 0;
  panel._hass = { callWS: async () => { calls += 1; } };
  panel._renderAll = () => {};
  panel._saveTab = () => {};
  panel._onClick({
    target: {
      closest: () => ({ dataset: { action: "tab", value: "logbook" } }),
    },
  });

  assert.equal(calls, 0);
  assert.equal(panel._tab, "logbook");
});



test("logical view enables whole-device migration on a singleton function card", () => {
  const panel = Object.create(SdmPanel.prototype);
  const device = {
    id: "logical-one",
    name: "Enkele functie",
    type: "sensor",
    entity_id: "sensor.sdm_enkele_functie",
    sources: [{ kind: "entity", id: "sensor.fysiek", ignored: false }],
  };
  let receivedOptions;
  panel._data = { logical_devices: [device], migration_recovery: [] };
  panel._filter = { logical: "all" };
  panel._search = { logical: "" };
  panel._expanded = new Set();
  panel._replacementBlock = () => "";
  panel.typeLabel = () => "Sensor";
  panel._deviceCard = (_device, options) => {
    receivedOptions = options;
    return "singleton-card";
  };
  panel.t = (key) => key;
  panel.icon = () => "";

  const html = panel._viewLogical();

  assert.match(html, /singleton-card/);
  assert.equal(receivedOptions?.showDeviceMigration, true);
});

test("single-function logical device keeps both source and whole-device migration actions", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._lang = "nl";
  panel._data = { migration_recovery: [] };
  panel._deviceStatus = () => ({ cls: "ok", text: "OK" });
  panel._format = () => "aan";
  panel._state = () => ({ state: "on" });
  panel._isUp = () => true;
  panel.typeLabel = () => "Schakelaar";
  panel._sourceRows = () => "";
  panel._capabilityReconciliationBlock = () => "";
  panel._usageBlock = () => "";
  panel._canRetryRollback = () => false;
  panel.t = (key) => key;
  panel.icon = () => "";

  const device = {
    id: "logical-single",
    name: "Enkele sensor",
    type: "switch",
    entity_id: "switch.sdm_enkele_sensor",
    event_types: [],
    sources: [{ kind: "entity", id: "switch.fysieke_sensor", ignored: false }],
  };
  const html = panel._deviceCard(device, { showDeviceMigration: true });

  assert.match(html, /data-action="migration-source"/);
  assert.match(html, /data-action="migration-device"/);
  assert.match(html, /data-value="logical-single"/);
});

test("single-function device migration action is omitted for ignored sources", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._data = { migration_recovery: [] };
  panel._deviceStatus = () => ({ cls: "ok", text: "OK" });
  panel._format = () => "aan";
  panel._state = () => ({ state: "on" });
  panel._isUp = () => true;
  panel.typeLabel = () => "Schakelaar";
  panel._sourceRows = () => "";
  panel._capabilityReconciliationBlock = () => "";
  panel._usageBlock = () => "";
  panel._canRetryRollback = () => false;
  panel.t = (key) => key;
  panel.icon = () => "";

  const html = panel._deviceCard({
    id: "logical-ignored",
    name: "Genegeerde sensor",
    type: "switch",
    entity_id: "switch.sdm_genegeerd",
    event_types: [],
    sources: [{ kind: "entity", id: "switch.fysiek_genegeerd", ignored: true }],
  }, { showDeviceMigration: true });

  assert.doesNotMatch(html, /data-action="migration-device"/);
  assert.doesNotMatch(html, /data-action="migration-source"/);
});

test("general migration view omits unlinked Zigbee entities while retaining mixed references", () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._lang = "nl";
  panel._expanded = new Set();
  panel._data = {
    logical_devices: [{
      id: "logical-cover",
      name: "Test Cover 1",
      type: "cover",
      entity_id: "cover.sdm_rolluik_synthetic_device_1",
      sources: [{
        kind: "entity",
        id: "cover.rolluik_synthetic_device_1",
        ignored: false,
      }],
    }],
    dashboards: { scanned: [], skipped: [] },
    configuration_discovery: {
      yaml_entity_references: {
        device_references: [{
          device_id: "legacy-device-id",
          path: "automations.yaml",
          line: 18,
          field: "automation[0].trigger[0].device_id",
          sdm_link_status: "linked_to_sdm_source",
          sdm_matches: [{
            logical_name: "Test Cover 1",
            source_entity_id: "cover.rolluik_synthetic_device_1",
            logical_entity_id: "cover.sdm_rolluik_synthetic_device_1",
          }],
          runtime_usage: {
            automations: { status: "available", entity_ids: ["automation.legacy_device"] },
            scripts: { status: "available", entity_ids: [] },
          },
        }],
        zigbee_entity_references: [{
          entity_id: "cover.rolluik_synthetic_device_2",
          path: "automations.yaml",
          line: 22,
          zigbee_device_name: "rolluik_synthetic_device_2",
          sdm_link_status: "zigbee_device_not_linked",
          runtime_usage: {
            automations: { status: "available", entity_ids: ["automation.openen_rolluiken"] },
            scripts: { status: "available", entity_ids: [] },
          },
        }],
        references: [
          {
            entity_id: "cover.rolluik_synthetic_device_1",
            runtime_usage: {
              automations: { status: "available", entity_ids: ["automation.openen_rolluiken"] },
              scripts: { status: "available", entity_ids: [] },
            },
          },
          {
            entity_id: "cover.sdm_rolluik_synthetic_device_1",
            runtime_usage: {
              automations: { status: "available", entity_ids: ["automation.openen_rolluiken"] },
              scripts: { status: "available", entity_ids: [] },
            },
          },
        ],
      },
    },
  };
  panel._migration = () => ({
    todo: [],
    pct: 100,
    total: 1,
    viaSdm: 1,
    viaSource: 0,
    perDevice: [],
  });
  panel._migrationRecoveryBlock = () => "";
  panel._usageLists = () => [];
  panel._chips = () => "";
  panel.t = (key) => key;
  panel.icon = (name) => name;

  const html = panel._viewMigration();

  assert.doesNotMatch(html, /legacy_device_title/);
  assert.doesNotMatch(html, /mig_manual_review/);
  assert.doesNotMatch(html, /linked_to_sdm_source|legacy_device_linked/);
  assert.doesNotMatch(html, /automation\.legacy_device/);
  assert.doesNotMatch(html, /unlinked_zigbee_title|cover\.rolluik_synthetic_device_2|automations\.yaml:22/);
  assert.match(html, /mixed_refs_title/);
  assert.match(html, /automation\.openen_rolluiken/);
  assert.match(html, /cover\.sdm_rolluik_synthetic_device_1/);
  assert.match(html, /cover\.rolluik_synthetic_device_1/);
});


test("rollback completion watcher does not stop after a fixed five-minute window", () => {
  assert.match(source, /while \(this\.isConnected !== false && this\._rollbackWatchers\.has\(transactionId\)\)/);
  assert.doesNotMatch(source, /attempt < 100/);
  assert.match(source, /if \(this\.isConnected === false\) return/);
});


test("rollback watcher observes a completion after more than five simulated minutes", async () => {
  const originalSetTimeout = sandbox.setTimeout;
  const panel = Object.create(SdmPanel.prototype);
  panel._rollbackWatchers = new Set();
  panel.isConnected = true;
  panel.t = (key) => key;
  const toasts = [];
  panel._showToast = (message) => toasts.push(message);
  let polls = 0;
  panel._refreshRecoveryHistory = async () => {
    polls += 1;
    const running = polls <= 101;
    return [{
      id: "long-rollback",
      status: running ? "applying" : "rolled_back",
      rollback_in_progress: running,
      rollback_verification: running ? undefined : { success: true, partial: false },
    }];
  };
  sandbox.setTimeout = (callback) => {
    callback();
    return 0;
  };
  try {
    await panel._watchRollbackCompletion("long-rollback");
  } finally {
    sandbox.setTimeout = originalSetTimeout;
  }

  assert.equal(polls, 102);
  assert.deepEqual(toasts, ["mig_rollback_success"]);
  assert.equal(panel._rollbackWatchers.size, 0);
});


test("rollback watcher stops polling after the panel is disconnected", async () => {
  const originalSetTimeout = sandbox.setTimeout;
  const panel = Object.create(SdmPanel.prototype);
  panel._rollbackWatchers = new Set();
  panel.isConnected = true;
  panel.t = (key) => key;
  const toasts = [];
  panel._showToast = (message) => toasts.push(message);
  let polls = 0;
  panel._refreshRecoveryHistory = async () => {
    polls += 1;
    return [{
      id: "disconnected-rollback",
      status: "applying",
      rollback_in_progress: true,
    }];
  };
  sandbox.setTimeout = (callback) => {
    panel.isConnected = false;
    callback();
    return 0;
  };
  try {
    await panel._watchRollbackCompletion("disconnected-rollback");
  } finally {
    sandbox.setTimeout = originalSetTimeout;
  }

  assert.equal(polls, 0);
  assert.deepEqual(toasts, []);
  assert.equal(panel._rollbackWatchers.size, 0);
});



test("logisch verwijderen houdt de actielijst compact en de footer bereikbaar", () => {
  const panel = Object.create(SdmPanel.prototype);
  const host = { innerHTML: "" };
  panel._built = true;
  panel.shadowRoot = { getElementById: () => host };
  panel._dlg = {
    kind: "logical-delete-preview",
    parentId: "synthetic_device",
    scan: {
      scan_status: "complete",
      capability_count: 2,
      reference_count: 0,
      possible_references: [{
        entity_id: "cover.sdm_rolluik_synthetic_device_1",
        source: "dashboard",
        dashboard: "Dashboard Beta",
        view: "Rolluiken",
        location: "views[0].cards[0].name",
        reason: "dashboard_text_candidate_not_proof_of_executable_usage",
      }],
      references: [],
      migration_transactions: [
        ...Array.from({ length: 32 }, (_, index) => ({
          id: "history-" + index,
          logical_device_name: "Test Device 1",
          status: "rolled_back",
          backup_count: 5,
          rollback_verified: true,
        })),
        {
          id: "partial-legacy",
          logical_device_name: "Test Device 1",
          status: "rolled_back",
          backup_count: 5,
          rollback_verified: false,
          rollback_partial: true,
          rollback_available: true,
          rollback_failures: [{
            path: "automations.yaml",
            reason: "rollback_reference_conflict_changed",
          }],
        },
        ...Array.from({ length: 11 }, (_, index) => ({
          id: "older-partial-" + index,
          logical_device_name: "Test Device 1",
          status: "rolled_back",
          backup_count: 3,
          rollback_verified: false,
          rollback_partial: true,
          rollback_available: false,
        })),
      ],
    },
  };
  panel.t = (key) => key;
  panel._renderDialog();

  assert.match(host.innerHTML, /logical-delete-dialog/);
  assert.match(host.innerHTML, /logical-delete-content/);
  assert.match(host.innerHTML, /dlg-foot/);
  assert.match(host.innerHTML, /32 volledig teruggedraaide migraties/);
  assert.match(host.innerHTML, /<details class="migration-history">/);
  assert.match(host.innerHTML, /7 overige hersteltransacties/);
  assert.match(host.innerHTML, /<details class="migration-pending-history">/);
  assert.match(host.innerHTML, /partial-legacy/);
  assert.match(host.innerHTML, /resterend herstel proberen/);
  assert.match(host.innerHTML, /Dashboard Beta · Rolluiken · views\[0\]\.cards\[0\]\.name/);
  assert.match(host.innerHTML, /Tekstvermelding — geen bewijs van uitvoerbaar gebruik/);

  const contentEnd = host.innerHTML.indexOf("</div><div class=\"dlg-foot\">");
  const footerStart = host.innerHTML.indexOf('class="dlg-foot"');
  assert.ok(contentEnd >= 0 && footerStart > contentEnd);
  assert.match(source, /\.logical-delete-content\s*\{[^}]*overflow-y:\s*auto/s);
  assert.match(source, /\.logical-delete-dialog \.dlg-foot\s*\{[^}]*flex:\s*0 0 auto/s);
  assert.match(source, /max-height:\s*calc\(100dvh - 32px\)/);
});


test("rollback met success maar partial wordt niet als volledig geslaagd beschouwd", () => {
  const panel = Object.create(SdmPanel.prototype);
  assert.equal(panel._isFullyVerifiedRollback({ success: true, partial: true }), false);
  assert.equal(panel._isFullyVerifiedRollback({
    success: true, partial: false,
    file_results: [{ path: "automations.yaml", status: "partial" }],
  }), false);
  assert.equal(panel._isFullyVerifiedRollback({
    success: true, partial: false,
    file_results: [{ path: "automations.yaml", status: "restored" }],
  }), true);
  assert.equal(panel._canRetryRollback({
    status: "rolled_back",
    backup_count: 2,
    rollback_verification: { success: true, partial: true },
  }), true);
  assert.equal(panel._canRetryRollback({
    status: "rolled_back",
    backup_count: 2,
    rollback_verification: { success: true, partial: false },
  }), false);
});

test("recovery center action-needed count excludes successful migrations with rollback available", () => {
  const panel = Object.create(SdmPanel.prototype);
  const successfulMigration = { status: "verified", backup_count: 4 };
  const migrationStillRunning = { status: "applying", backup_count: 4 };
  const retryableRollback = {
    status: "rollback_pending",
    backup_count: 4,
    rollback_verification: { success: false, partial: true },
  };
  const partialRollback = {
    status: "rolled_back",
    backup_count: 4,
    rollback_verification: { success: true, partial: true },
  };
  const fullyRolledBack = {
    status: "rolled_back",
    backup_count: 4,
    rollback_terminal: true,
    rollback_verification: { success: true, partial: false },
  };

  assert.equal(panel._needsRecoveryAction(successfulMigration), false);
  assert.equal(panel._needsRecoveryAction(migrationStillRunning), false);
  assert.equal(panel._needsRecoveryAction(retryableRollback), true);
  assert.equal(panel._needsRecoveryAction(partialRollback), true);
  assert.equal(panel._needsRecoveryAction(fullyRolledBack), false);
  assert.equal(panel._needsRecoveryAction({
    ...retryableRollback,
    rollback_in_progress: true,
  }), false);
});

test("recovery retry is hidden after backups are deleted", () => {
  const panel = Object.create(SdmPanel.prototype);
  const completedAfterCleanup = {
    status: "rolled_back",
    backup_count: 0,
    recovery_artifacts_deleted: true,
    rollback_verification: { success: true, partial: true },
  };
  assert.equal(panel._isTerminalRollback(completedAfterCleanup), true);
  assert.equal(panel._canRetryRollback(completedAfterCleanup), false);
  assert.equal(panel._canRetryRollback({
    status: "rollback_pending",
    backup_count: 0,
    rollback_verification: { success: false, partial: true },
  }), false);
});

test("runtime verification failures prevent completed classification", () => {
  const panel = Object.create(SdmPanel.prototype);
  assert.equal(panel._isFullyVerifiedRollback({
    success: true,
    partial: false,
    dashboard_runtime_results: [{ status: "not_run" }],
  }), false);
  assert.equal(panel._isFullyVerifiedRollback({
    success: true,
    partial: false,
    automation_runtime_results: [{ status: "failed" }],
  }), false);
});


test("complete zero-reference full-device migration is allowed as a no-op", () => {
  assert.match(source, /mig_device_noop_confirm/);
  assert.match(source, /mig_device_noop_success/);
  assert.match(source, /\(dlg\.partialMigration && readyCount === 0\)/);
  assert.match(source, /plan\.status === "nothing_to_migrate"[\s\S]*selectedReadyCount === 0 && plan\.total === 0/);
  assert.match(source, /result\.no_op \? "mig_device_noop_success" : "mig_device_success"/);
});

test("pre-existing SDM-only references are preserved in a no-op migration", () => {
  assert.match(source, /dashboard_preexisting_sdm_reference_count/);
  assert.match(source, /const noOpMigration = !dlg\.partialMigration[\s\S]*selectedReadyCount === 0 && plan\.total === 0/);
  assert.match(source, /const preexistingOnlyMigration = !dlg\.partialMigration/);
  assert.match(source, /mig_preexisting_sdm_notice/);
});

test("zero-reference no-op status passes the click guard and calls the apply API", async () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._dlg = {
    kind: "migration",
    busy: false,
    logicalId: "logical-empty",
    plan: {
      status: "nothing_to_migrate",
      total: 0,
      ready: 0,
      blocked: 0,
      items: [],
      legacy_device_references: [],
      legacy_device_references_pending: 0,
      scan_complete: true,
      group_scan_complete: true,
      scan_errors: 0,
      dashboard_scan_status: "complete",
      dashboard_blocked: 0,
      unresolved_dynamic_references: 0,
      dynamic_references: [],
      group_reference_ready: 0,
      group_migration: { items: [] },
    },
  };
  panel.t = (key) => key;
  panel._renderDialog = () => {};
  const toasts = [];
  panel._showToast = (message) => toasts.push(message);
  const calls = [];
  panel._hass = {
    callWS: async (message) => {
      calls.push(message);
      return { success: true, status: "verified", no_op: true };
    },
  };
  const refreshes = [];
  panel._load = async (...args) => refreshes.push(args);

  await panel._applyDeviceMigration();

  assert.equal(calls.length, 1);
  assert.equal(calls[0].type, "smart_device_manager/yaml_migration_apply_device");
  assert.equal(calls[0].logical_id, "logical-empty");
  assert.deepEqual(toasts, ["mig_device_noop_success"]);
  assert.deepEqual(refreshes, [[true, true]]);
  assert.equal(panel._dlg, null);
});

test("zero-reference no-op status remains blocked when any required scan is incomplete", async () => {
  const panel = Object.create(SdmPanel.prototype);
  panel._dlg = {
    kind: "migration",
    busy: false,
    logicalId: "logical-incomplete",
    plan: {
      status: "nothing_to_migrate",
      total: 0,
      ready: 0,
      blocked: 0,
      items: [],
      legacy_device_references: [],
      legacy_device_references_pending: 0,
      scan_complete: true,
      group_scan_complete: false,
      scan_errors: 0,
      dashboard_scan_status: "complete",
      dashboard_blocked: 0,
      unresolved_dynamic_references: 0,
      dynamic_references: [],
      group_reference_ready: 0,
      group_migration: { items: [] },
    },
  };
  let calls = 0;
  panel._hass = { callWS: async () => { calls += 1; } };

  await panel._applyDeviceMigration();

  assert.equal(calls, 0);
  assert.equal(panel._dlg.busy, false);
});
