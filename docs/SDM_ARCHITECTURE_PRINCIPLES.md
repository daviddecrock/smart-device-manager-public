# SDM architecture principles: broad device and integration support

Status: foundational product and architecture requirement.

## Core principle

Smart Device Manager (SDM) must work with as many Home Assistant devices, entities, integrations, manufacturers, communication protocols, and configuration styles as Home Assistant can support reliably.

SDM is not a Zigbee-only manager. Zigbee2MQTT is one supported discovery and device-information source, not the boundary of the product. The stable logical-device abstraction is the central product capability.

This is a broad-compatibility goal, not a promise that every entity can be controlled or migrated. SDM must distinguish what Home Assistant exposes from what SDM can safely and correctly abstract.

## Design rules

1. **Home Assistant first.** Prefer public Home Assistant entity, device, config-entry, registry, service, state, and capability APIs. Use integration-specific adapters only when the public generic interfaces do not expose information or behavior SDM needs.
2. **Entity-domain neutral core.** Keep logical-device identity, source mapping, availability, diagnostics, and lifecycle independent from any one vendor, protocol, or integration. Put domain-specific behavior behind explicit capability handlers/adapters.
3. **Capability-driven behavior.** Do not infer support from a manufacturer, model name, protocol, or entity domain alone. Inspect the actual entity features, supported services/actions, attributes, and integration behavior. Preserve only capabilities that the source actually supports.
4. **Broad source coverage.** Consider entities and devices from Zigbee, Z-Wave, Matter, Wi-Fi, Bluetooth, MQTT, Modbus, ESPHome, vendor cloud integrations, and other Home Assistant integrations. These are candidate ecosystems, not a claim that every integration has already been tested or fully supported.
5. **Graceful partial support.** When an entity can be read but not safely controlled, expose only the safe supported behavior where the logical-device model permits it. If a capability cannot be represented faithfully, mark it unsupported or blocked with a clear reason; never silently degrade behavior.
6. **Stable abstraction.** Automations, scripts, scenes, and dashboards should reference SDM logical entities rather than physical source entities wherever the relevant capability is supported. Replacing a source should normally require changing the SDM mapping, not every consumer.
7. **No false equivalence.** Two entities are interchangeable only when their relevant capabilities and semantics are compatible. Matching domains or similar names are not sufficient. Validate units, device classes, state semantics, features, command parameters, and read/write behavior where relevant.
8. **One explicitly selected source; no automatic failover.** Each ordinary logical function has one configured physical source. If it becomes unavailable, the SDM entity becomes unavailable; it never silently takes over another entity. Replacing hardware is an explicit source-mapping change initiated by the user and checked for capability compatibility. **Button exception:** a logical button may subscribe to an additional independent physical Zigbee button because each press is a discrete event rather than a competing state. Events from either configured button are accepted independently; this is not a reserve-source/failover mechanism.
9. **One logical parent, multiple capabilities.** One physical Home Assistant device may expose several source entities. Model these as one explicitly selected logical parent with separate capability subentries and distinct stable SDM entities, all sharing one stable Home Assistant device identity. Replacing that physical device updates every capability under the parent as one all-or-nothing operation. Only proceed when every old source belongs to the same physical device and every replacement capability has one compatible, unambiguous entity on the selected replacement device. Missing, duplicated, or mismatched capabilities block the complete change without partial updates. Parent-scoped YAML, dashboard, and group migration includes the sources of every capability under that parent.
10. **Read-only discovery before mutation.** Discover and classify first. Distinguish confirmed support, partial support, unsupported/opaque integrations, and scan errors. Do not edit private Home Assistant storage; use supported APIs.
11. **Community-wide behavior.** Features must be designed and tested as general SDM functionality, not as hard-coded exceptions for one user's entity IDs, devices, brands, or installation layout.

## Support classification

Every relevant source or capability should be classifiable in a way that the UI and migration workflow can explain:

- **Supported:** SDM can preserve the relevant behavior and state semantics.
- **Partially supported:** only a documented subset of capabilities can be represented safely.
- **Unsupported:** the required behavior cannot currently be represented or controlled reliably.
- **Unknown / not assessed:** SDM lacks enough reliable information to decide.
- **Blocked:** a safety, compatibility, availability, or integrity check prevents the requested operation.

Do not present unknown or partially supported sources as fully compatible. Provide actionable diagnostic reasons and keep discovery non-destructive.

## Development and testing expectations

- Build reusable domain/capability adapters rather than adding protocol-specific branches throughout the core.
- Add fixtures and regression tests for multiple entity domains and integration styles, including entities with optional or changing feature sets.
- Test source replacement, unavailable sources, restored availability, state feedback, and command forwarding. An outage must not change the configured source or remove capabilities merely because the source is temporarily unavailable.
- Test one parent with multiple capabilities, including stable device identity, distinct SDM entity IDs, parent-wide replacement, missing/ambiguous replacement diagnostics, and parent-scoped migration across every capability.
- Test against the supported Home Assistant Core version range. Use feature detection and compatibility adapters where public APIs differ between supported versions.
- Expand support incrementally, based on evidence and tests. A long list of candidate integrations is not a support claim.
- Keep existing working integrations and entity behavior backward compatible unless a deliberate migration is documented.

## Decision rule

When choosing between a narrow implementation that works for one device family and a reusable implementation that works across multiple compatible Home Assistant integrations, prefer the reusable implementation—provided it remains testable, maintainable, and safe. Where generic behavior is not possible, isolate the exception in a small adapter and explain its limits.
