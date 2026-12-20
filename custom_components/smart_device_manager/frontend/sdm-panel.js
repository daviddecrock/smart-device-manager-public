/* Smart Device Manager - beheerpaneel
 * Eén bestand, geen build-stap. Praat met de integratie via de WebSocket-opdracht
 * smart_device_manager/overview en smart_device_manager/logbook en gebruikt live de toestanden van Home Assistant.
 */

const REQUIRED_API_CONTRACT_VERSION = 1;

const I18N = {
  nl: {
    title: "Smart Device Manager",
    refresh: "Vernieuwen",
    add: "Logisch apparaat toevoegen",
    manage: "Beheren in instellingen",
    tab_overview: "Overzicht",
    tab_logical: "Logische apparaten",
    tab_zigbee: "Zigbee",
    tab_migration: "Migratie",
    tab_groups: "Home Assistant-groepen",
    tab_logbook: "Logboek",
    tab_history: "Geschiedenis",
    tab_recovery: "Herstel",
    loading: "Gegevens laden…",
    inventory_not_loaded: "Open Migratie om de configuratieverwijzingen te inventariseren.",
    load_error: "Het overzicht kon niet geladen worden.",
    api_contract_mismatch: "De SDM-bestanden zijn bijgewerkt, maar Home Assistant gebruikt nog de eerder geladen Python-code. Herstart Home Assistant volledig voordat je SDM-acties uitvoert.",
    retry: "Opnieuw proberen",
    kpi_logical: "Logische apparaten",
    kpi_logical_sub_fallback: "{n} met extra knopbron",
    kpi_logical_sub_ok: "alle op hoofdbron",
    kpi_zigbee: "Zigbee-apparaten",
    kpi_migration: "Omgezet",
    kpi_migration_sub: "{a} van {b} verwijzingen",
    kpi_migration_none: "nog niets in gebruik",
    kpi_issues: "Aandachtspunten",
    kpi_issues_none: "alles in orde",
    status: "Status",
    all_ok: "Alles in orde. Er zijn geen aandachtspunten.",
    quick: "Snel starten",
    quick_text: "Een logisch apparaat is een vaste entiteit voor je automatiseringen. Vervang je later het fysieke apparaat, dan wijzig je alleen de koppeling.",
    types: "Soorten",
    search: "Zoeken…",
    all: "Alles",
    no_results: "Niets gevonden.",
    no_logical: "Je hebt nog geen logische apparaten. Voeg er eentje toe om te beginnen.",
    open_entity: "Openen",
    sources: "Bronnen",
    capability_title: "Nieuwe of gewijzigde mogelijkheden",
    capability_added: "Nieuw aangeboden",
    capability_removed: "Niet meer aangeboden",
    capability_suggested: "Nieuwe entiteiten op dit fysieke apparaat",
    capability_add_entity: "Logisch apparaat toevoegen",
    capability_ack: "Wijziging gezien",
    capability_ack_success: "De capability-wijziging is bevestigd.",
    capability_preserve: "Bestaande SDM-entiteiten blijven behouden. Nieuwe logische apparaten worden niet automatisch aangemaakt.",
    capability_labels: {
      cover: "Rolluik/afdekking", cover_position: "Positie", cover_tilt: "Kanteling", cover_speed: "Snelheid",
      light: "Licht", brightness: "Helderheid", color_temp: "Kleurtemperatuur", color: "Kleur",
      light_effect: "Lichteffecten", light_transition: "Overgang", light_flash: "Flits",
      climate: "Klimaat", climate_target_temperature: "Doeltemperatuur",
      climate_target_temperature_range: "Temperatuurbereik", climate_target_humidity: "Doelvochtigheid",
      climate_fan_mode: "Ventilatorstand", climate_preset_mode: "Voorinstelling",
      climate_swing_mode: "Zwenkstand", climate_swing_horizontal_mode: "Horizontale zwenkstand",
      climate_turn_on: "Inschakelen", climate_turn_off: "Uitschakelen",
      fan: "Ventilator", fan_speed: "Snelheid", fan_oscillate: "Oscilleren",
      fan_direction: "Richting", fan_preset_mode: "Ventilatorvoorinstelling",
      lock: "Slot", lock_open: "Openen", power: "Vermogen", energy: "Energie",
      temperature: "Temperatuur", humidity: "Vochtigheid", battery: "Batterij",
      sensor: "Sensor", binary_sensor: "Binaire sensor",
    },
    capability_waiting: "Bron tijdelijk niet beschikbaar; de laatst bekende mogelijkheden blijven behouden.",
    capability_missing: "Bron niet gevonden; de laatst bekende mogelijkheden blijven behouden.",
    capability_incomplete: "De apparaatmetadata is onvolledig; SDM trekt nog geen conclusies over gewijzigde mogelijkheden.",
    primary: "Hoofdbron",
    fallback: "Extra knopbron",
    active: "actief",
    standby: "stand-by",
    missing: "niet gevonden",
    unavailable: "niet beschikbaar",
    unknown: "onbekend",
    st_ok: "Actief",
    st_fallback: "Extra knopbron actief",
    st_down: "Geen bron beschikbaar",
    st_button: "Luistert",
    used_in: "Gebruikt in",
    via_source: "via bron",
    via_sdm: "via SDM",
    not_used: "nog niet gebruikt",
    show_usage: "Gebruik bekijken",
    hide_usage: "Verbergen",
    automations: "Automatiseringen",
    scripts: "Scripts",
    scenes: "Scènes",
    groups: "Groepen",
    edit: "Bewerken",
    actions: "Acties",
    zigbee_name: "Naam",
    zigbee_model: "Merk en model",
    zigbee_kind: "Soort",
    zigbee_caps: "Mogelijkheden",
    zigbee_power: "Voeding",
    zigbee_status: "Status",
    zigbee_linked: "Logisch apparaat",
    zigbee_migration: "Migratie",
    zigbee_ignore: "Negeren",
    zigbee_restore: "Niet meer negeren",
    zigbee_ignored: "Wordt overgeslagen bij migratie",
    groups_exclusion_title: "Home Assistant-groepen",
    groups_exclusion_desc: "Alle via de Home Assistant-interface aangemaakte groepen. Sluit een groep alleen uit als je die bewust niet door SDM wilt laten migreren. De keuze blijft bewaard na een herstart.",
    group_exclude: "Uitsluiten",
    group_include: "Opnieuw opnemen",
    group_excluded: "Uitgesloten",
    group_compatible: "Geschikt",
    group_blocked: "Geblokkeerd",
    group_stale: "Groep niet meer gevonden",
    group_reason: "Reden",
    group_no_items: "Er zijn geen UI-gemaakte groepen gevonden.",
    group_saved: "De groepsuitsluiting is opgeslagen.",
    group_restored: "De groep wordt opnieuw meegenomen.",
    group_save_failed: "De groepsinstelling kon niet worden opgeslagen.",
    zigbee_offline_hint: "Beschikbaarheid staat uit in Zigbee2MQTT",
    zigbee_inventory_waiting: "Wachten op de actuele apparatenlijst van Zigbee2MQTT. De laatst bekende apparaten worden tijdelijk niet getoond.",
    unsupported: "niet ondersteund",
    online: "online",
    offline: "offline",
    bridge: "Zigbee2MQTT",
    mqtt_missing: "MQTT niet beschikbaar",
    mig_title: "Voortgang van de migratie",
    mig_text: "Laat je automatiseringen verwijzen naar de logische entiteit in plaats van naar het fysieke apparaat. Dan hoef je ze nooit meer aan te passen als je een apparaat vervangt.",
    mig_todo: "Nog om te zetten",
    mig_todo_text: "Deze automatiseringen, scripts, scènes, groepen en dashboardkaarten verwijzen nog rechtstreeks naar een fysiek apparaat.",
    mig_done: "Alles is omgezet.",
    mig_nothing: "Er zijn nog geen verwijzingen gevonden naar je bronnen.",
    mig_replace_with: "vervang door",
    legacy_device_title: "Oude device_id-verwijzingen",
    legacy_device_text: "Deze verwijzingen gebruiken Home Assistant-apparaat-ID's in plaats van entiteiten. SDM zet ze bewust niet automatisch om. Controleer de automatisering of het script en pas het handmatig aan, of laat het bewust ongewijzigd.",
    legacy_device_pending: "{n} oude device_id-verwijzing(en) zijn nog niet behandeld. Pas ze eerst aan of sla ze bewust over voordat je migreert.",
    legacy_device_linked: "SDM-bron herkend — verwijzing niet gemigreerd",
    legacy_device_zigbee_unlinked: "Zigbee-apparaat nog niet gekoppeld aan SDM",
    legacy_device_unknown: "Apparaat niet als SDM-Zigbee-apparaat herkend",
    legacy_device_usage: "Gebruikt in",
    legacy_device_no_usage: "Geen gebruik gevonden in geladen automatiseringen of scripts",
    legacy_device_usage_unavailable: "Het gebruik kon niet volledig worden gecontroleerd.",
    manual_reference_skip: "Voorlopig overslaan",
    manual_reference_restore: "Opnieuw meenemen",
    manual_reference_ignored: "Bewust overgeslagen",
    unlinked_zigbee_lookup_partial: "De Zigbee-entiteiten konden niet volledig aan apparaten worden gekoppeld.",
    mixed_refs_title: "Automatiseringen met gemengde verwijzingen",
    mixed_refs_text: "Deze automatiseringen verwijzen tegelijk naar een fysieke bron en de bijbehorende SDM-entiteit. Vervang de fysieke verwijzing zodat alleen SDM overblijft.",
    mig_manual_review: "De gewone entiteitsmigratie is afgerond, maar er zijn nog {n} legacy- of fysieke Zigbee-verwijzingen die handmatig gecontroleerd moeten worden. Deze worden niet automatisch omgezet.",
    mig_limit: "Dashboards zijn verplicht onderdeel van de migratie.",
    mig_apply: "Alle SDM-apparaten migreren",
    mig_apply_confirm: "Maak eerst een volledige Home Assistant-back-up. SDM verwerkt elk logisch apparaat als een afzonderlijke herstelbare transactie. YAML en dashboards zijn verplicht onderdeel. Als één apparaat niet veilig kan worden gemigreerd, draait SDM de eerdere transacties van deze bulkactie ook terug. Doorgaan?",
    mig_apply_success: "{n} apparaattranactie(s) gemigreerd en gecontroleerd. Automatiseringen worden automatisch herladen wanneer hun YAML-bestand is aangepast.",
    mig_apply_failed: "Migratie niet uitgevoerd of niet volledig afgerond. Controleer de migratiegeschiedenis.",
    mig_bulk_dashboard: "Dashboardverwijzingen worden per logisch apparaat samen met de YAML-configuratie gemigreerd.",
    mig_device: "Per apparaat migreren",
    mig_source: "Per bron migreren",
    mig_source_title: "Migratie van bron {name}",
    mig_source_desc: "Alleen deze functie/bron wordt gemigreerd. SDM controleert de bijbehorende YAML-, dashboard- en UI-groepverwijzingen; andere functies van hetzelfde apparaat blijven ongemoeid.",
    mig_source_loading: "De YAML-, dashboard- en UI-groepverwijzingen voor deze bron zoeken…",
    mig_source_apply: "Deze bron migreren",
    mig_source_confirm: "Maak eerst een volledige Home Assistant-back-up. SDM maakt daarnaast een afzonderlijke back-up van alle betrokken YAML-, dashboard- en UI-groepsinstellingen. Alleen de geselecteerde functie/bron wordt gemigreerd. Andere functies van hetzelfde apparaat blijven ongewijzigd. Doorgaan?",
    mig_partial_create: "Bron afzonderlijk migreren",
    mig_partial_notice: "SDM gebruikt of maakt een afzonderlijk logisch apparaat voor deze bron. Het fysieke apparaat kan daarna niet meer als één geheel aan SDM worden toegevoegd. Alle exact gevonden, veilige verwijzingen worden automatisch meegenomen. Niet-gescande of geblokkeerde verwijzingen blijven bij het oorspronkelijke logische apparaat en de fysieke bron.",
    mig_partial_confirm: "SDM maakt of hergebruikt een afzonderlijk logisch kindapparaat. Het fysieke apparaat kan daarna niet meer als één geheel aan SDM worden toegevoegd. Alle exact gevonden, veilige verwijzingen binnen deze bron worden automatisch naar dit apparaat omgezet. Niet-gescande of geblokkeerde verwijzingen blijven bij het oorspronkelijke logische apparaat en de fysieke bron. De terugmigratie gebeurt afzonderlijk voor deze brontransactie. Doorgaan?",
    mig_partial_created: "Het afzonderlijke logische apparaat is beschikbaar. De volledige bronmigratie wordt nu voorbereid.",
    mig_partial_badge: "Afzonderlijke bron",
    mig_device_title: "Migratie van {name}",
    mig_device_desc: "SDM controleert alle gevonden statische verwijzingen in YAML, Lovelace-dashboards en compatibele UI-groepen naar de fysieke bron(nen) van dit apparaat. Alle verwijzingen worden samen gemigreerd; onopgeloste verwijzingen blokkeren de migratie.",
    mig_device_groups: "UI-groepen die mee worden gemigreerd",
    mig_device_group_members: "{n} leden",
    mig_device_group_excluded: "uitgesloten",
    mig_device_group_unknown: "UI-groep",
    mig_device_group_scan_incomplete: "De UI-groepen konden niet volledig worden gecontroleerd. Migratie blijft geblokkeerd.",
    mig_device_loading: "Alle YAML- en dashboardverwijzingen voor dit apparaat zoeken…",
    mig_device_none: "Geen fysieke bronverwijzingen gevonden die voor dit apparaat nog moeten worden aangepast.",
    mig_device_apply: "Alle verwijzingen van dit apparaat migreren",
    mig_device_confirm: "Maak eerst een volledige Home Assistant-back-up. SDM maakt daarnaast een afzonderlijke back-up van alle betrokken YAML-, dashboard- en UI-groepsinstellingen. Alle veilige verwijzingen worden samen aangepast. De aangevinkte dynamische YAML-verwijzingen blijven ongewijzigd en worden in de migratiegeschiedenis vermeld. Dashboardfouten en onveilige koppelingen blijven blokkeren. Doorgaan?",
    mig_device_success: "Alle gevonden fysieke bronverwijzingen zijn samen gemigreerd en gecontroleerd; bestaande SDM-verwijzingen zijn behouden.",
    mig_device_noop_apply: "Apparaat migreren en herstelregistratie maken",
    mig_device_noop_confirm: "De volledige controle is afgerond: er zijn geen fysieke bronverwijzingen gevonden die nog moeten worden aangepast. Eventuele bestaande SDM-verwijzingen blijven behouden. SDM maakt een herstelregistratie met de logische apparaatidentiteit en fysieke bron. Er worden geen configuratiebestanden gewijzigd. Doorgaan?",
    mig_device_noop_success: "Migratie afgerond. Er waren geen fysieke bronverwijzingen die nog moesten worden aangepast; bestaande SDM-verwijzingen blijven behouden. SDM heeft de apparaatidentiteit en fysieke bron in een hersteltransactie vastgelegd. Er zijn geen configuratiebestanden gewijzigd.",
    mig_device_failed: "De volledige migratie is niet uitgevoerd. Vernieuw het overzicht en controleer de blokkades. Er zijn geen gedeeltelijke wijzigingen bedoeld.",
    mig_device_templates: "{n} algemene YAML-sjabloonvelden zijn niet inhoudelijk gecontroleerd; deze worden niet gewijzigd.",
    mig_device_unscoped_dynamic: "{n} andere dynamische YAML-verwijzingen konden niet aan dit apparaat worden gekoppeld; ze blijven als algemene scan-onzekerheid geregistreerd.",
    mig_device_unscoped_templates: "{n} algemene YAML-sjabloonvelden horen niet bij de apparaatcontrole; ze blijven alleen in de globale inventaris staan.",
    mig_device_dynamic: "{n} dynamische entiteits- of groepsverwijzingen moeten eerst handmatig worden gecontroleerd.",
    mig_device_dynamic_detail: "Dit zijn dynamische YAML-verwijzingen. SDM voert de templates niet uit. Vink alleen verwijzingen aan die je bewust ongewijzigd wilt laten.",
    mig_device_skip_dynamic: "Deze verwijzing overslaan voor deze migratie",
    mig_device_skipped_count: "{n} dynamische verwijzing(en) bewust overgeslagen; YAML blijft ongewijzigd.",
    mig_device_blocked: "{n} verwijzing(en) zijn geblokkeerd vanwege een onveilige of dubbelzinnige koppeling.",
    mig_device_dashboard_blocked: "{n} dashboardverwijzing(en) of dynamische dashboardconfiguratie(s) blokkeren de migratie. Controleer de getoonde kaarten en sjablonen; zolang niet alles veilig kan worden verwerkt, wordt ook de YAML-migratie tegengehouden.",
    mig_device_selected: "{n} geselecteerd",
    mig_preexisting_sdm_notice: "{n} bestaande SDM-verwijzing(en) gevonden. Deze verwijzingen zijn al aan SDM gekoppeld en blijven ongewijzigd; ze hoeven niet opnieuw gemigreerd te worden.",
    mig_preexisting_sdm_scan_failed: "SDM kon bestaande SDM-verwijzingen niet betrouwbaar controleren. Migratie is geblokkeerd om rollback-informatie niet te verliezen.",

    mig_recovery_title: "Migratiegeschiedenis en herstel",
    mig_recovery_empty: "Er zijn nog geen migraties uitgevoerd.",
    mig_recovery_failure_notice: "De migratie is niet volledig afgerond. SDM heeft de herstelgeschiedenis geopend. Controleer de betrokken transactie en kies daar ‘Migratie terugdraaien’ of ‘Herstel opnieuw proberen’ als die actie beschikbaar is. Zonder herstelknop is er geen veilige terugdraai-actie geregistreerd.",
    mig_rollback: "Migratie terugdraaien",
    mig_rollback_mode_title: "Terugdraaimethode",
    mig_rollback_mode_full: "Volledige rollback · oorspronkelijke fysieke bron herstellen",
    mig_rollback_mode_current: "Rollback · huidige fysieke bron behouden",
    mig_rollback_mode_cancel: "Annuleren",
    mig_rollback_current_preview: "Compatibiliteitscontrole voor de huidige bron",
    mig_rollback_current_compatible: "Verwijzingen met een compatibele huidige bron: {n}",
    mig_rollback_current_manual: "Verwijzingen die je handmatig moet controleren: {n}",
    mig_rollback_current_manual_item: "Handmatige controle · {path} · {field} · {reason}",
    mig_rollback_current_added_refs_note: "Aanvullende verwijzingen die sinds de migratie zijn toegevoegd, worden alleen automatisch aangepast als hun compatibiliteit bewezen is. Anders blijven ze staan en worden ze na afloop als handmatige actie getoond.",
    mig_rollback_retry: "Herstel opnieuw proberen",
    mig_rollback_running: "Herstel bezig…",
    mig_rollback_waiting: "Herstel loopt nog op de achtergrond. SDM controleert automatisch tot het resultaat bekend is.",
    mig_rollback_still_running: "Herstel loopt nog. SDM blijft de status controleren.",
    mig_rollback_choice_title: "Nieuwe SDM-verwijzingen in YAML",
    mig_rollback_choice: "Wat wil je doen met nieuw toegevoegde SDM-verwijzingen? Behouden laat deze verwijzingen staan. Niet behouden zet ze terug naar het oorspronkelijke fysieke apparaat.",
    mig_rollback_choice_keep_button: "Behouden",
    mig_rollback_choice_not_keep: "Niet behouden",
    mig_rollback_choice_revert_confirm: "Je hebt gekozen om ook nieuw toegevoegde SDM-verwijzingen terug te zetten naar het fysieke apparaat. Doorgaan?",
    mig_rollback_choice_revert: "Keuze: nieuwe SDM-verwijzingen in toegevoegde YAML-regels ook terugzetten naar het oorspronkelijke fysieke apparaat.",
    mig_rollback_choice_keep: "Keuze: nieuwe SDM-verwijzingen behouden.",
    mig_rollback_preexisting_title: "Bestaande SDM-verwijzingen",
    mig_rollback_preexisting_choice: "Deze migratie vond {n} SDM-verwijzing(en) die al vóór de migratie bestonden. SDM controleert bij het terugdraaien eerst of de betrokken automatisaties nog bestaan. Verwijzingen in verwijderde automatisaties worden overgeslagen; SDM maakt die automatisaties niet opnieuw aan. Alleen bestaande automatisaties kunnen worden teruggezet naar het fysieke apparaat.",
    mig_rollback_preexisting_restore_button: "Terugzetten naar fysiek apparaat",
    mig_rollback_preexisting_keep_button: "Behouden in SDM",
    mig_rollback_preexisting_cancel_button: "Rollback annuleren",
    mig_rollback_preexisting_restore: "Keuze: ook de {n} reeds bestaande SDM-verwijzing(en) terugzetten naar de fysieke apparaten.",
    mig_rollback_preexisting_keep: "Keuze: reeds bestaande SDM-verwijzingen behouden.",
    mig_rollback_confirm: "SDM draait alleen de eigen migratiewijzigingen terug. Andere wijzigingen aan YAML, dashboardkaarten en UI-groepen blijven behouden. Als dezelfde verwijzing intussen handmatig is aangepast, blokkeert SDM het herstel om die wijziging te beschermen. Doorgaan?",
    mig_rollback_preview_title: "Controle vóór terugdraaien",
    mig_rollback_preview_files: "Bestanden die worden hersteld:",
    mig_rollback_preview_mappings: "Verwijzingen die worden teruggezet:",
    mig_rollback_preview_empty: "Geen afzonderlijke entiteitsverwijzingen geregistreerd.",
    mig_rollback_preview_sensitive: "De configuratie-inhoud zelf wordt niet getoond, omdat back-ups ook geheimen of wachtwoorden kunnen bevatten. SDM controleert vlak vóór herstel opnieuw de bestandshashes en blokkeert bij onverwachte wijzigingen.",
    mig_rollback_success: "Oorspronkelijke YAML-, dashboard- en UI-groepconfiguraties zijn hersteld en gecontroleerd.",
    mig_rollback_failed: "Herstel is geblokkeerd of mislukt. Je handmatige wijzigingen zijn niet overschreven.",
    mig_rollback_pending_info: "Herstel staat klaar en wacht op een volgende herstelpoging.",
    mig_rollback_partial: "Gedeeltelijk hersteld. De genoemde bestanden zijn nog niet hersteld; de transactie blijft beschikbaar om opnieuw te proberen.",
    mig_file_restored: "Hersteld",
    mig_file_already_restored: "Eerder hersteld",
    mig_file_already_original: "Was al oorspronkelijk",
    mig_file_failed: "Niet hersteld",
    mig_rollback_unknown: "SDM kon het resultaat niet bevestigen. Controleer de migratiegeschiedenis voordat je opnieuw probeert.",
    mig_rollback_order: "Draai eerst de nieuwere migratie(s) terug die hetzelfde YAML-bestand hebben aangepast.",
    mig_status_preparing: "Back-up voorbereiden",
    mig_status_backed_up: "Back-up gereed",
    mig_status_applying: "Migratie bezig",
    mig_status_verified: "Bestanden aangepast en gecontroleerd",
    mig_status_rollback_pending: "Herstel in afwachting",
    mig_status_rollback_running: "Herstel bezig",
    mig_status_rolled_back: "Teruggedraaid",
    mig_status_failed: "Mislukt vóór wijzigingen",
    mig_error_interrupted_before_apply: "Home Assistant is herstart tijdens het voorbereiden van de back-up. Er waren nog geen configuratiebestanden aangepast.",
    power_mains: "Netvoeding",
    power_battery: "Batterij",
    footer: "Smart Device Manager",
    i_mqtt_unavailable: "De MQTT-integratie is niet beschikbaar. Zigbee-gegevens ontbreken.",
    i_z2m_offline: "Zigbee2MQTT is offline.",
    i_unsupported_devices: "{count} Zigbee-apparaten worden niet ondersteund door Zigbee2MQTT.",
    i_entity_missing: "{device}: de entiteit bestaat niet meer. Verwijder en maak het apparaat opnieuw aan.",
    i_source_missing: "{device}: bron {source} bestaat niet meer. Kies een andere bron.",
    i_no_source: "{device}: geen enkele bron is beschikbaar.",
    i_sources_initializing: "Bronnen van {logical_devices} worden geïnitialiseerd na het opstarten van Home Assistant.",
    i_on_fallback: "{device}: de extra knopbron is actief.",
    i_fallback_same_device: "{device}: beide knopbronnen zitten op hetzelfde fysieke apparaat. Kies twee afzonderlijke knoppen.",
    dashboards: "Dashboards",
    dash_title: "Dashboards zijn verplicht onderdeel van migratie",
    dash_text: "Dashboardkaarten worden altijd meegeteld. Een dashboardverwijzing die niet veilig kan worden aangepast en teruggedraaid, blokkeert de volledige migratie.",
    dash_scanned: "{n} dashboards doorzocht",
    dash_skipped: "{n} niet volledig doorzocht; migratie geblokkeerd",
    chip_code: "in code",
    chip_template: "sjabloon",
    copy: "Kopieer",
    copied: "Gekopieerd: {text}",
    code_hint: "Staat de entiteit in code of een sjabloon, zoek dan in de tekst naar de oude entiteit en vervang die door de nieuwe.",
    edit_source: "Koppeling wijzigen",
    remove: "Verwijderen",
    cancel: "Annuleren",
    next: "Volgende",
    save: "Opslaan",
    close: "Sluiten",
    settings: "Instellingen",
    busy: "Even geduld…",
    flow_failed: "Het dialoogvenster kon niet geopend worden.",
    submit_failed: "Opslaan is mislukt.",
    created: "Logisch apparaat aangemaakt.",
    updated: "Koppeling aangepast.",
    removed: "Logisch apparaat verwijderd.",
    remove_title: "Logisch apparaat verwijderen?",
    remove_text: "{name} wordt verwijderd. Het fysieke apparaat blijft ongewijzigd.",
    remove_used: "Let op: dit apparaat wordt nog gebruikt in automatiseringen, scripts of scènes ({n}). Die werken daarna niet meer.",
    abort_no_buttons: "Er zijn geen Zigbee-knoppen gevonden. Controleer of Zigbee2MQTT online is en wacht even na een herstart.",
    abort_no_compatible_devices: "Er zijn geen fysieke apparaten met ondersteunde, ingeschakelde entiteiten gevonden.",
    abort_invalid_device: "Het gekozen fysieke apparaat bestaat niet meer. Vernieuw de lijst en probeer opnieuw.",
    abort_device_inventory_incomplete: "Niet alle ondersteunde entiteiten van dit apparaat zijn beschikbaar. Maak het apparaat beschikbaar en probeer opnieuw; SDM heeft niets aangemaakt.",
    abort_device_inventory_changed: "De entiteiten van dit apparaat zijn gewijzigd sinds de controle. Start het toevoegen opnieuw om de actuele functies te bekijken. Er is niets aangemaakt.",
    abort_no_supported_capabilities: "Er zijn geen ondersteunde functies gevonden voor dit apparaat.",
    abort_device_sources_already_linked: "Minstens één entiteit van dit fysieke apparaat is al aan SDM gekoppeld. Er is niets aangemaakt om dubbele koppelingen te voorkomen.",
    abort_device_already_configured: "Dit fysieke apparaat is al als logisch SDM-apparaat toegevoegd.",
    abort_device_create_failed: "SDM kon de functies niet opslaan. Er is niets aangemaakt.",
    abort_other: "De actie is afgebroken: {reason}",
    pick_entity: "Typ om te zoeken op naam of entiteit",
    step_user_title: "Logisch apparaat toevoegen",
    step_user_desc: "Kies hoe je het logische apparaat wilt toevoegen.",
    step_manual_title: "Handmatig logisch apparaat",
    step_manual_desc: "Geef het apparaat een naam en kies één functie. De entiteit krijgt de naam SDM gevolgd door jouw naam.",
    step_device_title: "Fysiek apparaat selecteren",
    step_device_desc: "Selecteer één fysiek Home Assistant-apparaat. SDM zoekt automatisch de ondersteunde entiteiten die eraan gekoppeld zijn.",
    step_device_confirm_title: "Gevonden functies controleren",
    step_device_confirm_desc: "Voor {device_name} heeft SDM deze functies gevonden: {capability_list}. Geef het logische apparaat eventueel een andere naam en bevestig om alle gevonden functies samen aan te maken.",
    step_sources_title: "Bronnen koppelen",
    step_sources_desc: "Kies de fysieke bron die je wilt gebruiken. Bij een knop kun je optioneel een tweede knopbron toevoegen. SDM schakelt nooit automatisch over op een andere fysieke bron.",
    step_reconfigure_title: "Koppeling wijzigen",
    step_reconfigure_desc: "Kies een andere bron, bijvoorbeeld nadat je een apparaat hebt vervangen. De logische entiteit en je automatiseringen blijven ongewijzigd.",
    f_name: "Naam",
    f_type: "Soort",
    f_creation_mode: "Methode",
    f_device_id: "Fysiek apparaat",
    f_source_primary: "Hoofdbron",
    f_source_fallback: "Extra knopbron (optioneel)",
    f_event_map: "Vertaling van acties (optioneel)",
    source_hide: "Fysieke bron verbergen",
    source_show: "Fysieke bron zichtbaar maken",
    source_hide_all: "Alle fysieke bronnen verbergen",
    source_show_all: "Alle fysieke bronnen zichtbaar maken",
    source_hidden: "Verborgen",
    source_visible: "Zichtbaar",
    source_mixed: "Gedeeltelijk verborgen",
    source_hidden_external: "Verborgen buiten SDM-beheer",
    source_hide_confirm: "Weet je zeker dat je deze fysieke bron wilt verbergen? De entiteit blijft actief en SDM blijft ze gebruiken.",
    source_hide_all_confirm: "Weet je zeker dat je alle geschikte fysieke bronnen van dit SDM-apparaat wilt verbergen? De entiteiten blijven actief en SDM blijft ze gebruiken.",
    source_visibility_failed: "De zichtbaarheid van de fysieke bron kon niet worden gewijzigd.",
    f_energy_history_sources: "Extra cumulatieve energiesensor per energiemeter (optioneel)",
    h_event_map: "Een regel per actie, bijvoorbeeld: toggle=druk. Zo blijven je automatiseringen werken als je een knop van een ander merk gebruikt.",
    e_required: "Vul een naam in.",
    e_own_entity: "Kies een entiteit van een ander apparaat, niet van Smart Device Manager zelf.",
    e_same_source: "De extra knopbron moet verschillen van de eerste knopbron.",
    e_bad_event_map: "Gebruik per regel precies één gelijkheidsteken, bijvoorbeeld bron=logisch.",
    e_unknown_action: "Een actie links van het gelijkheidsteken komt niet voor bij de gekozen knop(pen).",
    err_replacement_device_identity: "De fysieke identiteit van de oude of nieuwe hardware ontbreekt. Er is niets gewijzigd.",
    err_replacement_mixes_button: "Knopacties kunnen niet samen met andere functies in één vervangingsactie worden gekoppeld. Er is niets gewijzigd.",
    err_replacement_source_mismatch: "Niet alle functies horen bij hetzelfde oude fysieke apparaat. Er is niets gewijzigd.",
    err_replacement_unavailable: "Voor minstens één functie is geen actuele vervangingskandidaat gevonden. Er is niets gewijzigd.",
    err_replacement_ambiguous: "De vervangende hardware heeft voor minstens één functie geen unieke passende entiteit. Er is niets gewijzigd.",
    err_replacement_candidate_invalid: "De gekozen vervanger past niet bij alle functies van dit apparaat. Er is niets gewijzigd.",
    err_replacement_shared_entity: "Meerdere functies zouden dezelfde vervangende entiteit gebruiken. Er is niets gewijzigd.",
    err_replacement_signature: "SDM kon de oude functie niet veilig herkennen om ze later opnieuw te koppelen. Er is niets gewijzigd.",
    err_replacement_delete_unsafe: "Deze functie kan nog niet veilig worden verwijderd: Home Assistant biedt geen gegarandeerd herstel van de entiteitenregistratie. Kies ‘behouden voor later’ in plaats van verwijderen.",
    err_missing_capabilities_changed: "De lijst met ontbrekende functies is intussen gewijzigd. Open het vervangingsvoorstel opnieuw.",
    err_missing_capabilities_choice: "Kies eerst of je de ontbrekende functies wilt bewaren of verwijderen.",
    err_replacement_update_failed: "De vervanging kon niet volledig worden opgeslagen. De oorspronkelijke koppelingen zijn hersteld.",
    err_replacement_rollback_failed: "Kritieke fout: automatisch herstel van de oorspronkelijke koppelingen is mislukt. Controleer de SDM-koppelingen voordat je verdergaat.",
    err_replacement_rollback_order: "Draai eerst de meest recente bronvervanging terug.",
    err_replacement_rollback_conflict: "De bronconfiguratie is intussen gewijzigd. Er is niets teruggezet.",
    err_replacement_rollback_unavailable: "De vorige fysieke bron bestaat niet meer of is niet beschikbaar. Er is niets gewijzigd.",
    err_replacement_history_not_found: "Deze bronvervanging staat niet meer in de herstelgeschiedenis.",
    err_replacement_rollback_unsupported: "Herstel van knopacties wordt nog niet ondersteund.",
    err_replacement_generic: "De koppeling kon niet worden gewijzigd. Vernieuw het overzicht en controleer de bron.",
    whole_replace: "Fysiek apparaat vervangen", whole_delete: "Logisch apparaat verwijderen",
    whole_replace_title: "Volledig fysiek apparaat vervangen",
    whole_delete_title: "Volledig logisch apparaat verwijderen",
  },
  en: {
    title: "Smart Device Manager",
    refresh: "Refresh",
    add: "Add logical device",
    manage: "Manage in settings",
    tab_overview: "Overview",
    tab_logical: "Logical devices",
    tab_zigbee: "Zigbee",
    tab_migration: "Migration",
    tab_groups: "Home Assistant groups",
    tab_logbook: "Logbook",
    tab_history: "History",
    tab_recovery: "Recovery",
    loading: "Loading…",
    inventory_not_loaded: "Open Migration to scan configuration references.",
    load_error: "The overview could not be loaded.",
    api_contract_mismatch: "SDM files were updated, but Home Assistant is still using the previously loaded Python code. Fully restart Home Assistant before using SDM actions.",
    retry: "Try again",
    kpi_logical: "Logical devices",
    kpi_logical_sub_fallback: "{n} with additional button source",
    kpi_logical_sub_ok: "all on primary source",
    kpi_zigbee: "Zigbee devices",
    kpi_migration: "Migrated",
    kpi_migration_sub: "{a} of {b} references",
    kpi_migration_none: "nothing in use yet",
    kpi_issues: "Attention points",
    kpi_issues_none: "all good",
    status: "Status",
    all_ok: "All good. There are no attention points.",
    quick: "Quick start",
    quick_text: "A logical device is a stable entity for your automations. If you replace the physical device later, you only change the link.",
    types: "Kinds",
    search: "Search…",
    all: "All",
    no_results: "Nothing found.",
    no_logical: "You have no logical devices yet. Add one to get started.",
    open_entity: "Open",
    sources: "Sources",
    capability_title: "New or changed capabilities",
    capability_added: "Newly available",
    capability_removed: "No longer available",
    capability_suggested: "New entities on this physical device",
    capability_add_entity: "Add logical device",
    capability_ack: "Acknowledge change",
    capability_ack_success: "The capability change has been acknowledged.",
    capability_preserve: "Existing SDM entities are preserved. New logical devices are never created automatically.",
    capability_labels: {
      cover: "Cover", cover_position: "Position", cover_tilt: "Tilt", cover_speed: "Speed",
      light: "Light", brightness: "Brightness", color_temp: "Color temperature", color: "Color",
      light_effect: "Light effects", light_transition: "Transition", light_flash: "Flash",
      climate: "Climate", climate_target_temperature: "Target temperature",
      climate_target_temperature_range: "Temperature range", climate_target_humidity: "Target humidity",
      climate_fan_mode: "Fan mode", climate_preset_mode: "Preset mode",
      climate_swing_mode: "Swing mode", climate_swing_horizontal_mode: "Horizontal swing mode",
      climate_turn_on: "Turn on", climate_turn_off: "Turn off",
      fan: "Fan", fan_speed: "Speed", fan_oscillate: "Oscillation",
      fan_direction: "Direction", fan_preset_mode: "Fan preset",
      lock: "Lock", lock_open: "Open", power: "Power", energy: "Energy",
      temperature: "Temperature", humidity: "Humidity", battery: "Battery",
      sensor: "Sensor", binary_sensor: "Binary sensor",
    },
    capability_waiting: "Source temporarily unavailable; the last known capabilities are retained.",
    capability_missing: "Source not found; the last known capabilities are retained.",
    capability_incomplete: "Device metadata is incomplete; SDM is not drawing conclusions about capability changes yet.",
    primary: "Primary",
    fallback: "Additional button source",
    active: "active",
    standby: "standby",
    missing: "not found",
    unavailable: "unavailable",
    unknown: "unknown",
    st_ok: "Active",
    st_fallback: "Additional button source active",
    st_down: "No source available",
    st_button: "Listening",
    used_in: "Used in",
    via_source: "via source",
    via_sdm: "via SDM",
    not_used: "not used yet",
    show_usage: "Show usage",
    hide_usage: "Hide",
    automations: "Automations",
    scripts: "Scripts",
    scenes: "Scenes",
    groups: "Groups",
    edit: "Edit",
    actions: "Actions",
    zigbee_name: "Name",
    zigbee_model: "Brand and model",
    zigbee_kind: "Kind",
    zigbee_caps: "Capabilities",
    zigbee_power: "Power",
    zigbee_status: "Status",
    zigbee_linked: "Logical device",
    zigbee_migration: "Migration",
    zigbee_ignore: "Ignore",
    zigbee_restore: "Restore",
    zigbee_ignored: "Excluded from migration",
    groups_exclusion_title: "Home Assistant groups",
    groups_exclusion_desc: "All groups created through the Home Assistant interface. Exclude a group only when you deliberately do not want SDM to migrate it. This choice persists across restarts.",
    group_exclude: "Exclude",
    group_include: "Include again",
    group_excluded: "Excluded",
    group_compatible: "Compatible",
    group_blocked: "Blocked",
    group_stale: "Group no longer found",
    group_reason: "Reason",
    group_no_items: "No UI-created groups found.",
    group_saved: "The group exclusion was saved.",
    group_restored: "The group will be included again.",
    group_save_failed: "The group setting could not be saved.",
    zigbee_offline_hint: "Availability is switched off in Zigbee2MQTT",
    zigbee_inventory_waiting: "Waiting for the current Zigbee2MQTT device inventory. Previously known devices are temporarily hidden.",
    unsupported: "unsupported",
    online: "online",
    offline: "offline",
    bridge: "Zigbee2MQTT",
    mqtt_missing: "MQTT unavailable",
    mig_title: "Migration progress",
    mig_text: "Point your automations at the logical entity instead of the physical device. Then you never need to edit them when you replace a device.",
    mig_todo: "Still to convert",
    mig_todo_text: "These automations, scripts and scenes still refer directly to a physical device.",
    mig_done: "Everything is converted.",
    mig_nothing: "No references to your sources were found yet.",
    mig_replace_with: "replace with",
    legacy_device_title: "Legacy device_id references",
    legacy_device_text: "These references use Home Assistant device IDs instead of entities. SDM deliberately does not convert them automatically. Review the automation or script and update it manually, or consciously leave it unchanged.",
    legacy_device_pending: "{n} legacy device_id reference(s) are still unresolved. Edit or deliberately skip them before migrating.",
    legacy_device_linked: "SDM source identified — reference not migrated",
    legacy_device_zigbee_unlinked: "Zigbee device not linked to SDM",
    legacy_device_unknown: "Device not identified as an SDM Zigbee device",
    legacy_device_usage: "Used in",
    legacy_device_no_usage: "No usage found in loaded automations or scripts",
    legacy_device_usage_unavailable: "Usage could not be fully checked.",
    manual_reference_skip: "Skip for now",
    manual_reference_restore: "Include again",
    manual_reference_ignored: "Deliberately skipped",
    unlinked_zigbee_lookup_partial: "Zigbee entities could not all be matched to devices.",
    mixed_refs_title: "Automations with mixed references",
    mixed_refs_text: "These automations reference both a physical source and its SDM entity. Replace the physical reference so only SDM remains.",
    mig_manual_review: "The entity migration is complete, but {n} legacy or physical Zigbee references still need manual review. These are not converted automatically.",
    mig_limit: "Dashboards are a mandatory part of migration.",
    mig_apply: "Migrate all SDM devices",
    mig_apply_confirm: "Create a full Home Assistant backup first. SDM processes each logical device as a separate recoverable transaction. YAML and dashboards are mandatory. If one device cannot be migrated safely, SDM also rolls back earlier transactions from this bulk action. Continue?",
    mig_apply_success: "{n} device transaction(s) migrated and verified. Automations are reloaded automatically when their YAML file is changed.",
    mig_apply_failed: "Migration was not applied or did not finish. Check migration history.",
    mig_bulk_dashboard: "Dashboard references are migrated with YAML as one transaction per logical device.",
    mig_device: "Migrate per device",
    mig_source: "Migrate per source",
    mig_source_title: "Migrate source {name}",
    mig_source_desc: "Only this function/source will be migrated. SDM checks its YAML, dashboard and UI-group references; other functions on the same device remain unchanged.",
    mig_source_loading: "Searching YAML, dashboard and UI-group references for this source…",
    mig_source_apply: "Migrate this source",
    mig_source_confirm: "Create a full Home Assistant backup first. SDM will also create a separate backup of all affected YAML, dashboard and UI-group settings. Only the selected function/source will be migrated. Other functions on the same device remain unchanged. Continue?",
    mig_partial_create: "Migrate safe references separately",
    mig_partial_notice: "SDM uses or creates a separate logical device for this source. Afterward, the physical device can no longer be added to SDM as one complete device. Only selected, fully verified references are changed. Unscanned and blocked references remain pointed at the physical source.",
    mig_partial_confirm: "SDM will create or reuse a separate logical child device. Afterward, the physical device can no longer be added to SDM as one complete device. Only selected, verified references will be changed to this device. Unscanned and blocked references remain unchanged. Rollback is separate for this source transaction. Continue?",
    mig_partial_created: "The separate logical device is ready. The source migration is now being prepared.",
    mig_partial_badge: "Partial migration",
    mig_device_title: "Migrate {name}",
    mig_device_desc: "SDM checks discovered YAML, Lovelace dashboard and compatible UI-group references to this device's physical source(s). All references are migrated together; unresolved references block migration.",
    mig_device_groups: "UI groups included in this migration",
    mig_device_group_members: "{n} members",
    mig_device_group_excluded: "excluded",
    mig_device_group_unknown: "UI group",
    mig_device_group_scan_incomplete: "UI groups could not be fully checked. Migration remains blocked.",
    mig_device_loading: "Searching all YAML references for this device…",
    mig_device_none: "No physical-source references remain to be changed for this device.",
    mig_device_apply: "Migrate all references for this device",
    mig_device_confirm: "Create a full Home Assistant backup first. SDM also backs up every affected YAML file, dashboard and UI-group configuration. All safe references are changed together. Checked dynamic YAML references remain unchanged and are recorded in migration history. Dashboard errors and unsafe mappings still block migration. Continue?",
    mig_device_success: "All discovered physical-source references were migrated together and verified; existing SDM references were preserved.",
    mig_device_noop_apply: "Migrate device and create recovery record",
    mig_device_noop_confirm: "The complete scan found no physical-source references that still need changing. Any existing SDM references will be preserved. SDM will create a recovery record containing the logical device identity and physical source. No configuration files will be changed. Continue?",
    mig_device_noop_success: "Migration completed. No physical-source references needed changing; existing SDM references were preserved. SDM recorded the logical device identity and physical source in a recovery transaction. No configuration files were changed.",
    mig_device_failed: "The complete migration was not applied. Refresh the overview and review the blockers. Partial changes are not intended.",
    mig_device_templates: "{n} general YAML template fields were not inspected; they will not be changed.",
    mig_device_unscoped_dynamic: "{n} other dynamic YAML references could not be linked to this device; they remain recorded as global scan uncertainty.",
    mig_device_unscoped_templates: "{n} general YAML template fields are outside this device review and remain in the global inventory only.",
    mig_device_dynamic: "{n} dynamic entity or group references must be reviewed manually first.",
    mig_device_dynamic_detail: "These are dynamic YAML references. SDM does not execute templates. Select only references you deliberately want to leave unchanged.",
    mig_device_skip_dynamic: "Skip this reference for this migration",
    mig_device_skipped_count: "{n} dynamic reference(s) deliberately skipped; YAML remains unchanged.",
    mig_device_blocked: "{n} reference(s) are blocked because the mapping is unsafe or ambiguous.",
    mig_device_dashboard_blocked: "{n} dashboard reference(s) block migration. Dashboard changes cannot yet be safely applied; YAML migration is therefore blocked too.",
    mig_device_selected: "{n} selected",
    mig_preexisting_sdm_notice: "{n} pre-existing SDM reference(s) found. These references are already linked to SDM and remain unchanged; they do not need to be migrated again.",
    mig_preexisting_sdm_scan_failed: "SDM could not reliably inspect pre-existing SDM references. Migration is blocked to avoid losing rollback information.",

    mig_recovery_title: "Migration history and recovery",
    mig_recovery_empty: "No migrations have been run yet.",
    mig_recovery_failure_notice: "The migration did not complete successfully. SDM opened the recovery history. Check the affected transaction and choose ‘Roll back migration’ or ‘Retry recovery’ if that action is available. If there is no recovery button, no safe rollback action is registered.",
    mig_rollback: "Roll back migration",
    mig_rollback_mode_title: "Rollback method",
    mig_rollback_mode_full: "Full rollback · restore the original physical source",
    mig_rollback_mode_current: "Rollback · keep the current physical source",
    mig_rollback_mode_cancel: "Cancel",
    mig_rollback_current_preview: "Compatibility check for the current source",
    mig_rollback_current_compatible: "References with a compatible current source: {n}",
    mig_rollback_current_manual: "References you must review manually: {n}",
    mig_rollback_current_manual_item: "Manual review · {path} · {field} · {reason}",
    mig_rollback_current_added_refs_note: "References added since migration are updated automatically only when compatibility is proven. Otherwise they remain unchanged and are listed for manual action after rollback.",
    mig_rollback_retry: "Retry recovery",
    mig_rollback_running: "Recovery in progress…",
    mig_rollback_waiting: "Recovery is still running in the background. SDM will check automatically until the result is known.",
    mig_rollback_still_running: "Recovery is still running. SDM will keep checking its status.",
    mig_rollback_choice_title: "New SDM references in YAML",
    mig_rollback_choice: "What should happen to newly added SDM references? Keep leaves these references in place. Not keep restores them to the original physical device.",
    mig_rollback_choice_keep_button: "Keep",
    mig_rollback_choice_not_keep: "Do not keep",
    mig_rollback_choice_revert_confirm: "You chose to also revert newly added SDM references to the physical device. Continue?",
    mig_rollback_choice_revert: "Choice: also revert new SDM references in added YAML lines to the original physical device.",
    mig_rollback_choice_keep: "Choice: keep new SDM references.",
    mig_rollback_preexisting_title: "Pre-existing SDM references",
    mig_rollback_preexisting_choice: "This migration found {n} SDM reference(s) that existed before migration. Choose what should happen to them during rollback.",
    mig_rollback_preexisting_restore_button: "Restore to physical device",
    mig_rollback_preexisting_keep_button: "Keep in SDM",
    mig_rollback_preexisting_cancel_button: "Cancel rollback",
    mig_rollback_preexisting_restore: "Choice: also restore the {n} pre-existing SDM reference(s) to their physical devices.",
    mig_rollback_preexisting_keep: "Choice: keep pre-existing SDM references.",
    mig_rollback_confirm: "SDM reverses only its own migration changes in YAML, dashboards and UI groups. Other edits are preserved. If the same reference was manually changed in the meantime, SDM blocks recovery to protect that change. Continue?",
    mig_rollback_preview_title: "Review before rollback",
    mig_rollback_preview_files: "Files to be restored:",
    mig_rollback_preview_mappings: "References to be reverted:",
    mig_rollback_preview_empty: "No individual entity references were recorded.",
    mig_rollback_preview_sensitive: "Configuration and dashboard contents are not displayed because backups may contain secrets or passwords. SDM rechecks file hashes immediately before restoring and blocks unexpected changes.",
    mig_rollback_success: "Original YAML, dashboard and UI group configuration restored and verified.",
    mig_rollback_failed: "Recovery was blocked or failed. Your manual edits were not overwritten.",
    mig_rollback_pending_info: "Recovery is pending and can be retried.",
    mig_rollback_partial: "Partially restored. The listed files still need recovery; the transaction remains available for another attempt.",
    mig_file_restored: "Restored",
    mig_file_already_restored: "Previously restored",
    mig_file_already_original: "Already original",
    mig_file_failed: "Not restored",
    mig_rollback_unknown: "SDM could not confirm the result. Check migration history before trying again.",
    mig_status_preparing: "Preparing backup",
    mig_status_backed_up: "Backup ready",
    mig_status_applying: "Migration running",
    mig_status_verified: "Files changed and verified",
    mig_status_rollback_pending: "Recovery pending",
    mig_status_rollback_running: "Recovery in progress",
    mig_status_rolled_back: "Rolled back",
    mig_status_failed: "Failed before changes",
    mig_error_interrupted_before_apply: "Home Assistant restarted while preparing the backup. No configuration files had been changed.",
    power_mains: "Mains",
    power_battery: "Battery",
    footer: "Smart Device Manager",
    i_mqtt_unavailable: "The MQTT integration is unavailable. Zigbee data is missing.",
    i_z2m_offline: "Zigbee2MQTT is offline.",
    i_unsupported_devices: "{count} Zigbee devices are not supported by Zigbee2MQTT.",
    i_entity_missing: "{device}: the entity no longer exists. Remove and recreate the device.",
    i_source_missing: "{device}: source {source} no longer exists. Pick another source.",
    i_no_source: "{device}: no source is available.",
    i_sources_initializing: "Sources for {logical_devices} are initializing after Home Assistant startup.",
    i_on_fallback: "{device}: the additional button source is active.",
    i_fallback_same_device: "{device}: both button sources belong to the same physical device. Choose two separate buttons.",
    dashboards: "Dashboards",
    dash_title: "Dashboards are mandatory for migration",
    dash_text: "Dashboard cards are always included. Any reference that cannot be safely updated and rolled back blocks the entire migration.",
    dash_scanned: "{n} dashboards searched",
    dash_skipped: "{n} not fully scanned; migration is blocked",
    chip_code: "in code",
    chip_template: "template",
    copy: "Copy",
    copied: "Copied: {text}",
    code_hint: "If the entity is inside code or a template, search the text for the old entity and replace it with the new one.",
    edit_source: "Change source",
    remove: "Remove",
    cancel: "Cancel",
    next: "Next",
    save: "Save",
    close: "Close",
    settings: "Settings",
    busy: "One moment…",
    flow_failed: "The dialog could not be opened.",
    submit_failed: "Saving failed.",
    created: "Logical device created.",
    updated: "Source updated.",
    removed: "Logical device removed.",
    remove_title: "Remove logical device?",
    remove_text: "{name} will be removed. The physical device is not changed.",
    remove_used: "Note: this device is still used in automations, scripts or scenes ({n}). They will stop working.",
    abort_no_buttons: "No Zigbee buttons found. Check that Zigbee2MQTT is online and wait a moment after a restart.",
    abort_no_compatible_devices: "No physical devices with supported, enabled entities were found.",
    abort_invalid_device: "The selected physical device no longer exists. Refresh the list and try again.",
    abort_device_inventory_incomplete: "Not all supported entities on this device are available. Make the device available and try again; SDM did not create anything.",
    abort_device_inventory_changed: "The entities on this device changed after review. Restart the setup to review the current capabilities. Nothing was created.",
    abort_no_supported_capabilities: "No supported capabilities were found for this device.",
    abort_device_sources_already_linked: "At least one entity from this physical device is already linked to SDM. Nothing was created to prevent duplicate links.",
    abort_device_already_configured: "This physical device has already been added as a logical SDM device.",
    abort_device_create_failed: "SDM could not save the capabilities. Nothing was created.",
    abort_other: "The action was aborted: {reason}",
    pick_entity: "Type to search by name or entity",
    step_user_title: "Add logical device",
    step_user_desc: "Choose how you want to add the logical device.",
    step_manual_title: "Manual logical device",
    step_manual_desc: "Give the device a name and choose one capability. The entity will be named SDM followed by your name.",
    step_device_title: "Select physical device",
    step_device_desc: "Select one physical Home Assistant device. SDM automatically discovers the supported entities attached to it.",
    step_device_confirm_title: "Review discovered capabilities",
    step_device_confirm_desc: "For {device_name}, SDM found these capabilities: {capability_list}. Optionally change the logical device name, then confirm to create all discovered capabilities together.",
    step_sources_title: "Link sources",
    step_sources_desc: "Choose the physical source to use. For buttons, you can optionally add a second button source. SDM never automatically switches to another physical source.",
    step_reconfigure_title: "Change source",
    step_reconfigure_desc: "Pick a different source, for example after replacing a device. The logical entity and your automations stay unchanged.",
    f_name: "Name",
    f_type: "Kind",
    f_creation_mode: "Method",
    f_device_id: "Physical device",
    f_source_primary: "Primary source",
    f_source_fallback: "Additional button source (optional)",
    f_event_map: "Action translation (optional)",
    source_hide: "Hide physical source",
    source_show: "Show physical source",
    source_hide_all: "Hide all physical sources",
    source_show_all: "Show all physical sources",
    source_hidden: "Hidden",
    source_visible: "Visible",
    source_mixed: "Partially hidden",
    source_hidden_external: "Hidden outside SDM control",
    source_hide_confirm: "Are you sure you want to hide this physical source? The entity remains active and SDM continues to use it.",
    source_hide_all_confirm: "Are you sure you want to hide all eligible physical sources of this SDM device? The entities remain active and SDM continues to use them.",
    source_visibility_failed: "The physical source visibility could not be changed.",
    f_energy_history_sources: "Additional cumulative energy history sensor per energy meter (optional)",
    h_event_map: "One line per action, for example: toggle=press. This keeps your automations working if you use a button from another brand.",
    e_required: "Enter a name.",
    e_own_entity: "Pick an entity from another device, not from Smart Device Manager itself.",
    e_same_source: "The additional button source must differ from the primary button source.",
    e_bad_event_map: "Use exactly one equals sign per line, for example source=logical.",
    e_unknown_action: "An action left of the equals sign does not exist on the selected button(s).",
    err_replacement_device_identity: "The physical identity of the old or new hardware is missing. Nothing was changed.",
    err_replacement_mixes_button: "Button actions cannot be replaced together with other capabilities. Nothing was changed.",
    err_replacement_source_mismatch: "Not all capabilities belong to the same old physical device. Nothing was changed.",
    err_replacement_unavailable: "No current replacement candidate was found for at least one capability. Nothing was changed.",
    err_replacement_ambiguous: "The replacement hardware has no unique matching entity for at least one capability. Nothing was changed.",
    err_replacement_candidate_invalid: "The selected replacement is not valid for all capabilities of this device. Nothing was changed.",
    err_replacement_shared_entity: "Multiple capabilities would use the same replacement entity. Nothing was changed.",
    err_replacement_signature: "SDM could not safely identify the old capability for future replacement. Nothing was changed.",
    err_replacement_delete_unsafe: "This capability cannot yet be safely deleted: Home Assistant does not provide a guaranteed entity-registry restore. Choose to keep it for later instead.",
    err_missing_capabilities_changed: "The list of missing capabilities has changed. Review the replacement proposal again.",
    err_missing_capabilities_choice: "Choose whether to keep or remove the missing capabilities first.",
    err_replacement_update_failed: "The replacement could not be saved completely. The original links have been restored.",
    err_replacement_rollback_failed: "Critical error: automatic restoration of the original links failed. Check the SDM links before continuing.",
    err_replacement_rollback_order: "Roll back the most recent source replacement first.",
    err_replacement_rollback_conflict: "The source configuration has changed since this replacement. Nothing was restored.",
    err_replacement_rollback_unavailable: "The previous physical source no longer exists or is unavailable. Nothing was changed.",
    err_replacement_history_not_found: "This source replacement is no longer in the recovery history.",
    err_replacement_rollback_unsupported: "Rollback of button actions is not supported yet.",
    err_replacement_generic: "The source could not be changed. Refresh the overview and check the source.",
    whole_replace: "Replace physical device", whole_delete: "Delete logical device",
    whole_replace_title: "Replace entire physical device",
    whole_delete_title: "Delete entire logical device",
  },
};

const TYPE_LABELS = {
  nl: {
    switch: "Schakelaar", light: "Lamp", cover: "Rolluik", climate: "Klimaat", fan: "Ventilator",
    lock: "Slot", binary_sensor: "Aan/uit-sensor", sensor: "Sensor", temperature: "Temperatuur",
    humidity: "Luchtvochtigheid", power: "Vermogen", energy: "Energie", button: "Knop",
  },
  en: {
    switch: "Switch", light: "Light", cover: "Cover", climate: "Climate", fan: "Fan",
    lock: "Lock", binary_sensor: "Binary sensor", sensor: "Sensor", temperature: "Temperature",
    humidity: "Humidity", power: "Power", energy: "Energy", button: "Button",
  },
};

const KIND_LABELS = {
  nl: {
    cover: "Rolluik", light: "Lamp", climate: "Klimaat", lock: "Slot", fan: "Ventilator",
    garage_door: "Garagepoort", smoke_detector: "Rookmelder", leak_sensor: "Lekdetector",
    contact_sensor: "Deur-/raamcontact", motion_sensor: "Bewegingsmelder", button: "Knop",
    smart_plug: "Slimme stekker", switch: "Schakelaar", energy_meter: "Energiemeter",
    plant_sensor: "Plantensensor", climate_sensor: "Thermometer", other: "Overig",
  },
  en: {
    cover: "Cover", light: "Light", climate: "Climate", lock: "Lock", fan: "Fan",
    garage_door: "Garage door", smoke_detector: "Smoke detector", leak_sensor: "Leak sensor",
    contact_sensor: "Contact sensor", motion_sensor: "Motion sensor", button: "Button",
    smart_plug: "Smart plug", switch: "Switch", energy_meter: "Energy meter",
    plant_sensor: "Plant sensor", climate_sensor: "Thermometer", other: "Other",
  },
};

const TYPE_ICONS = {
  switch: "mdi:toggle-switch", light: "mdi:lightbulb", cover: "mdi:window-shutter",
  climate: "mdi:thermostat", fan: "mdi:fan", lock: "mdi:lock", binary_sensor: "mdi:motion-sensor",
  sensor: "mdi:gauge", temperature: "mdi:thermometer", humidity: "mdi:water-percent",
  power: "mdi:flash", energy: "mdi:lightning-bolt", button: "mdi:gesture-tap-button",
};

const KIND_ICONS = {
  cover: "mdi:window-shutter", light: "mdi:lightbulb", climate: "mdi:thermostat", lock: "mdi:lock",
  fan: "mdi:fan", garage_door: "mdi:garage", smoke_detector: "mdi:smoke-detector",
  leak_sensor: "mdi:water-alert", contact_sensor: "mdi:door", motion_sensor: "mdi:motion-sensor",
  button: "mdi:gesture-tap-button", smart_plug: "mdi:power-plug", switch: "mdi:toggle-switch",
  energy_meter: "mdi:meter-electric", plant_sensor: "mdi:sprout", climate_sensor: "mdi:thermometer",
  other: "mdi:devices",
};

const INTEGRATION_PATH = "/config/integrations/integration/smart_device_manager";
const UNAVAILABLE = ["unavailable", "unknown", undefined, null];

const esc = (value) =>
  String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const CSS = `
:host { display: block; height: 100%; overflow-y: auto; background: var(--primary-background-color, #fafafa);
  color: var(--primary-text-color, #212121); font-family: var(--paper-font-body1_-_font-family, Roboto, sans-serif);
  --sdm-radius: var(--ha-card-border-radius, 14px); --sdm-accent: var(--primary-color, #03a9f4);
  --sdm-ok: var(--success-color, #43a047); --sdm-warn: var(--warning-color, #f9a825); --sdm-err: var(--error-color, #db4437);
  --sdm-muted: var(--secondary-text-color, #727272); --sdm-line: var(--divider-color, #e0e0e0);
  --sdm-card: var(--card-background-color, #fff); }
* { box-sizing: border-box; }
.page { max-width: 1320px; margin: 0 auto; padding: 0 20px 48px; }
header.top { display: flex; align-items: center; gap: 14px; padding: 18px 0 14px; flex-wrap: wrap; }
.menu { display: contents; }
.logo { width: 46px; height: 46px; border-radius: 12px; flex: none; }
.title h1 { margin: 0; font-size: 22px; font-weight: 600; letter-spacing: .1px; }
.title .sub { color: var(--sdm-muted); font-size: 13px; margin-top: 2px; }
.spacer { flex: 1; }
.btn { appearance: none; border: 1px solid var(--sdm-line); background: var(--sdm-card); color: inherit; font: inherit;
  font-size: 14px; padding: 9px 16px; border-radius: 999px; cursor: pointer; display: inline-flex; align-items: center; gap: 8px;
  transition: background .15s, box-shadow .15s, border-color .15s; }
.btn:hover { border-color: var(--sdm-accent); }
.btn.primary { background: var(--sdm-accent); color: var(--text-primary-color, #fff); border-color: transparent; font-weight: 500; }
.btn.primary:hover { box-shadow: 0 2px 10px rgba(0,0,0,.25); }
.btn.small { padding: 6px 12px; font-size: 13px; }
.btn.danger-text { color: var(--sdm-err); }
.btn.link { border: none; background: none; color: var(--sdm-accent); padding: 4px 6px; }
.tabs { display: flex; gap: 4px; border-bottom: 1px solid var(--sdm-line); margin-bottom: 20px; overflow-x: auto; }
.tab { appearance: none; background: none; border: none; font: inherit; font-size: 15px; color: var(--sdm-muted); padding: 12px 18px;
  cursor: pointer; border-bottom: 3px solid transparent; white-space: nowrap; display: flex; align-items: center; gap: 8px; }
.tab:hover { color: var(--primary-text-color); }
.tab.on { color: var(--sdm-accent); border-bottom-color: var(--sdm-accent); font-weight: 600; }
.count { background: var(--sdm-line); color: var(--primary-text-color); border-radius: 999px; font-size: 12px; padding: 1px 8px; font-weight: 500; }
.card { background: var(--sdm-card); border: 1px solid var(--sdm-line); border-radius: var(--sdm-radius); padding: 18px;
  box-shadow: var(--ha-card-box-shadow, 0 1px 3px rgba(0,0,0,.06)); }
.grid { display: grid; gap: 16px; }
.kpis { grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); margin-bottom: 20px; }
.kpi { display: flex; gap: 14px; align-items: center; }
.kpi .bubble { width: 48px; height: 48px; border-radius: 14px; display: grid; place-items: center; flex: none;
  background: color-mix(in srgb, var(--c, var(--sdm-accent)) 16%, transparent); color: var(--c, var(--sdm-accent)); }
.kpi .num { font-size: 30px; font-weight: 600; line-height: 1.05; }
.kpi .lbl { font-size: 14px; color: var(--sdm-muted); margin-top: 3px; }
.kpi .sub { font-size: 12px; color: var(--sdm-muted); }
.two { grid-template-columns: 3fr 2fr; }
@media (max-width: 900px) { .two { grid-template-columns: 1fr; } }
h2 { font-size: 16px; font-weight: 600; margin: 0 0 12px; }
.row { display: flex; gap: 10px; align-items: flex-start; padding: 10px 0; border-top: 1px solid var(--sdm-line); font-size: 14px; }
.row:first-of-type { border-top: none; }
.dot { width: 10px; height: 10px; border-radius: 50%; margin-top: 5px; flex: none; background: var(--c, var(--sdm-muted)); }
.ok { --c: var(--sdm-ok); } .warn { --c: var(--sdm-warn); } .err { --c: var(--sdm-err); } .info { --c: var(--sdm-accent); }
.allok { display: flex; gap: 12px; align-items: center; color: var(--sdm-ok); font-size: 15px; padding: 6px 0; }
.muted { color: var(--sdm-muted); } .small { font-size: 13px; }
.chips { display: flex; flex-wrap: wrap; gap: 8px; }
.capability-row { display: flex; align-items: flex-start; flex-wrap: wrap; gap: 6px; min-width: 0; }
.capability-values { display: flex; flex: 1 1 220px; flex-wrap: wrap; align-items: flex-start; gap: 6px; min-width: 0; }
.capability-values .chip { flex: 0 0 auto; max-width: 100%; white-space: nowrap; }
.chip { display: inline-flex; align-items: center; gap: 6px; background: color-mix(in srgb, var(--c, var(--sdm-muted)) 14%, transparent);
  color: var(--c, var(--primary-text-color)); border-radius: 999px; padding: 3px 11px; font-size: 12.5px; font-weight: 500; white-space: nowrap; }
.chip.neutral { color: var(--primary-text-color); --c: var(--sdm-muted); }
button.chip { border: none; font: inherit; font-size: 13px; cursor: pointer; padding: 6px 14px; }
button.chip.on { background: var(--sdm-accent); color: var(--text-primary-color, #fff); }
.toolbar { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; margin-bottom: 16px; }
.search { flex: 1; min-width: 200px; max-width: 360px; font: inherit; font-size: 14px; padding: 9px 14px; border-radius: 999px;
  border: 1px solid var(--sdm-line); background: var(--sdm-card); color: inherit; outline: none; }
.search:focus { border-color: var(--sdm-accent); }
.devices { grid-template-columns: repeat(auto-fill, minmax(340px, 1fr)); }
.dev { display: flex; flex-direction: column; gap: 14px; }
.dev .head { display: flex; gap: 12px; align-items: flex-start; }
.dev .bubble { width: 44px; height: 44px; border-radius: 12px; display: grid; place-items: center; flex: none;
  background: color-mix(in srgb, var(--c, var(--sdm-accent)) 16%, transparent); color: var(--c, var(--sdm-accent)); }
.dev .name { font-size: 16px; font-weight: 600; }
.dev .eid { font-size: 12px; color: var(--sdm-muted); font-family: ui-monospace, Menlo, Consolas, monospace; cursor: pointer; overflow-wrap: anywhere; }
.dev .eid:hover { color: var(--sdm-accent); }
.dev .now { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; }
.dev .val { font-size: 24px; font-weight: 600; }
.src { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; padding: 8px 10px; border-radius: 10px; background: color-mix(in srgb, var(--sdm-muted) 8%, transparent); font-size: 13px; }
.src + .src { margin-top: 6px; }
.src .role { color: var(--sdm-muted); width: 82px; flex: none; }
.src .id { flex: 1 1 120px; min-width: 0; overflow-wrap: anywhere; cursor: pointer; }
.src .btn { flex: 0 0 auto; white-space: nowrap; }
.src > .chip.warn { flex: 0 0 auto; white-space: nowrap; }
.source-panel { min-width: 0; }
.source-toggle { width: 100%; display: flex; align-items: center; gap: 8px; padding: 7px 9px; border: 1px solid var(--sdm-line); border-radius: 9px; background: color-mix(in srgb, var(--sdm-muted) 6%, transparent); color: inherit; text-align: left; cursor: pointer; }
.source-toggle-label { flex: none; font-size: 12px; font-weight: 600; }
.source-summary { display: flex; align-items: center; flex: 1; min-width: 0; gap: 5px; overflow-x: auto; scrollbar-width: thin; }
.source-summary-item { display: inline-flex; align-items: center; gap: 5px; min-width: 0; max-width: 190px; padding: 2px 5px; border-radius: 999px; background: color-mix(in srgb, var(--sdm-muted) 9%, transparent); white-space: nowrap; }
.source-summary-name { min-width: 0; max-width: 112px; overflow: hidden; text-overflow: ellipsis; font-size: 11px; }
.source-summary-item .chip { flex: none; font-size: 10px; padding: 2px 5px; }
.source-details { margin-top: 6px; }
.source-actions { display: flex; flex-wrap: wrap; gap: 6px; padding: 3px 8px 0; }
.source-ignore-action { font-size: 11px; }
.source-toggle:focus-visible { outline: 2px solid var(--sdm-accent); outline-offset: 2px; }
.function-toggle { margin-top: 8px; }
.function-summary { display: flex; flex: 1; min-width: 0; flex-wrap: wrap; align-items: center; gap: 5px; }
.function-summary-item { display: inline-flex; align-items: center; gap: 5px; max-width: 190px; padding: 3px 7px; border-radius: 999px; background: color-mix(in srgb, var(--sdm-muted) 9%, transparent); font-size: 11px; }
.function-summary-name { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.function-details { margin-top: 8px; }
.logical-parent-group > .head { margin-bottom: 4px; }

.capability-source { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; }
.capability-source .id { min-width: 0; overflow-wrap: anywhere; }
.capability-source .btn { white-space: nowrap; flex: none; }
@media (max-width: 520px) { .src { flex-wrap: wrap; } .src .role { width: 100%; } }
@media (max-width: 380px) { .capability-source { grid-template-columns: minmax(0, 1fr); } .capability-source .btn { justify-self: start; } }
.src .id:hover { color: var(--sdm-accent); }
.sec { font-size: 12px; text-transform: uppercase; letter-spacing: .6px; color: var(--sdm-muted); margin-bottom: 8px; font-weight: 600; }
.bar { height: 8px; border-radius: 999px; background: var(--sdm-line); overflow: hidden; }
.bar > i { display: block; height: 100%; border-radius: 999px; background: var(--sdm-ok); }
.use { font-size: 13px; }
.use ul { list-style: none; margin: 8px 0 0; padding: 0; }
.use li { display: flex; justify-content: space-between; gap: 10px; padding: 6px 0; border-top: 1px solid var(--sdm-line); }
.use .grp { font-size: 12px; text-transform: uppercase; letter-spacing: .5px; color: var(--sdm-muted); margin-top: 10px; }
.foot { display: flex; gap: 8px; flex-wrap: wrap; margin-top: auto; }
table { width: 100%; border-collapse: collapse; font-size: 14px; }
th { text-align: left; font-size: 12px; text-transform: uppercase; letter-spacing: .5px; color: var(--sdm-muted); padding: 10px 12px; border-bottom: 1px solid var(--sdm-line); white-space: nowrap; }
td { padding: 11px 12px; border-bottom: 1px solid var(--sdm-line); vertical-align: top; }
tr:last-child td { border-bottom: none; }
.tablewrap { overflow-x: auto; padding: 4px 8px; }
.name-cell { font-weight: 500; }
.empty { text-align: center; padding: 48px 16px; color: var(--sdm-muted); }
.progress-big { display: flex; gap: 24px; align-items: center; flex-wrap: wrap; }
.ring { width: 110px; height: 110px; border-radius: 50%; display: grid; place-items: center; flex: none;
  background: conic-gradient(var(--sdm-ok) calc(var(--p) * 1%), var(--sdm-line) 0); }
.ring span { width: 84px; height: 84px; border-radius: 50%; background: var(--sdm-card); display: grid; place-items: center; font-size: 22px; font-weight: 600; }
.todo { border-top: 1px solid var(--sdm-line); padding: 12px 0; display: flex; justify-content: space-between; gap: 12px; align-items: center; flex-wrap: wrap; }
.todo:first-of-type { border-top: none; }
.mig-device-group { border: 1px solid var(--sdm-line); border-radius: 12px; overflow: hidden; margin-top: 10px; }
.mig-device-head { display: flex; align-items: center; gap: 8px; padding: 10px 12px; background: color-mix(in srgb, var(--sdm-muted) 5%, transparent); }
.mig-device-toggle { appearance: none; border: 0; background: transparent; color: inherit; font: inherit; cursor: pointer; display: flex; align-items: center; gap: 9px; flex: 1; min-width: 0; text-align: left; padding: 3px 0; }
.mig-device-toggle:hover .mig-device-name { color: var(--sdm-accent); }
.mig-device-name { font-weight: 600; overflow-wrap: anywhere; }
.mig-device-caret { color: var(--sdm-muted); display: inline-flex; }
.mig-device-head .btn.icon-only { padding: 6px 9px; flex: none; }
.mig-device-items { padding: 0 12px 4px; }
.mig-device-item { border-top: 1px solid var(--sdm-line); padding: 11px 0; display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }
.mig-device-item:first-child { border-top: none; }
.mig-device-item > div:first-child { min-width: 0; flex: 1; }
.mig-device-item .chips { align-items: center; }

.state[data-state="unavailable"], .state[data-state="unknown"] { color: var(--sdm-err); }
.loading, .error { text-align: center; padding: 80px 16px; color: var(--sdm-muted); }
.error { color: var(--sdm-err); }
.switch { position: relative; display: inline-block; width: 46px; height: 26px; flex: none; }
.switch input { opacity: 0; width: 0; height: 0; position: absolute; }
.switch span { position: absolute; inset: 0; background: var(--sdm-line); border-radius: 999px; cursor: pointer; transition: background .2s; }
.switch span::before { content: ""; position: absolute; width: 20px; height: 20px; left: 3px; top: 3px; background: #fff; border-radius: 50%;
  transition: transform .2s; box-shadow: 0 1px 3px rgba(0,0,0,.3); }
.switch input:checked + span { background: var(--sdm-accent); }
.switch input:checked + span::before { transform: translateX(20px); }
.switch input:focus-visible + span { outline: 2px solid var(--sdm-accent); outline-offset: 2px; }
.switchrow { display: flex; gap: 16px; align-items: center; justify-content: space-between; }
.overlay { position: fixed; inset: 0; background: rgba(0,0,0,.5); display: grid; place-items: center; z-index: 20; padding: 16px; }
.dialog { background: var(--sdm-card); border-radius: 18px; padding: 24px; width: min(520px, 100%); max-height: 92vh; overflow-y: auto;
  box-shadow: 0 12px 40px rgba(0,0,0,.35); }
.rollback-artifacts-overlay { position: fixed; inset: 0; z-index: 1000; display: grid; place-items: center;
  overflow-y: auto; overscroll-behavior: contain; padding: 16px; background: rgba(0,0,0,.5); }
.rollback-artifacts-dialog { display: flex; flex-direction: column; width: min(520px, 100%);
  max-height: min(92vh, 680px); max-height: min(92dvh, 680px); overflow: hidden; padding: 0; }
.rollback-artifacts-content { min-height: 0; flex: 1 1 auto; overflow-y: auto; overscroll-behavior: contain;
  -webkit-overflow-scrolling: touch; padding: 24px 24px 12px; }
.rollback-artifacts-actions { flex: 0 0 auto; display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px;
  padding: 12px 24px 20px; border-top: 1px solid var(--sdm-line); background: var(--sdm-card); }
.rollback-artifacts-actions .btn { flex: 1 1 130px; justify-content: center; white-space: normal; }
@media (max-width: 600px) {
  .rollback-artifacts-overlay { padding: 12px; }
  .rollback-artifacts-dialog { max-height: calc(100vh - 24px); max-height: calc(100dvh - 24px); }
  .rollback-artifacts-content { padding: 18px 16px 10px; }
  .rollback-artifacts-actions { padding: 10px 16px 16px; }
  .rollback-artifacts-actions .btn { flex-basis: 100%; }
}
.logical-delete-dialog { display: flex; flex-direction: column; max-height: min(92vh, 900px); overflow: hidden; padding: 0; }
.logical-delete-content { min-height: 0; flex: 1 1 auto; overflow-y: auto; overscroll-behavior: contain;
  -webkit-overflow-scrolling: touch; padding: 24px 24px 12px; }
.logical-delete-dialog .dlg-foot { flex: 0 0 auto; position: sticky; bottom: 0; margin: 0; padding: 12px 24px 20px;
  border-top: 1px solid var(--sdm-line); background: var(--sdm-card); flex-wrap: wrap; gap: 8px; }
.logical-delete-dialog .dlg-foot .btn { flex: 1 1 180px; justify-content: center; }
@media (max-width: 600px) {
  .logical-delete-dialog { max-height: calc(100vh - 32px); max-height: calc(100dvh - 32px); }
  .logical-delete-content { padding: 18px 16px 10px; }
  .logical-delete-dialog .dlg-foot { padding: 10px 16px 16px; }
  .logical-delete-dialog .dlg-foot .btn { flex-basis: 100%; }
}
.dialog h2 { font-size: 20px; margin: 0 0 6px; }
.dialog .desc { color: var(--sdm-muted); font-size: 14px; margin: 0 0 18px; }
.field { margin-bottom: 16px; }
.field label { display: block; font-size: 13px; font-weight: 600; margin-bottom: 6px; }
.field .help { font-size: 12px; color: var(--sdm-muted); margin-top: 5px; }
.source-visibility-switch {
  appearance: none; -webkit-appearance: none; position: relative; display: inline-flex;
  align-items: center; width: 42px; height: 24px; padding: 2px; margin: 0;
  border: 1px solid var(--sdm-line); border-radius: 999px;
  background: var(--sdm-line); cursor: pointer; flex: 0 0 auto;
  transition: background .15s ease, border-color .15s ease;
}
.source-visibility-switch::before {
  content: ""; display: block; width: 18px; height: 18px; border-radius: 50%;
  background: var(--primary-background-color, #fff);
  box-shadow: 0 1px 3px rgba(0, 0, 0, .25); transition: transform .15s ease;
}
.source-visibility-switch[aria-checked="true"],
.source-visibility-switch[data-mixed="true"] { background: var(--sdm-accent); border-color: var(--sdm-accent); }
.source-visibility-switch[aria-checked="true"]::before { transform: translateX(18px); }
.source-visibility-switch[data-mixed="true"]::before { transform: translateX(9px); }
.source-visibility-switch:focus-visible { outline: 2px solid var(--sdm-accent); outline-offset: 2px; }
.source-visibility-control { display: inline-flex; align-items: center; gap: 7px; margin-left: auto; }
.inp { width: 100%; font: inherit; font-size: 14px; padding: 10px 12px; border-radius: 10px; border: 1px solid var(--sdm-line);
  background: var(--primary-background-color, #fafafa); color: inherit; outline: none; }
.inp:focus { border-color: var(--sdm-accent); }
select.inp { appearance: auto; -webkit-appearance: menulist; min-height: 44px; touch-action: manipulation; }
.field { position: relative; }
.entity-select-trigger { display: flex; align-items: center; justify-content: space-between; gap: 12px; min-height: 48px; text-align: left; cursor: pointer; touch-action: manipulation; }
.entity-select-trigger .value { min-width: 0; overflow-wrap: anywhere; }
.entity-select-trigger .chevron { flex: none; color: var(--sdm-muted); }
.entity-select-menu { margin-top: 6px; border: 1px solid var(--sdm-line); border-radius: 10px; background: var(--sdm-card); max-height: 38vh; overflow-y: auto; overscroll-behavior: contain; -webkit-overflow-scrolling: touch; }
.entity-select-search { position: sticky; top: 0; z-index: 1; width: 100%; border: 0; border-bottom: 1px solid var(--sdm-line); border-radius: 0; background: var(--sdm-card); }
.entity-select-option { display: block; width: 100%; min-height: 44px; padding: 10px 12px; border: 0; border-bottom: 1px solid var(--sdm-line); background: transparent; color: inherit; font: inherit; font-size: 14px; text-align: left; overflow-wrap: anywhere; cursor: pointer; touch-action: manipulation; }
.entity-select-option[hidden] { display: none !important; }
.entity-select-option:last-child { border-bottom: 0; }
.entity-select-option[aria-selected="true"] { background: color-mix(in srgb, var(--sdm-accent) 14%, transparent); font-weight: 600; }
.entity-select-option:focus-visible, .entity-select-trigger:focus-visible { outline: 2px solid var(--sdm-accent); outline-offset: -2px; }
textarea.inp { min-height: 88px; resize: vertical; font-family: ui-monospace, Menlo, Consolas, monospace; }
.ferr { color: var(--sdm-err); font-size: 13px; margin-top: 6px; }
.field.bad .inp { border-color: var(--sdm-err); }
.dlg-foot { display: flex; gap: 10px; justify-content: flex-end; margin-top: 8px; }
.btn.danger { background: var(--sdm-err); color: #fff; border-color: transparent; }
.btn[disabled] { opacity: .55; cursor: default; }
.banner { padding: 10px 12px; border-radius: 10px; font-size: 13px; margin-bottom: 14px;
  background: color-mix(in srgb, var(--c, var(--sdm-muted)) 14%, transparent); color: var(--c); }
.toast { position: fixed; left: 50%; bottom: 28px; transform: translateX(-50%); background: #323232; color: #fff; padding: 12px 20px;
  border-radius: 12px; font-size: 14px; box-shadow: 0 6px 24px rgba(0,0,0,.35); z-index: 30; display: none; }
.toast.on { display: block; }
footer.f { margin-top: 28px; text-align: center; font-size: 12px; color: var(--sdm-muted); }
`;

class SdmPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._tab = this._readSavedTab();
    this._filter = { logical: "all", zigbee: "all" };
    this._logFilters = { type: "all", severity: "all", device: "", from: "", to: "" };
    this._search = { logical: "", zigbee: "" };
    this._expanded = new Set();
    this._data = null;
    this._error = false;
    this._lastHtml = "";
    this._built = false;
    this._dlg = null;
    this._loadInFlight = false;
    this._loadQueued = false;
    this._loadQueuedForceRefresh = false;
    this._loadRetryTimer = null;
    this._loadRetryAttempt = 0;
    this._migrationBadgeLoaded = false;
    this._migrationBadgeCount = 0;
    this._logbookLimit = 100;
    this._recoveryHistoryLimit = 100;
    this._hasConnectedOnce = false;
    this._wasPanelRouteActive = false;
    this._onLocationChanged = null;
    this._onPopState = null;
    this._onVisibilityChange = null;
    this._startupRefreshTimer = null;
    this._configUpdateTimer = null;
    this._configEventSubscription = null;
    this._configEventSubscriptionPending = false;
  }

  // ---------------------------------------------------------------- Home Assistant
  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    this._lang = (hass.language || "en").startsWith("nl") ? "nl" : "en";
    if (first) {
      this._build();
      this._load();
    } else {
      this._scheduleRender();
    }
    this._ensureConfigUpdateSubscription();
    if (this._menu) this._menu.hass = hass;
  }
  set narrow(value) {
    this._narrow = value;
    if (this._menu) this._menu.narrow = value;
  }
  set panel(value) {
    this._panel = value;
    const logo = value && value.config && value.config.logo;
    if (logo && this._logoEl) this._logoEl.src = logo;
  }
  connectedCallback() {
    this._consumeFlowErrorNotice();
    this._ensureConfigUpdateSubscription();
    // Firefox and other browsers may suspend background-tab work. When the
    // user returns, refresh the snapshot so a rejected/stale WebSocket request
    // does not leave the panel stuck on its deferred-load error.
    this._onVisibilityChange = () => {
      if (
        document.visibilityState === "visible"
        && this._hass
        && this._isPanelRouteActive()
      ) {
        void this._load(true, true);
      }
    };
    document.addEventListener("visibilitychange", this._onVisibilityChange);
    // Home Assistant may emit location-changed before the browser location
    // has been committed. Check both immediately and on the next task so
    // route transitions are detected regardless of event ordering.
    this._wasPanelRouteActive = this._isPanelRouteActive();
    this._onLocationChanged = () => {
      const syncRoute = () => {
        this._routeCheckTimer = null;
        const active = this._isPanelRouteActive();
        if (active && !this._wasPanelRouteActive && this._hass) {
          void this._load(true, true);
        }
        this._wasPanelRouteActive = active;
      };
      syncRoute();
      if (this._routeCheckTimer) window.clearTimeout(this._routeCheckTimer);
      this._routeCheckTimer = window.setTimeout(syncRoute, 0);
    };
    this._onPopState = this._onLocationChanged;
    window.addEventListener("location-changed", this._onLocationChanged);
    window.addEventListener("popstate", this._onPopState);
    if (this._hasConnectedOnce && this._hass) void this._load(true, true);
    this._hasConnectedOnce = true;
  }
  disconnectedCallback() {
    this._stopConfigUpdateSubscription();
    if (this._onVisibilityChange) {
      document.removeEventListener("visibilitychange", this._onVisibilityChange);
      this._onVisibilityChange = null;
    }
    if (this._startupRefreshTimer) {
      window.clearTimeout(this._startupRefreshTimer);
      this._startupRefreshTimer = null;
    }
    if (this._loadRetryTimer) {
      window.clearTimeout(this._loadRetryTimer);
      this._loadRetryTimer = null;
    }
    if (this._onLocationChanged) {
      window.removeEventListener("location-changed", this._onLocationChanged);
      if (this._onPopState) window.removeEventListener("popstate", this._onPopState);
      this._onLocationChanged = null;
      this._onPopState = null;
    }
    if (this._routeCheckTimer) {
      window.clearTimeout(this._routeCheckTimer);
      this._routeCheckTimer = null;
    }
  }
  _ensureConfigUpdateSubscription() {
    const connection = this._hass?.connection;
    if (!connection?.subscribeEvents || this._configEventSubscription || this._configEventSubscriptionPending) return;
    this._configEventSubscriptionPending = true;
    Promise.resolve(connection.subscribeEvents(() => {
      if (!this._isPanelRouteActive()) return;
      if (this._configUpdateTimer) window.clearTimeout(this._configUpdateTimer);
      this._configUpdateTimer = window.setTimeout(() => {
        this._configUpdateTimer = null;
        if (this.isConnected && this._isPanelRouteActive()) void this._load(true, true);
      }, 350);
    }, "sdm_config_updated")).then((unsubscribe) => {
      this._configEventSubscriptionPending = false;
      if (this.isConnected && this._hass?.connection === connection) {
        this._configEventSubscription = unsubscribe;
      } else if (typeof unsubscribe === "function") {
        unsubscribe();
      }
    }).catch(() => {
      this._configEventSubscriptionPending = false;
    });
  }
  _stopConfigUpdateSubscription() {
    if (this._configUpdateTimer) window.clearTimeout(this._configUpdateTimer);
    this._configUpdateTimer = null;
    if (typeof this._configEventSubscription === "function") {
      try { this._configEventSubscription(); } catch (e) { /* verbinding kan al gesloten zijn */ }
    }
    this._configEventSubscription = null;
  }
  _scheduleStartupRefresh(data) {
    if (this._startupRefreshTimer) {
      window.clearTimeout(this._startupRefreshTimer);
      this._startupRefreshTimer = null;
    }
    const initializing = Array.isArray(data?.issues)
      && data.issues.some((item) => item.code === "sources_initializing");
    if (!initializing) return;
    const remaining = Number.isFinite(Number(data.startup_grace_remaining))
      ? Math.max(0, Number(data.startup_grace_remaining))
      : 180;
    this._startupRefreshTimer = window.setTimeout(() => {
      this._startupRefreshTimer = null;
      if (this.isConnected && this._isPanelRouteActive()) void this._load(true, true);
    }, remaining * 1000 + 150);
  }
  _isPanelRouteActive() {
    const path = window.location?.pathname || "";
    const configuredPath = this._panel?.config?.url_path;
    const panelPath = configuredPath
      ? `/${String(configuredPath).replace(/^\/+/, "")}`
      : "/smart-device-manager";
    return path === panelPath || path.startsWith(`${panelPath}/`);
  }

  // ---------------------------------------------------------------- helpers
  _readSavedTab() {
    try {
      const saved = window.sessionStorage?.getItem("sdm-panel-tab");
      return ["overview", "logical", "history", "zigbee", "migration", "groups", "logbook", "recovery"].includes(saved)
        ? saved : "overview";
    } catch (e) {
      return "overview";
    }
  }
  _saveTab() {
    try { window.sessionStorage?.setItem("sdm-panel-tab", this._tab); } catch (e) { /* opslag is optioneel */ }
  }
  _flowErrorText(error) {
    const message = String(
      error?.message
      || error?.data?.message
      || error?.body?.message
      || error
      || "Onbekende fout"
    ).replace(/\s+/g, " ").trim();
    const status = error?.status_code || error?.status;
    return (status ? `HTTP ${status}: ` : "") + (message || "Onbekende fout").slice(0, 500);
  }
  _consumeFlowErrorNotice() {
    try {
      const saved = window.sessionStorage?.getItem("sdm-panel-flow-error");
      if (!saved) return;
      // Keep the notice in session storage until the user explicitly dismisses
      // it; the panel can be disconnected and recreated during HA navigation.
      this._flowErrorNotice = String(saved).slice(0, 600);
      if (this._built) this._renderContent();
    } catch (e) { /* sessieopslag is optioneel */ }
  }
  _restoreFlowLocation() {
    let target = this._flowReturnPath;
    this._flowReturnPath = null;
    try {
      target = target || window.sessionStorage?.getItem("sdm-panel-return-path");
    } catch (e) { /* sessieopslag is optioneel */ }
    if (!target) return;

    const currentPath = () =>
      `${window.location.pathname}${window.location.search}${window.location.hash}`;
    let active = true;
    let guardTimer = null;
    const routeCheckTimers = new Set();
    const cleanup = () => {
      if (!active) return;      active = false;
      if (guardTimer !== null) window.clearTimeout(guardTimer);
      for (const timer of routeCheckTimers) window.clearTimeout(timer);
      routeCheckTimers.clear();
      window.removeEventListener("location-changed", onLocationChanged);
      window.removeEventListener("popstate", onLocationChanged);
      window.removeEventListener("pointerdown", onUserNavigation, true);
    };
    const restore = (forceRouteSync = false) => {
      if (!active) return;
      if (currentPath() !== target) {
        this._navigate(target);
      } else if (forceRouteSync) {
        // The URL can already point at SDM while HA's internal route/rendered
        // panel is stale (for example, the default dashboard is still visible).
        // Re-emit HA's route signal without changing history or adding an entry.
        window.dispatchEvent(new CustomEvent("location-changed", {
          detail: { replace: true },
        }));
      }
    };
    const scheduleRestore = () => {
      const timer = window.setTimeout(() => {
        routeCheckTimers.delete(timer);
        restore();
      }, 0);
      routeCheckTimers.add(timer);
    };

    // Home Assistant kan na het antwoord van de subentry-flow zelf nog een
    // routewijziging uitvoeren (bijvoorbeeld naar het startdashboard). Houd
    // daarom tijdelijk toezicht op HA- en browsergeschiedenisnavigatie.
    const onLocationChanged = () => {
      // HA can emit route events before the browser location is committed.
      restore();
      scheduleRestore();
    };
    const onUserNavigation = (event) => {
      // HA renders selector popovers and dialogs outside this custom element.
      // Their pointer events are not navigation and must not cancel the guard.
      const path = event.composedPath?.() || [];
      if (path.includes(this)) return;
      const anchor = path.find((node) => node?.tagName === "A" && node.getAttribute?.("href"));
      const sidebarNavigation = path.some((node) => node?.localName === "ha-sidebar");
      if (!anchor && !sidebarNavigation) return;
      const href = anchor?.getAttribute("href");
      if (href && (href === target || href.startsWith(target + "/"))) return;
      cleanup();
      try {
        window.sessionStorage?.removeItem("sdm-panel-return-path");
        window.sessionStorage?.removeItem("sdm-panel-return-tab");
      } catch (e) { /* opslag is optioneel */ }
    };
    window.addEventListener("location-changed", onLocationChanged);
    window.addEventListener("popstate", onLocationChanged);
    window.addEventListener("pointerdown", onUserNavigation, true);
    restore(true);

    // Keep the guard long enough to catch HA's delayed post-flow redirect,
    // but never override a subsequent navigation initiated outside SDM.
    guardTimer = window.setTimeout(() => {
      restore();
      cleanup();
      try {
        window.sessionStorage?.removeItem("sdm-panel-return-path");
        window.sessionStorage?.removeItem("sdm-panel-return-tab");
      } catch (e) { /* opslag is optioneel */ }
    }, 8000);
  }
  t(key, vars = {}) {
    const text = (I18N[this._lang] || I18N.en)[key] ?? I18N.en[key] ?? key;
    return text.replace(/\{(\w+)\}/g, (_, name) => (vars[name] !== undefined ? vars[name] : `{${name}}`));
  }
  typeLabel(type) { return (TYPE_LABELS[this._lang] || TYPE_LABELS.en)[type] || type; }
  kindLabel(kind) { return (KIND_LABELS[this._lang] || KIND_LABELS.en)[kind] || kind; }
  icon(name, size = 24) { return `<ha-icon icon="${esc(name)}" style="--mdc-icon-size:${size}px"></ha-icon>`; }

  _state(entityId) { return this._hass && this._hass.states ? this._hass.states[entityId] : undefined; }
  _isUp(entityId) {
    const s = this._state(entityId);
    return !!s && !UNAVAILABLE.includes(s.state);
  }
  _format(entityId) {
    const s = this._state(entityId);
    if (!s) return this.t("missing");
    if (s.state === "unavailable") return this.t("unavailable");
    if (s.state === "unknown") return this.t("unknown");
    if (this._hass.formatEntityState) {
      try { return this._hass.formatEntityState(s); } catch (e) { /* val terug op onderstaande */ }
    }
    const unit = s.attributes && s.attributes.unit_of_measurement;
    return unit ? `${s.state} ${unit}` : s.state;
  }
  /** Eerste beschikbare bron (primair gaat voor), live bepaald. */
  _activeSource(device) {
    if (device.platform === "event") return null;
    return device.sources.find((s) => s.kind === "entity" && this._isUp(s.id)) || null;
  }
  _deviceStatus(device) {
    if (device.platform === "event") return { cls: "info", text: this.t("st_button") };
    const active = this._activeSource(device);
    if (!active) return { cls: "err", text: this.t("st_down") };
    if (active.role === "fallback") return { cls: "warn", text: this.t("st_fallback") };
    return { cls: "ok", text: this.t("st_ok") };
  }
  /** Voeg dashboardtreffers altijd toe: dashboards zijn verplicht. */
  _usage(usage, hits) {
    if (!hits || !hits.length) return usage;
    const items = hits.map((h) => ({
      entity_id: `dash:${h.dashboard}:${h.view_index}:${h.location}`,
      name: [h.dashboard_title, h.view_title, h.card_name || h.card_type].filter(Boolean).join(" › "),
      edit: h.edit,
      in_code: h.in_code,
      in_template: false,
    }));
    return { total: usage.total + items.length, items: { ...usage.items, dashboards: items } };
  }
  _srcUsage(src) { return this._usage(src.usage, src.dashboards); }
  _devUsage(dev) { return this._usage(dev.usage, dev.dashboards); }
  _chips(item) {
    return `${item.in_code ? `<span class="chip warn">${this.t("chip_code")}</span>` : ""}${item.in_template ? `<span class="chip warn">${this.t("chip_template")}</span>` : ""}`;
  }
  _usageLists(usage) {
    const groups = ["automations", "scripts", "scenes", "groups", "dashboards"];
    return groups.filter((g) => usage.items && usage.items[g] && usage.items[g].length).map((g) => [g, usage.items[g]]);
  }

  // ---------------------------------------------------------------- navigatie en acties
  _navigate(path) {
    // Let Home Assistant perform the navigation. Its navigate() helper keeps
    // private route/history bookkeeping (including popstate tracking and
    // unsaved-change guards) in sync; reproducing pushState + location-changed
    // here updates the URL but bypasses that internal state.
    const anchor = document.createElement("a");
    anchor.href = path;
    anchor.style.display = "none";
    document.body.appendChild(anchor);
    try {
      anchor.dispatchEvent(new MouseEvent("click", {
        bubbles: true,
        cancelable: true,
        composed: true,
        button: 0,
        view: window,
      }));
    } finally {
      anchor.remove();
    }
  }
  _moreInfo(entityId) {
    this.dispatchEvent(new CustomEvent("hass-more-info", { bubbles: true, composed: true, detail: { entityId } }));
  }

  _overviewRequestOptions() {
    const tab = this._tab || "overview";
    const includeDiscovery = tab === "migration" || tab === "groups";
    const includeLogicalDetails = includeDiscovery
      || tab === "logical"
      || tab === "history";
    const includeLogbook = tab === "logbook" || tab === "recovery";
    return {
      include_discovery: includeDiscovery,
      include_logical_details: includeLogicalDetails,
      include_logbook: includeLogbook,
    };
  }

  _mergeOverviewData(data, requestOptions) {
    const previous = this._data;
    if (!previous) return data;

    const merged = { ...previous, ...data };
    if (!requestOptions.include_discovery && previous.discovery_loaded === true) {
      for (const key of [
        "dashboards",
        "dashboard_entity_references",
        "configuration_discovery",
        "yaml_migration_plan",
        "ui_group_helpers",
      ]) {
        merged[key] = previous[key];
      }
      merged.discovery_loaded = true;
    }
    if (!requestOptions.include_logical_details && previous.logical_details_loaded === true) {
      merged.logical_devices = previous.logical_devices;
      merged.logical_details_loaded = true;
    }
    if (!requestOptions.include_logbook && previous.logbook_loaded === true) {
      merged.sdm_log_events = previous.sdm_log_events;
      merged.logbook_loaded = true;
    }
    if (
      !requestOptions.include_discovery
      && !requestOptions.include_logical_details
      && !requestOptions.include_logbook
    ) {
      merged.migration_recovery = previous.migration_recovery;
    }
    return merged;
  }

  async _load(silent = false, forceRefresh = false) {
    if (!this._hass) return;
    if (this._loadRetryTimer) {
      window.clearTimeout(this._loadRetryTimer);
      this._loadRetryTimer = null;
    }
    // Coalesce requests while the active tab's required data is loading.
    if (this._loadInFlight) {
      // A periodic refresh must not queue behind an already-running full
      // inventory request. A deliberate post-change refresh may still queue.
      if (
        silent
        && !forceRefresh
        && this._tab === "overview"
      ) return;
      if (!this._loadQueued) {
        this._loadQueued = true;
        this._loadQueuedSilent = silent;
        this._loadQueuedForceRefresh = forceRefresh;
      } else {
        // A visible refresh takes precedence over a silent queued refresh.
        this._loadQueuedSilent = this._loadQueuedSilent && silent;
        this._loadQueuedForceRefresh = this._loadQueuedForceRefresh || forceRefresh;
      }
      return;
    }
    this._loadInFlight = true;
    const requestId = (this._loadRequestId || 0) + 1;
    this._loadRequestId = requestId;
    this._deferredLoadError = false;
    if (!silent) { this._loading = true; this._renderAll(); }
    const requestOptions = this._overviewRequestOptions();
    const fetchStarted = performance.now();
    let fetchMs = 0;
    let payloadBytes = 0;
    let payloadMeasureMs = 0;
    try {
      const data = await this._hass.callWS({
        type: "smart_device_manager/overview",
        ...requestOptions,
      });
      fetchMs = performance.now() - fetchStarted;
      if (requestId !== this._loadRequestId) return;
      const measureStarted = performance.now();
      payloadBytes = new TextEncoder().encode(JSON.stringify(data)).length;
      payloadMeasureMs = performance.now() - measureStarted;
      this._data = this._mergeOverviewData(data, requestOptions);
      this._scheduleStartupRefresh(this._data);
      if (this._data.discovery_loaded === true) {
        const migrationGroups = this._migrationPhysicalGroups();
        this._migrationBadgeCount = migrationGroups.physical.length + migrationGroups.logical.length;
        this._migrationBadgeLoaded = true;
      } else {
        this._migrationBadgeLoaded = false;
      }
      this._error = false;
      this._logbookError = false;
      this._deferredLoadError = false;
      this._loadRetryAttempt = 0;
    } catch (e) {
      fetchMs = performance.now() - fetchStarted;
      if (requestId !== this._loadRequestId) return;
      if (requestOptions.include_logbook) this._logbookError = true;
      // Only invalidate the migration badge when its discovery data was requested.
      if (requestOptions.include_discovery) this._migrationBadgeLoaded = false;
      const errorCode = String(e?.code || e?.message || "unknown_error");
      if (typeof console !== "undefined" && typeof console.warn === "function") {
        console.warn("[SDM] Overview request failed:", errorCode);
      }
      // Keep the last known snapshot visible while a retry is pending. The
      // deferred error is terminal only after the automatic retry budget ends.
      const retryScheduled = this._scheduleLoadRetry();
      this._deferredLoadError = !retryScheduled;
      if (!this._data) this._error = !retryScheduled;
    } finally {
      this._loadInFlight = false;
    }
    if (requestId !== this._loadRequestId) return;
    this._loading = false;
    const renderStarted = performance.now();
    this._renderAll();
    const renderMs = performance.now() - renderStarted;
    const footer = this.shadowRoot.getElementById("footer");
    if (this._data) {
      footer.textContent = `${this.t("footer")} v${this._data.version} · ophalen ${(fetchMs / 1000).toFixed(1)}s · JSON meten ${payloadMeasureMs.toFixed(0)}ms · render ${renderMs.toFixed(0)}ms · ${(payloadBytes / 1048576).toFixed(2)} MB`;
    }

    if (this._loadQueued) {
      const queuedSilent = this._loadQueuedSilent;
      const queuedForceRefresh = this._loadQueuedForceRefresh;
      this._loadQueued = false;
      this._loadQueuedSilent = true;
      this._loadQueuedForceRefresh = false;
      void this._load(queuedSilent, queuedForceRefresh);
    }
  }

  _scheduleLoadRetry() {
    if (this._loadRetryTimer) return true;
    if (this._loadRetryAttempt >= 3 || !this._hass) return false;
    const delays = [500, 1500, 3000];
    const delay = delays[this._loadRetryAttempt];
    this._loadRetryAttempt += 1;
    this._loadRetryTimer = window.setTimeout(() => {
      this._loadRetryTimer = null;
      if (this.isConnected && this._hass) void this._load(true, true);
    }, delay);
    return this._loadRetryTimer !== null;
  }

  async _refreshRecoveryHistory() {
    if (!this._hass) return [];
    try {
      const result = await this._hass.callWS({
        type: "smart_device_manager/logbook",
      });
      const payload = {
        logbook_loaded: result.logbook_loaded === true,
        sdm_log_events: Array.isArray(result.sdm_log_events) ? result.sdm_log_events : [],
        migration_recovery: Array.isArray(result.migration_recovery) ? result.migration_recovery : [],
      };
      if (this._data) Object.assign(this._data, payload);
      this._logbookError = false;
      this._deferredLoadError = false;
      this._renderAll();
      return payload.migration_recovery;
    } catch (e) {
      this._logbookError = true;
      return this._data?.migration_recovery || [];
    }
  }

  async _copy(text) {
    try { await navigator.clipboard.writeText(text); } catch (e) { /* geen toegang tot klembord */ }
    this._showToast(this.t("copied", { text }));
  }

  // ---------------------------------------------------------------- melding
  _showToast(text) {
    const el = this.shadowRoot.getElementById("toast");
    el.textContent = text;
    el.classList.add("on");
    clearTimeout(this._toastTimer);
    this._toastTimer = setTimeout(() => el.classList.remove("on"), 4500);
  }
  async _refreshSoon() {
    // Refresh the sections already loaded and the data required by the active
    // tab. Discovery, logical details and the logbook are loaded on demand.
    // A post-change refresh must not be dropped when an older overview request
    // is still in flight. Queue it so the active tab receives a fresh snapshot.
    await this._load(true, true);
  }

  // ---------------------------------------------------------------- dialoog: toevoegen en wijzigen
  async _openFlow(subentryId) {
    if (!this._data || !this._data.entry_id) return;
    this._flowReturnPath = `${window.location.pathname}${window.location.search}${window.location.hash}`;
    this._flowReturnTab = this._tab;
    // Bewaar de context vóór Home Assistant de panelroute eventueel verlaat
    // om de subentry-configuratiestroom te tonen.
    this._saveTab();
    try {
      window.sessionStorage?.setItem("sdm-panel-return-path", this._flowReturnPath);
      window.sessionStorage?.setItem("sdm-panel-return-tab", this._flowReturnTab);
    } catch (e) { /* sessieopslag is optioneel */ }
    this._dlg = { kind: "flow", busy: true, values: {}, subentryId: subentryId || null, step: null };
    this._renderDialog();
    try {
      const body = { handler: [this._data.entry_id, "logical_device"] };
      if (subentryId) body.subentry_id = subentryId;
      const res = await this._hass.callApi("POST", "config/config_entries/subentries/flow", body);
      this._dlg.flowId = res.flow_id;
      this._flowResult(res);
    } catch (e) {
      this._dlg = null;
      this._renderDialog();
      this._showToast(this.t("flow_failed"));
    }
  }

  async _openFlowForCapabilitySuggestion(entity) {
    if (!entity?.entity_id) return;
    await this._openFlow();
    if (!this._dlg || this._dlg.kind !== "flow") return;
    const typeByDomain = {
      sensor: "sensor",
      binary_sensor: "binary_sensor",
      switch: "switch",
      light: "light",
      cover: "cover",
      climate: "climate",
      fan: "fan",
      lock: "lock",
    };
    const suggestedType = typeByDomain[entity.domain];
    if (!suggestedType) return;
    this._dlg.suggestedSource = entity.entity_id;
    this._dlg.suggestedName = entity.name || entity.entity_id;
    this._dlg.suggestedType = suggestedType;
    this._dlg.values.creation_mode = "manual";
    this._dlg.values.name = this._dlg.suggestedName;
    this._dlg.values.type = suggestedType;
    this._renderDialog();
  }

  _flowResult(res) {
    const dlg = this._dlg;
    if (!dlg) return;
    dlg.busy = false;
    if (res.type === "form") {
      dlg.step = res.step_id;
      dlg.schema = res.data_schema || [];
      dlg.errors = res.errors || {};
      dlg.descriptionPlaceholders = res.description_placeholders || {};
      dlg.abort = null;
      for (const field of dlg.schema) {
        if (dlg.values[field.name] === undefined || dlg.stepFor !== res.step_id) {
          const suggested = field.description && field.description.suggested_value;
          const initial = suggested !== undefined && suggested !== null ? suggested : field.default;
          if (initial !== undefined && initial !== null) dlg.values[field.name] = String(initial);
          else if (dlg.stepFor !== res.step_id) delete dlg.values[field.name];
        }
      }
      if (dlg.step === "manual" && dlg.suggestedName && dlg.suggestedType) {
        dlg.values.name = dlg.suggestedName;
        dlg.values.type = dlg.suggestedType;
      }
      dlg.stepFor = res.step_id;
      if (
        dlg.step === "sources"
        && dlg.suggestedSource
        && dlg.schema.some((field) => field.name === "source_primary")
      ) {
        dlg.values.source_primary = dlg.suggestedSource;
      }
      this._renderDialog();
    } else if (res.type === "create_entry") {
      let returnTab = this._flowReturnTab;
      try {
        returnTab = returnTab || window.sessionStorage?.getItem("sdm-panel-return-tab");
      } catch (e) { /* sessieopslag is optioneel */ }
      if (returnTab) this._tab = returnTab;
      this._saveTab();
      this._restoreFlowLocation();
      this._closeDialog(true);
      this._showToast(this.t("created"));
      this._refreshSoon(true);
    } else if (res.type === "abort") {
      if (res.reason === "reconfigure_successful" || res.reason === "device_created") {
        let returnTab = this._flowReturnTab;
        try {
          returnTab = returnTab || window.sessionStorage?.getItem("sdm-panel-return-tab");
        } catch (e) { /* sessieopslag is optioneel */ }
        if (returnTab) this._tab = returnTab;
        this._saveTab();
        this._restoreFlowLocation();
        this._closeDialog(true);
        this._showToast(this.t(res.reason === "device_created" ? "created" : "updated"));
        this._refreshSoon(true);
      } else {
        const abortKey = `abort_${res.reason}`;
        const translatedAbort = this.t(abortKey);
        dlg.abort = translatedAbort === abortKey
          ? this.t("abort_other", { reason: res.reason })
          : translatedAbort;
        if (res.reason !== "no_buttons") {
          const flowError = this._flowErrorText(res.reason);
          this._flowErrorNotice = flowError;
          try { window.sessionStorage?.setItem("sdm-panel-flow-error", flowError); } catch (e) { /* optioneel */ }
        }
        dlg.schema = [];
        this._renderDialog();
      }
    }
  }

  _collectValues() {
    const out = {};
    const root = this.shadowRoot.getElementById("dialog");
    const fields = Array.from(root.querySelectorAll("[data-field]"));
    const collectedMultiFields = new Set();
    fields.forEach((el) => {
      const name = el.dataset.field;
      if (el.dataset.boolean === "true") {
        out[name] = Boolean(el.checked);
        return;
      }
      if (el.dataset.multiValue === "true") {
        if (collectedMultiFields.has(name)) return;
        collectedMultiFields.add(name);
        const values = fields
          .filter((candidate) => candidate.dataset.field === name
            && candidate.dataset.multiValue === "true" && candidate.checked)
          .map((candidate) => String(candidate.value || "").trim())
          .filter(Boolean);
        if (values.length) out[name] = values;
        return;
      }
      const value = (el.value || "").trim();
      if (value !== "") out[name] = value;
    });
    return out;
  }

  async _flowSubmit() {
    const dlg = this._dlg;
    if (!dlg || dlg.busy || !dlg.flowId) return;
    const data = this._collectValues();
    dlg.values = { ...data };
    dlg.busy = true;
    delete dlg.submitError;
    this._flowErrorNotice = null;
    try { window.sessionStorage?.removeItem("sdm-panel-flow-error"); } catch (e) { /* optioneel */ }
    this._renderDialog();
    try {
      const res = await this._hass.callApi("POST", `config/config_entries/subentries/flow/${dlg.flowId}`, data);
      this._flowResult(res);
    } catch (e) {
      dlg.busy = false;
      dlg.submitError = this._flowErrorText(e);
      try { window.sessionStorage?.setItem("sdm-panel-flow-error", dlg.submitError); } catch (storageError) { /* optioneel */ }
      this._renderDialog();
    }
  }

  _closeDialog(finished = false) {
    const dlg = this._dlg;
    // Closing the progress dialog never cancels the Home Assistant operation.
    // Keep it visible until the backend returns a verified transaction result.
    if (dlg?.kind === "migration" && dlg.busy) {
      this._showToast(this.t("busy"));
      return;
    }
    this._dlg = null;
    this._renderDialog();
    if (["rollback-choice", "rollback-preexisting-choice", "rollback-mode-choice", "rollback-missing-components-choice"].includes(dlg?.kind) && this._rollbackChoiceResolver) {
      const resolve = this._rollbackChoiceResolver;
      this._rollbackChoiceResolver = null;
      resolve(null);
    }
    if (dlg && dlg.kind === "flow" && dlg.flowId && !finished) {
      this._hass.callApi("DELETE", `config/config_entries/subentries/flow/${dlg.flowId}`).catch(() => {});
    }
  }

  async _startWholeReplacement(parentId) {
    this._dlg = {
      kind: "whole-replacement", loading: true, parentId,
      candidateEntities: {}, selectedDeviceId: "",
      deviceSearch: "", showOtherDevices: false,
    };
    this._renderDialog();
    try {
      const preview = await this._hass.callWS({
        type: "smart_device_manager/whole_replacement_preview", parent_id: parentId,
      });
      this._dlg = {
        kind: preview.replacement_kind === "zigbee_button"
          ? "whole-replacement-button" : "whole-replacement",
        parentId, preview, candidateEntities: {}, actionMapping: {},
        selectedDeviceId: "", busy: false, deviceSearch: "", showOtherDevices: false,
      };
      this._renderDialog();
    } catch (err) {
      const errorCode = String(err?.code || "");
      const errorMessage = String(err?.message || "");
      const diagnostic = errorMessage && errorMessage !== errorCode
        ? errorMessage
        : "";
      this._dlg = null;
      this._renderDialog();
      let message = "Volledige vervanging kon niet worden voorbereid.";
      if (errorCode.includes("whole_replacement_button_not_supported")) {
        message = "Volledige vervanging van knop-/eventapparaten wordt nog niet ondersteund. Gebruik voorlopig de bestaande knopconfiguratie.";
      } else if (errorCode.includes("whole_replacement_source_device_mismatch")) {
        message = "SDM ziet verschillende fysieke apparaatkoppelingen voor de bronnen van dit logische apparaat.";
      } else if (errorCode.includes("whole_replacement_old_device_unknown")) {
        message = "SDM kan het oorspronkelijke fysieke apparaat van één of meer bronnen niet vaststellen.";
      } else if (errorCode.includes("logical_device_not_found")) {
        message = "Het logische apparaat is niet meer beschikbaar. Vernieuw het SDM-overzicht.";
      }
      if (diagnostic) message += " Details: " + diagnostic;
      this._showToast(message);
    }
  }

  async _applySourceRename(logicalId, sourceRole, oldEntityId, newEntityId, registryEntryId) {
    if (!logicalId || !sourceRole || !oldEntityId || !newEntityId || !registryEntryId) return;
    if (!window.confirm(
      "Bevestig de hernoeming van de fysieke bron?\n\n" +
      oldEntityId + " → " + newEntityId +
      "\n\nAlleen de SDM-bronverwijzing wordt aangepast. De logische SDM-entity-ID blijft behouden."
    )) return;
    try {
      await this._hass.callWS({
        type: "smart_device_manager/source_rename_apply",
        logical_id: logicalId,
        source_role: sourceRole,
        old_entity_id: oldEntityId,
        new_entity_id: newEntityId,
        registry_entry_id: registryEntryId,
      });
      this._showToast("De fysieke bronverwijzing is bijgewerkt. De SDM-identiteit is behouden.");
      await this._load(true, true);
    } catch (err) {
      this._showToast("Hernoeming niet toegepast: " + String(err?.message || err?.code || "onbekende fout"));
      await this._load(true, true);
    }
  }

  async _applyWholeReplacement() {
    const dlg = this._dlg;
    const isButton = dlg?.kind === "whole-replacement-button";
    if (!dlg || (!isButton && dlg.kind !== "whole-replacement") || dlg.busy || !dlg.selectedDeviceId) return;
    if (isButton) {
      const selectedActions = Object.values(dlg.actionMapping || {}).filter(Boolean);
      if (!selectedActions.length) return;
      if (new Set(selectedActions).size !== selectedActions.length) {
        this._showToast("Elke fysieke actie kan maar aan één bestaand SDM-eventtype worden gekoppeld.");
        return;
      }
      if (!window.confirm("Bevestig de vervanging van deze fysieke Zigbee-knop. De bestaande SDM-eventtypes en entity-ID blijven behouden; niet gekoppelde nieuwe acties worden genegeerd.")) return;
      await this._commitWholeReplacement([]);
      return;
    }
    const missingIds = (dlg.preview?.capabilities || [])
      .filter((item) => !dlg.candidateEntities?.[item.logical_id])
      .map((item) => item.logical_id).sort();
    if (!Object.keys(dlg.candidateEntities || {}).length) return;
    if (missingIds.length) {
      dlg.pendingMissingIds = missingIds;
      dlg.kind = "whole-replacement-missing-confirm";
      this._renderDialog();
      return;
    }
    if (!window.confirm("Bevestig de volledige fysieke apparaatvervanging. Fysieke apparaten en fysieke entiteiten worden niet verwijderd.")) return;
    await this._commitWholeReplacement([]);
  }

  async _commitWholeReplacement(missingIds = null) {
    const dlg = this._dlg;
    if (!dlg || dlg.busy || !dlg.selectedDeviceId) return;
    const skipped = missingIds || dlg.pendingMissingIds || [];
    dlg.busy = true;
    this._renderDialog();
    try {
      await this._hass.callWS({
        type: "smart_device_manager/whole_replacement_apply",
        parent_id: dlg.parentId, candidate_device_id: dlg.selectedDeviceId,
        preview_token: dlg.preview.preview_token,
        candidate_entities: dlg.preview?.replacement_kind === "zigbee_button" ? {} : dlg.candidateEntities,
        missing_capability_ids: skipped,
        ...(dlg.preview?.replacement_kind === "zigbee_button" ? {
          button_action_mapping: {
            ...Object.fromEntries(
              Object.entries(dlg.actionMapping || {})
                .filter(([logicalType, action]) => logicalType && action)
                .map(([logicalType, action]) => [action, logicalType])
            ),
          },
          button_new_event_types: dlg.newActions || [],
        } : {}),
        ...(skipped.length ? { missing_action: "keep" } : {}),
      });
      this._dlg = null;
      this._renderDialog();
      this._showToast("Volledige apparaatvervanging uitgevoerd.");
      await this._load(true, true);
    } catch (err) {
      const errorCode = String(err?.code || "onbekende_fout");
      const errorMessage = String(err?.message || "");
      dlg.busy = false;
      dlg.error = {
        code: errorCode,
        message: errorMessage && errorMessage !== errorCode ? errorMessage : "",
      };
      this._renderDialog();
      const detail = dlg.error.message ? " " + dlg.error.message : "";
      this._showToast("Vervanging niet uitgevoerd. Foutcode: " + errorCode + "." + detail);
    }
  }

  async _startLogicalDelete(parentId) {
    this._dlg = { kind: "logical-delete-preview", loading: true, parentId };
    this._renderDialog();
    try {
      const scan = await this._hass.callWS({
        type: "smart_device_manager/logical_delete_preview", parent_id: parentId,
      });
      this._dlg = { kind: "logical-delete-preview", parentId, scan, loading: false };
      this._renderDialog();
    } catch (err) {
      this._dlg = null; this._renderDialog(); this._showToast("Verwijzingscontrole mislukt; verwijderen is niet toegestaan.");
    }
  }

  async _rollbackLogicalDeleteTransaction(transactionId) {
    const parentId = this._dlg?.parentId;
    if (!parentId || !transactionId || this._dlg?.busy) return;
    const rolledBack = await this._rollbackYamlMigration(transactionId, { preserveArtifacts: true });
    // The preview is authoritative; partial or uncertain recovery remains blocked.
    await this._startLogicalDelete(parentId);
    if (!rolledBack) {
      this._showToast("Rollback niet volledig geverifieerd. Verwijderen blijft geblokkeerd; controleer de herstelstatus.");
    }
  }

  async _applyLogicalDelete(force, migrationRetention = null) {
    const dlg = this._dlg;
    if (!dlg || dlg.kind !== "logical-delete-preview" || dlg.loading || dlg.busy) return;
    const warning = force
      ? "LET OP — GEFORCEERD VERWIJDEREN IS EEN LAATSTE REDMIDDEL.\n\nAlle bijbehorende SDM-migratie- en herstelregistraties worden verwijderd, inclusief rollbackstatussen en migratieback-ups. Gevonden verwijzingen in YAML en dashboards blijven ongewijzigd; automatiseringen, scripts of dashboards kunnen hierdoor stoppen. Fysieke apparaten en fysieke entiteiten blijven behouden.\n\nDeze actie is onomkeerbaar."
      : "Deze verwijdering is onomkeerbaar. Alleen SDM-logische functies worden verwijderd.";
    if (!window.confirm(warning + "\n\nDoorgaan?")) return;
    dlg.busy = true;
    this._renderDialog();
    try {
      await this._hass.callWS({
        type: "smart_device_manager/logical_delete_apply",
        parent_id: dlg.parentId, force: Boolean(force), confirm_irreversible: true,
        preview_token: dlg.scan.preview_token,
        ...(migrationRetention ? { migration_retention: migrationRetention } : {}),
      });
      this._dlg = null; this._renderDialog(); this._showToast("Volledig logisch apparaat verwijderd.");
      await this._load(true, true);
    } catch (err) {
      const parentId = dlg.parentId;
      const errorText = String(err?.code || err?.message || "");
      if (errorText.includes("logical_delete_rolled_back")) {
        this._showToast("Verwijdering afgebroken. Alle SDM-gegevens en Entity Registry-vermeldingen zijn teruggezet.");
      } else if (errorText.includes("logical_delete_partial_failure")) {
        this._showToast("Automatisch herstel is niet volledig gelukt. Controleer het SDM-logboek; de herstelmomentopname is bewaard.");
      } else {
        this._showToast("Verwijderen geblokkeerd. De verwijzingscontrole wordt opnieuw uitgevoerd.");
      }
      await this._startLogicalDelete(parentId);
    }
  }

  // ---------------------------------------------------------------- dialoog: verwijderen
  _confirmRemove(subentryId) {
    const device = this._data.logical_devices.find((x) => x.id === subentryId);
    if (!device) return;
    this._dlg = { kind: "confirm", subentryId, device };
    this._renderDialog();
  }
  async _doRemove() {
    const dlg = this._dlg;
    if (!dlg || dlg.kind !== "confirm" || dlg.busy) return;
    dlg.busy = true;
    this._renderDialog();
    try {
      await this._hass.callWS({ type: "config_entries/subentries/delete", entry_id: this._data.entry_id, subentry_id: dlg.subentryId });
      this._dlg = null;
      this._renderDialog();
      this._showToast(this.t("removed"));
      this._refreshSoon(true);
    } catch (e) {
      dlg.busy = false;
      this._renderDialog();
      this._showToast(this.t("submit_failed"));
    }
  }

  // ---------------------------------------------------------------- dialoog tekenen
  _entityOptions(selector) {
    const cfg = selector.entity || {};
    const domains = [].concat(cfg.domain || []);
    const classes = [].concat(cfg.device_class || []);
    const own = new Set((this._data.logical_devices || []).map((d) => d.entity_id));
    const ids = Object.keys(this._hass.states).filter((id) => {
      if (own.has(id)) return false;
      if (domains.length && !domains.includes(id.split(".")[0])) return false;
      if (classes.length) {
        const dc = this._hass.states[id].attributes && this._hass.states[id].attributes.device_class;
        if (!classes.includes(dc)) return false;
      }
      return true;
    });
    return ids.sort().map((id) => {
      const st = this._hass.states[id];
      return { id, name: (st.attributes && st.attributes.friendly_name) || id };
    });
  }

  _fieldHtml(field, errors) {
    const name = field.name;
    const value = this._dlg.values[name] ?? "";
    const label = this.t(`f_${name}`);
    const req = field.required ? "" : "";
    const err = errors[name];
    const help = name === "event_map" ? this.t("h_event_map") : "";
    const selector = field.selector || {};
    let control;
    if (selector.boolean) {
      const checked = value === true || value === "true";
      control = `<input type="checkbox" class="source-visibility-toggle"
        role="switch" aria-label="${esc(label)}" data-field="${esc(name)}"
        data-boolean="true" ${checked ? "checked" : ""}>`;
    } else if (selector.entity) {
      // A custom, touch-sized option list avoids native picker inconsistencies in
      // Android WebView/Companion. Search filters the already-rendered options
      // without rebuilding the dialog or stealing focus from the search field.
      const options = this._entityOptions(selector);
      const selected = options.find((option) => String(option.id) === String(value));
      const open = this._dlg.openSelector === name;
      const optionRows = options.map((option) => `<button type="button" class="entity-select-option"
        role="option" aria-selected="${String(value) === String(option.id) ? "true" : "false"}"
        data-selector-option data-action="field-select-option" data-field="${esc(name)}"
        data-value="${esc(option.id)}">${esc(option.name)} · ${esc(option.id)}</button>`).join("");
      const emptyRow = !field.required
        ? `<button type="button" class="entity-select-option" role="option" aria-selected="${value ? "false" : "true"}"
            data-selector-option data-action="field-select-option" data-field="${esc(name)}" data-value="">–</button>`
        : "";
      control = `<button type="button" class="inp entity-select-trigger" role="combobox"
          aria-haspopup="listbox" aria-expanded="${open ? "true" : "false"}"
          data-action="field-select-toggle" data-field="${esc(name)}">
          <span class="value">${esc(selected ? `${selected.name} · ${selected.id}` : (value || this.t("pick_entity")))}</span>
          <span class="chevron" aria-hidden="true">▾</span>
        </button><input type="hidden" data-field="${esc(name)}" value="${esc(value)}">
        ${open ? `<div class="entity-select-menu" role="listbox" aria-label="${esc(label)}">
          ${options.length > 8 ? `<input class="inp entity-select-search" type="search" data-selector-search="${esc(name)}" placeholder="${esc(this.t("search"))}" autocomplete="off">` : ""}
          ${emptyRow}${optionRows || `<div class="empty">${esc(this.t("no_results"))}</div>`}
        </div>` : ""}`;
    } else if (selector.select) {
      const options = (selector.select.options || []).map((o) => (typeof o === "string" ? { value: o, label: o } : o));
      if (selector.select.multiple) {
        const selectedValues = Array.isArray(value) ? value.map(String) : (value ? [String(value)] : []);
        control = `<div class="multi-select-options" role="group" aria-label="${esc(label)}">
          ${options.map((o) => `<label class="multi-select-option" style="display:flex;align-items:center;gap:10px;padding:7px 2px;cursor:pointer">
            <input type="checkbox" data-field="${esc(name)}" data-multi-value="true" value="${esc(o.value)}" ${selectedValues.includes(String(o.value)) ? "checked" : ""}>
            <span>${esc(o.label || o.value)}</span>
          </label>`).join("")}
        </div>`;
      } else {
        control = `<select class="inp" data-field="${esc(name)}">
          ${field.required ? "" : `<option value=""></option>`}
          ${options.map((o) => `<option value="${esc(o.value)}" ${String(value) === String(o.value) ? "selected" : ""}>${esc(o.label || o.value)}</option>`).join("")}</select>`;
      }
    } else if (selector.text && selector.text.multiline) {
      control = `<textarea class="inp" data-field="${esc(name)}" spellcheck="false">${esc(value)}</textarea>`;
    } else {
      control = `<input class="inp" data-field="${esc(name)}" value="${esc(value)}" autocomplete="off">`;
    }
    return `<div class="field ${err ? "bad" : ""}"><label>${esc(label)}${req}</label>${control}
      ${help ? `<div class="help">${esc(help)}</div>` : ""}${err ? `<div class="ferr">${esc(this.t(`e_${err}`))}</div>` : ""}</div>`;
  }

  _renderDialog() {
    if (!this._built) return;
    const host = this.shadowRoot.getElementById("dialog");
    const dlg = this._dlg;
    if (!dlg) { host.innerHTML = ""; return; }
    if (dlg.kind === "rollback-artifacts-choice") {
      const nl = this._lang === "nl";
      host.innerHTML = `<div class="rollback-artifacts-overlay">
        <div class="dialog rollback-artifacts-dialog" role="dialog" aria-modal="true" aria-labelledby="rollback-artifacts-title">
          <div class="rollback-artifacts-content">
            <h2 id="rollback-artifacts-title">${nl ? "Herstelbestanden bewaren?" : "Keep recovery files?"}</h2>
            <p class="desc">${nl
              ? "Je kunt de herstelbestanden 7 dagen bewaren of ze na een volledig geslaagde en gecontroleerde rollback meteen laten verwijderen. Bij een gedeeltelijke of onderbroken rollback blijven benodigde bestanden altijd behouden. De rollbackgeschiedenis blijft bewaard."
              : "Keep recovery files for 7 days, or remove them immediately after a fully successful and verified rollback. Required files are always retained after a partial or interrupted rollback. The rollback history remains available."}</p>
          </div>
          <div class="rollback-artifacts-actions">
            <button class="btn" data-action="rollback-artifacts-cancel">${nl ? "Annuleren" : "Cancel"}</button>
            <button class="btn" data-action="rollback-artifacts-delete">${nl ? "Niet bewaren" : "Do not keep"}</button>
            <button class="btn primary" data-action="rollback-artifacts-keep">${nl ? "7 dagen bewaren" : "Keep for 7 days"}</button>
          </div>
        </div>
      </div>`;
      return;
    }
    if (dlg.kind === "rollback-mode-choice") {
      host.innerHTML = `<div class="overlay"><div class="dialog" role="dialog" aria-modal="true">
        <h2>${esc(this.t("mig_rollback_mode_title"))}</h2>
        <p class="desc">${this._lang === "nl"
          ? "Je kunt de oorspronkelijke fysieke bron herstellen of de huidige vervangende bron behouden. Bij behoud van de huidige bron controleert SDM elke verwijzing afzonderlijk. Onbekende of incompatibele verwijzingen blijven staan en worden als handmatige actie vermeld."
          : "You can restore the original physical source or keep the current replacement source. When keeping the current source, SDM checks every reference individually. Unknown or incompatible references remain unchanged and are listed for manual action."}</p>
        <div class="dlg-foot">
          <button class="btn" data-action="rollback-mode-cancel">${esc(this.t("mig_rollback_mode_cancel"))}</button>
          <button class="btn" data-action="rollback-mode-full">${esc(this.t("mig_rollback_mode_full"))}</button>
          <button class="btn primary" data-action="rollback-mode-current">${esc(this.t("mig_rollback_mode_current"))}</button>
        </div></div></div>`;
      return;
    }
    if (dlg.kind === "rollback-choice") {
      host.innerHTML = `<div class="overlay"><div class="dialog" role="dialog" aria-modal="true">
        <h2>${esc(this.t("mig_rollback_choice_title"))}</h2>
        <p class="desc">${esc(this.t("mig_rollback_choice"))}</p>
        <div class="dlg-foot">
          <button class="btn" data-action="rollback-choice-revert">${esc(this.t("mig_rollback_choice_not_keep"))}</button>
          <button class="btn primary" data-action="rollback-choice-keep">${esc(this.t("mig_rollback_choice_keep_button"))}</button>
        </div></div></div>`;
      return;
    }
    if (dlg.kind === "rollback-preexisting-choice") {
      host.innerHTML = `<div class="overlay"><div class="dialog" role="dialog" aria-modal="true">
        <h2>${esc(this.t("mig_rollback_preexisting_title"))}</h2>
        <p class="desc">${esc(this.t("mig_rollback_preexisting_choice").replace("{n}", String(dlg.count)))}</p>
        <div class="dlg-foot">
          <button class="btn" data-action="rollback-preexisting-cancel">${esc(this.t("mig_rollback_preexisting_cancel_button"))}</button>
          <button class="btn" data-action="rollback-preexisting-keep">${esc(this.t("mig_rollback_preexisting_keep_button"))}</button>
          <button class="btn primary" data-action="rollback-preexisting-restore">${esc(this.t("mig_rollback_preexisting_restore_button"))}</button>
        </div></div></div>`;
      return;
    }
    if (dlg.kind === "rollback-missing-components-choice") {
      const rows = (dlg.items || []).map((item) => `<div class="mig-item">
        <span style="min-width:0;flex:1">
          <strong>${esc(item.name || item.config_entry_id || "Onbekend onderdeel")}</strong><br>
          <span class="muted small">${esc(item.component || "onderdeel")} · ${esc(item.reason || "niet beschikbaar")}</span><br>
          <code>${esc(item.config_entry_id || "")}</code>
          <button class="btn small" data-action="rollback-missing-open-integrations" data-value="${esc(item.url || "/config/integrations")}">Open Home Assistant-integraties</button>
        </span>
      </div>`).join("");
      host.innerHTML = `<div class="overlay"><div class="dialog" role="dialog" aria-modal="true">
        <h2>${this._lang === "nl" ? "Onderdelen ontbreken bij rollback" : "Rollback components are missing"}</h2>
        <p class="desc">${this._lang === "nl"
          ? "De volgende groepen bestaan niet meer in Home Assistant en kunnen niet automatisch worden hersteld. Je kunt deze onderdelen overslaan en de overige onderdelen terugzetten, of de volledige rollback annuleren."
          : "The following groups no longer exist in Home Assistant and cannot be restored automatically. You can skip these components and restore the remaining items, or cancel the entire rollback."}</p>
        <div class="mig-items">${rows}</div>
        <div class="dlg-foot">
          <button class="btn" data-action="rollback-missing-cancel">${this._lang === "nl" ? "Rollback annuleren" : "Cancel rollback"}</button>
          <button class="btn primary" data-action="rollback-missing-skip">${this._lang === "nl" ? "Ontbrekende onderdelen overslaan" : "Skip missing components"}</button>
        </div></div></div>`;
      return;
    }
    if (dlg.kind === "replacement-missing") {
      const capabilityRows = (dlg.capabilities || []).map((item) => {
        const selected = dlg.candidateEntities?.[item.logical_id] || "";
        const options = (item.candidates || []).map((candidate) =>
          `<option value="${esc(candidate.entity_id)}" ${selected === candidate.entity_id ? "selected" : ""}>${esc(candidate.name || candidate.entity_id)} · ${esc(candidate.entity_id)}</option>`
        ).join("");
        return `<div class="mig-item">
          <span style="min-width:0;flex:1">
            <strong>${esc(item.name || item.logical_id)}</strong><br>
            <span class="muted small">${esc(item.type || "functie")} · huidige bron: ${esc(item.source_entity || "onbekend")}</span>
            <select data-replacement-capability="${esc(item.logical_id)}" style="display:block;width:100%;margin-top:8px" ${dlg.busy || !options ? "disabled" : ""}>
              <option value="">Kies fysieke entiteit…</option>${options}
            </select>
          </span>
        </div>`;
      }).join("");
      const missingRows = (dlg.missing || []).map((item) => `<div class="mig-item">
        <span style="min-width:0;flex:1">
          <strong>${esc(item.name || item.logical_id)}</strong><br>
          <span class="muted small">${esc(item.type || "functie")} · ${esc(item.entity_id || item.logical_id)} · geen passende entiteit gevonden</span>
        </span>
      </div>`).join("");
      host.innerHTML = `<div class="overlay"><div class="dialog" role="dialog" aria-modal="true">
        <h2>Vervanging van ${esc(dlg.candidateEntity)}</h2>
        <p class="desc">Controleer de fysieke koppeling voor iedere bestaande SDM-functie. Alleen entiteiten van hetzelfde vervangende apparaat worden aangeboden.</p>
        ${capabilityRows ? `<h3>Functies en koppelingen</h3><div class="mig-items">${capabilityRows}</div>` : ""}
        ${missingRows ? `<h3>Ontbrekende functies</h3><div class="mig-items">${missingRows}</div>
          <p class="muted small">Bewaren behoudt de bestaande SDM-entity-ID. De functie wordt onbeschikbaar en niet langer aangestuurd via de oude fysieke bron. Ze kan later opnieuw gekoppeld worden. Verwijderen is voorlopig geblokkeerd omdat volledig herstel daarvan nog niet veilig gegarandeerd kan worden.</p>` : ""}
        <div class="dlg-foot">
          <button class="btn" data-action="replacement-cancel" ${dlg.busy ? "disabled" : ""}>Annuleren</button>
          <button class="btn primary" data-action="replacement-keep" ${dlg.busy ? "disabled" : ""}>${dlg.busy ? this.t("busy") : (missingRows ? "Bewaren en vervangen" : "Vervanging bevestigen")}</button>
        </div></div></div>`;
      return;
    }
    if (dlg.kind === "whole-replacement-missing-confirm") {
      const missingRows = (dlg.pendingMissingIds || []).map((logicalId) => {
        const capability = (dlg.preview?.capabilities || []).find((item) => item.logical_id === logicalId);
        return '<div class="mig-item"><span style="min-width:0;flex:1"><strong>' +
          esc(capability?.name || logicalId) + '</strong><br><span class="muted small">' +
          esc(capability?.type || "") + ' · ' + esc(capability?.source_entity || "") +
          '</span></span></div>';
      }).join("");
      host.innerHTML = '<div class="overlay"><div class="dialog" role="dialog" aria-modal="true">' +
        '<h2>Ontbrekende functies behouden?</h2>' +
        '<p class="desc">Voor deze bestaande SDM-functies is geen nieuwe fysieke entiteit gekozen. Wil je de bestaande SDM-entiteiten behouden met dezelfde entity-ID en ze opschorten? Ze sturen dan geen opdrachten meer naar de oude fysieke bron. Als je ze niet wilt behouden, annuleer je de volledige vervanging. Verwijderen is geblokkeerd omdat veilig rollback daarvan niet gegarandeerd kan worden.</p>' +
        '<div class="mig-items">' + missingRows + '</div>' +
        (dlg.error ? '<p class="banner" role="alert">Vervanging niet uitgevoerd · ' +
          esc(dlg.error.code) + (dlg.error.message ? ': ' + esc(dlg.error.message) : '') + '</p>' : '') +
        '<div class="dlg-foot"><button class="btn" data-action="replacement-cancel" ' +
        (dlg.busy ? 'disabled' : '') + '>Annuleren</button>' +
        '<button class="btn primary" data-action="whole-replacement-keep" ' +
        (dlg.busy ? 'disabled' : '') + '>' + (dlg.busy ? esc(this.t("busy")) : 'Bewaren en vervangen') +
        '</button></div></div></div>';
      return;
    }
    if (dlg.kind === "whole-replacement-button") {
      if (dlg.loading) {
        host.innerHTML = '<div class="overlay"><div class="dialog" role="dialog"><h2>Zigbee-knop vervangen</h2><p class="desc">Actuele Zigbee2MQTT-inventaris laden…</p></div></div>';
        return;
      }
      const preview = dlg.preview || {};
      const devices = preview.devices || [];
      const device = devices.find((item) => item.device_id === dlg.selectedDeviceId);
      const deviceOptions = devices.map((item) =>
        '<option value="' + esc(item.device_id) + '" ' +
        (dlg.selectedDeviceId === item.device_id ? 'selected' : '') + '>' +
        esc(item.name) + ' · ' + esc([item.manufacturer, item.model].filter(Boolean).join(' ')) +
        ' · IEEE ' + esc(item.device_id) + ' · ' + item.actions.length + ' acties</option>'
      ).join('');
      const eventTypes = preview.capabilities?.[0]?.event_types || [];
      const rows = eventTypes.map((logicalType) => {
        const selected = dlg.actionMapping?.[logicalType] || '';
        const options = (device?.actions || []).map((action) =>
          '<option value="' + esc(action) + '" ' + (selected === action ? 'selected' : '') + '>' +
          esc(action) + '</option>'
        ).join('');
        return '<div class="mig-item"><span style="min-width:0;flex:1"><strong>' + esc(logicalType) +
          '</strong><br><span class="muted small">Bestaand SDM-eventtype</span>' +
          '<select data-whole-replacement-action="' + esc(logicalType) +
          '" style="display:block;width:100%;margin-top:8px"><option value="">Niet koppelen</option>' +
          options + '</select></span></div>';
      }).join('');
      const mappedActions = new Set(Object.values(dlg.actionMapping || {}));
      const extraActions = (device?.actions || []).filter((action) =>
        !mappedActions.has(action) && !eventTypes.includes(action)
      );
      const newActionRows = extraActions.map((action) =>
        '<label class="mig-item"><input type="checkbox" data-whole-replacement-new-action="' +
        esc(action) + '" ' + ((dlg.newActions || []).includes(action) ? 'checked' : '') +
        '><span style="min-width:0;flex:1"><strong>' + esc(action) +
        '</strong><br><span class="muted small">Maak expliciet een nieuw SDM-eventtype aan</span></span></label>'
      ).join('');
      const errorNotice = dlg.error
        ? '<p class="banner" role="alert">Vervanging niet uitgevoerd · ' +
          esc(dlg.error.code) + (dlg.error.message ? ': ' + esc(dlg.error.message) : '') + '</p>'
        : '';
      const mappingCount = Object.values(dlg.actionMapping || {}).filter(Boolean).length
        + (dlg.newActions || []).length;
      const directReferences = preview.direct_physical_references || {};
      const directReferenceRows = Object.entries(directReferences).flatMap(([kind, items]) =>
        (items || []).map((item) => '<div class="mig-item"><span style="min-width:0;flex:1"><strong>' +
          esc(item.name || item.entity_id) + '</strong><br><span class="muted small">' + esc(kind) +
          (item.openen ? ' · ' + esc(item.openen) : '') + '</span></span></div>')
      ).join('');
      const directReferenceEmpty = preview.direct_reference_scan_available
        ? 'Geen rechtstreekse automatisering- of scriptverwijzingen gevonden.'
        : 'Niet volledig te controleren: de oude knop heeft geen Home Assistant device-registry-koppeling.';
      host.innerHTML = '<div class="overlay"><div class="dialog" role="dialog" aria-modal="true">'
        '<h2>Zigbee-knop vervangen</h2>' + errorNotice +
        '<p class="desc">Selecteer één andere fysieke Zigbee2MQTT-knop. Koppel daarna de acties aan de bestaande SDM-eventtypes. De logische eventtypes en entity-ID blijven ongewijzigd. Acties die je niet koppelt, worden genegeerd; er worden geen nieuwe SDM-functies aangemaakt. Er is geen automatische overname of reservebron. Rechtstreekse automatisering- en scriptverwijzingen naar de oude fysieke knop worden hieronder gemeld, maar niet automatisch herschreven.</p>' +
        '<label class="muted small">Nieuwe fysieke Zigbee-knop</label>' +
        '<select data-whole-replacement-device style="width:100%;margin-top:6px">' +
        '<option value="">Kies een knop…</option>' + deviceOptions + '</select>' +
        (device ? '<h3>Actiemapping</h3><div class="mig-items">' + rows + '</div>' +
          '<h4>Extra fysieke acties</h4>' +
          (newActionRows || '<p class="muted small">Geen extra fysieke acties.</p>') :
          (devices.length ? '' : '<p class="muted small">Geen andere beschikbare Zigbee-knoppen met acties gevonden.</p>')) +
        '<h3>Rechtstreekse verwijzingen naar de oude knop</h3>' +
        (directReferenceRows || '<p class="muted small">' + esc(directReferenceEmpty) + '</p>') +
        '<div class="dlg-foot"><button class="btn" data-action="replacement-cancel">Annuleren</button>' +
        '<button class="btn primary" data-action="whole-replacement-apply" ' +
        (dlg.busy || !device || !mappingCount ? 'disabled' : '') +
        '>Vervanging bevestigen</button></div></div></div>';
      return;
    }
    if (dlg.kind === "whole-replacement") {
      if (dlg.loading) {
        host.innerHTML = '<div class="overlay"><div class="dialog" role="dialog"><h2>Volledig fysiek apparaat vervangen</h2><p class="desc">Apparaatopties laden…</p></div></div>';
        return;
      }
      const preview = dlg.preview || {};
      const allDevices = preview.devices || [];
      const device = allDevices.find((item) => item.device_id === dlg.selectedDeviceId);
      const standardDevices = allDevices.filter((item) =>
        (item.capabilities || []).some((capability) =>
          (capability.candidates || []).some((candidate) => !candidate.manual_only)
        )
      );
      const otherDeviceCount = allDevices.length - standardDevices.length;
      const deviceOptions = allDevices.map((item) => {
        const candidates = (item.capabilities || []).flatMap((capability) => capability.candidates || []);
        const standard = candidates.some((candidate) => !candidate.manual_only);
        const searchText = [item.name, item.manufacturer, item.model].filter(Boolean).join(" ").toLocaleLowerCase();
        const query = String(dlg.deviceSearch || "").trim().toLocaleLowerCase();
        const matchesSearch = !query || searchText.includes(query);
        const hidden = dlg.selectedDeviceId !== item.device_id &&
          (!matchesSearch || (!standard && !dlg.showOtherDevices && !query));
        const manualOnly = candidates.length > 0 && candidates.every((candidate) => candidate.manual_only);
        return '<option data-whole-replacement-option data-standard="' + String(standard) +
          '" data-search="' + esc(searchText) + '" value="' + esc(item.device_id) + '" ' +
          (hidden ? 'hidden ' : '') +
          (dlg.selectedDeviceId === item.device_id ? "selected" : "") + '>' +
          (manualOnly ? 'Handmatig · ' : '') + esc(item.name) + ' · ' +
          esc([item.manufacturer, item.model].filter(Boolean).join(" ")) + '</option>';
      }).join("");
      const rows = (preview.capabilities || []).map((capability) => {
        const match = (device?.capabilities || []).find((item) => item.logical_id === capability.logical_id);
        const selected = dlg.candidateEntities?.[capability.logical_id] || "";
        const options = (match?.candidates || []).map((candidate) =>
          '<option value="' + esc(candidate.entity_id) + '" ' + (selected === candidate.entity_id ? "selected" : "") + '>' +
          (candidate.manual_only ? 'Handmatig: ' : '') + esc(candidate.name || candidate.entity_id) + ' · ' + esc(candidate.entity_id) + '</option>'
        ).join("");
        return '<div class="mig-item"><span style="min-width:0;flex:1"><strong>' + esc(capability.name) +
          '</strong><br><span class="muted small">' + esc(capability.type || "") + ' · huidige bron: ' +
          esc(capability.source_entity || "") + '</span>' +
          '<select data-whole-replacement-capability="' + esc(capability.logical_id) +
            '" style="display:block;width:100%;margin-top:8px"><option value="">Niet aanwezig · SDM-functie behouden en opschorten</option>' +
            options + '</select>' +
          (!options ? '<p class="muted small">Geen passende entiteit op dit apparaat. Kies “Niet aanwezig” om de SDM-functie te behouden en op te schorten.</p>' : '') +
          '</span></div>';
      }).join("");
      const missingCount = (preview.capabilities || []).filter((item) => !dlg.candidateEntities?.[item.logical_id]).length;
      const errorNotice = dlg.error
        ? '<p class="banner" role="alert">Vervanging niet uitgevoerd · ' +
          esc(dlg.error.code) + (dlg.error.message ? ': ' + esc(dlg.error.message) : '') + '</p>'
        : '';
      const extraRows = (device?.extra_entities || []).map((item) =>
        '<div class="mig-item"><span style="min-width:0;flex:1"><strong>' + esc(item.name || item.entity_id) +
        '</strong><br><span class="muted small">' + esc(item.domain || item.entity_id.split(".", 1)[0]) +
        ' · ' + esc(item.entity_id) + '</span></span></div>'
      ).join("");
      host.innerHTML = '<div class="overlay"><div class="dialog" role="dialog" aria-modal="true">' +
        '<h2>Volledig fysiek apparaat vervangen</h2>' + errorNotice +
        '<p class="desc">Kies een nieuw fysiek apparaat en controleer iedere bestaande SDM-functie. Unieke entiteiten op het gekozen apparaat worden alvast voorgeselecteerd, ook wanneer de overeenkomst handmatig moet worden bevestigd. Controleer elke functie en kies zelf als er meerdere kandidaten zijn. Een aanduiding “Handmatig” betekent dat fabrikant/model geen sterke automatische match geven; domein en bekende eigenschappen zijn wel gecontroleerd. Bekende tegenstrijdigheden blijven geblokkeerd. Extra functies worden niet automatisch aangemaakt. Overgeslagen functies blijven bestaan, maar worden opgeschort en sturen geen opdrachten meer naar de oude bron. Automatiseringen, scripts en dashboards die SDM-entiteiten gebruiken blijven ongewijzigd; rechtstreekse verwijzingen naar de oude fysieke entiteiten worden niet automatisch aangepast.</p>' +
        '<label class="muted small">Zoek apparaat op naam, fabrikant of model</label>' +
        '<input type="search" data-whole-replacement-search value="' + esc(dlg.deviceSearch || "") +
        '" placeholder="Zoek naam, fabrikant of model…" style="width:100%;margin:6px 0 10px">' +
        '<label class="muted small">Nieuw fysiek apparaat</label><select data-whole-replacement-device style="width:100%">' +
        '<option value="">Kies een fysiek apparaat…</option>' + deviceOptions + '</select>' +
        (otherDeviceCount ? '<div style="margin-top:8px"><button class="btn" data-action="whole-replacement-toggle-other">' +
          (dlg.showOtherDevices ? 'Andere apparaten verbergen' : 'Andere apparaten tonen (' + otherDeviceCount + ')') +
          '</button></div>' : '') +
        '<p class="muted small">' + standardDevices.length +
        ' standaard geschikte apparaten' + (otherDeviceCount ? ' · ' + otherDeviceCount + ' overige kandidaten' : '') +
        '. Zoeken controleert ook de overige kandidaten.</p>' +
        (device ? '<h3>' + esc(device.name) + '</h3><div class="mig-items">' + rows + '</div>' +
          (extraRows ? '<h3>Overige entiteiten op dit apparaat</h3><div class="mig-items">' + extraRows + '</div>' : '') :
          (preview.devices?.length ? "" : '<p class="muted small">Geen geschikte fysieke vervangingsapparaten gevonden.</p>')) +
        (device && missingCount ? '<p class="muted small">' + missingCount + ' functie(s) worden behouden en opgeschort.</p>' : '') +
        '<div class="dlg-foot"><button class="btn" data-action="replacement-cancel">Annuleren</button>' +
        '<button class="btn primary" data-action="whole-replacement-apply" ' +
        (dlg.busy || !device || !Object.keys(dlg.candidateEntities || {}).length ? 'disabled' : '') +
        '>Vervanging bevestigen</button></div></div></div>';
      return;
    }
    if (dlg.kind === "logical-delete-preview") {
      if (dlg.loading) {
        host.innerHTML = '<div class="overlay"><div class="dialog" role="dialog"><h2>Logisch apparaat verwijderen</h2><p class="desc">Verwijzingen controleren…</p></div></div>';
        return;
      }
      const scan = dlg.scan || {};
      const complete = scan.scan_status === "complete";
      const possibleReferences = Array.isArray(scan.possible_references) ? scan.possible_references : [];
      const hasReferences = Number(scan.reference_count || 0) > 0 || possibleReferences.length > 0;
      const rows = (scan.references || []).map((item) =>
        '<div class="mig-item"><span style="min-width:0;flex:1"><strong>' + esc(item.entity_id || item.device_id || "") +
        '</strong><br><span class="muted small">' + esc(item.source || "") + ' · ' +
        esc(item.path ? item.path + (item.line ? ":" + item.line : "") : item.dashboard || item.location || "") +
        '</span></span></div>'
      ).join("");
      const possibleRows = possibleReferences.map((item) => {
        const location = item.path
          ? item.path + (item.line ? ":" + item.line : "")
          : [item.dashboard, item.view, item.location].filter(Boolean).join(" · ");
        const reason = item.reason === "dashboard_text_candidate_not_proof_of_executable_usage"
          ? "Tekstvermelding — geen bewijs van uitvoerbaar gebruik"
          : item.reason === "dashboard_dynamic_reference_not_evaluated"
            ? "Dynamische verwijzing — niet geëvalueerd"
            : item.reason || "Mogelijke verwijzing";
        return '<div class="mig-item"><span style="min-width:0;flex:1"><strong>' +
          esc(item.entity_id || "Niet exact vast te stellen") +
          '</strong><br><span class="muted small">' + esc(item.source || "") + ' · ' +
          esc(location) + ' · ' + esc(reason) +
          '</span></span></div>';
      }).join("");
      const scanErrors = Array.isArray(scan.scan_errors) ? scan.scan_errors : [];
      const errorGroups = new Map();
      for (const item of scanErrors) {
        const key = JSON.stringify([
          item.source || "onbekend",
          item.reason || "scan_error",
          item.dashboard || "",
          item.path || "",
          item.entity_id || "",
        ]);
        if (!errorGroups.has(key)) {
          errorGroups.set(key, { source: item.source || "onbekend", reason: item.reason || "scan_error", items: [] });
        }
        errorGroups.get(key).items.push(item);
      }
      const uncertaintyRows = [...errorGroups.values()].map((group) => {
        const locations = [...new Set(group.items.map((item) => {
          const detail = item.path
            ? item.path + (item.line ? ":" + item.line : "")
            : (item.location || item.entity_id || "");
          return [item.dashboard, detail].filter(Boolean).join(" · ") ||
            item.dashboard || item.entity_id || "";
        }).filter(Boolean))];
        const samples = locations.slice(0, 3).map((value) => esc(value)).join(" · ");
        const more = locations.length > 3 ? " · +" + (locations.length - 3) : "";
        return '<div class="mig-item"><span style="min-width:0;flex:1"><strong>' +
          esc(group.source) + ' · ' + esc(group.reason) +
          (group.items.length > 1 ? ' (' + group.items.length + ' meldingen)' : '') +
          '</strong>' + (samples ? '<br><span class="muted small">' + samples + more + '</span>' : '') +
          '</span></div>';
      }).join("");
      const errors = scanErrors.length
        ? '<details class="scan-uncertainties"><summary>Scan-onzekerheden: ' +
          scanErrors.length + ' meldingen in ' + errorGroups.size + ' groepen</summary>' +
          '<div class="mig-items">' + uncertaintyRows + '</div></details>'
        : "";
      const migrationTransactions = Array.isArray(scan.migration_transactions) ? scan.migration_transactions : [];
      const pendingMigrations = migrationTransactions.filter((item) => item.rollback_verified !== true);
      const historicalMigrations = migrationTransactions.filter((item) => item.rollback_verified === true);
      const rollbackCandidate = pendingMigrations.find((item) => item.rollback_available === true);
      const renderMigrationRows = (items) => items.map((item) => {
        const failures = (item.rollback_failures || []).map((failure) =>
          esc(failure.path || "onderdeel") + " — " + esc(failure.reason || "mislukt")
        );
        return '<div class="mig-item"><span style="min-width:0;flex:1"><strong>' +
          esc(item.logical_device_name || item.id) + '</strong><br><span class="muted small">' +
          esc(item.status || "onbekend") + ' · ' + Number(item.backup_count || 0) +
          ' back-ups' + (item.rollback_blocked_by_later ? ' · eerst nieuwere migratie terugdraaien' : '') +
          (item.rollback_in_progress ? ' · rollback bezig' : '') +
          (item.rollback_partial ? ' · gedeeltelijk herstel' : '') +
          (item.recovery_artifacts_deleted
            ? ' · herstelbestanden bewust verwijderd na geverifieerde rollback'
            : (Number(item.backup_count || 0) === 0 && item.rollback_verified !== true
              ? ' · geen herstelback-ups beschikbaar — rollback kan niet veilig worden uitgevoerd'
              : '')) +
          (item.error ? ' · ' + esc(item.error) : '') +
          '</span>' +
          (failures.length ? '<div class="muted small">Mislukte onderdelen: ' + failures.join('; ') + '</div>' : '') +
          '</span></div>';
      }).join("");
      const visiblePendingMigrations = pendingMigrations.slice(0, 5);
      const olderPendingMigrations = pendingMigrations.slice(5);
      const pendingRows = renderMigrationRows(visiblePendingMigrations);
      const olderPendingDetails = olderPendingMigrations.length
        ? '<details class="migration-pending-history"><summary>' + olderPendingMigrations.length +
          ' overige hersteltransacties — nog niet volledig geverifieerd</summary>' +
          '<div class="mig-items">' + renderMigrationRows(olderPendingMigrations) + '</div></details>'
        : "";
      const historicalRows = renderMigrationRows(historicalMigrations);
      const historyDetails = historicalMigrations.length
        ? '<details class="migration-history"><summary>' + historicalMigrations.length +
          ' volledig teruggedraaide migraties — historische gegevens</summary>' +
          '<div class="mig-items">' + historicalRows + '</div></details>'
        : "";
      const migrationNotice = pendingMigrations.length
        ? '<div class="banner" style="--c: var(--sdm-warn)"><strong>Gemigreerd apparaat kan nog niet verwijderd worden.</strong>' +
          '<p>Er zijn ' + pendingMigrations.length + ' migraties die nog niet volledig geverifieerd zijn. Alle gekoppelde migraties moeten eerst volledig worden teruggedraaid; bij gedeeltelijk of onzeker herstel blijft verwijderen geblokkeerd.</p>' +
          pendingRows + olderPendingDetails + historyDetails +
          (rollbackCandidate
            ? '<button class="btn primary" data-action="logical-delete-rollback" data-transaction-id="' +
              esc(rollbackCandidate.id) + '" ' + (dlg.busy ? 'disabled' : '') +
              '>Apparaat terugdraaien / resterend herstel proberen</button>'
            : '<p class="muted small">Er is momenteel geen veilige rollbackactie beschikbaar. Controleer de herstelstatus of gebruik geforceerd verwijderen alleen als laatste redmiddel.</p>') +
          '</div>'
        : historicalMigrations.length
          ? '<div class="banner"><strong>Alle ' + historicalMigrations.length +
            ' migraties zijn volledig teruggedraaid.</strong>' +
            '<p>Kies wat er met de migratiegeschiedenis, back-ups en logboekregels moet gebeuren.</p>' +
            historyDetails + '</div>'
          : "";
      const normalBlocked = hasReferences || !complete || dlg.busy || pendingMigrations.length > 0;
      const scanNotice = !complete
        ? '<p class="muted small"><strong>Normaal verwijderen is uitgeschakeld.</strong> De scan kon niet alle bronnen volledig controleren. De onzekerheden hieronder zijn geen bewezen verwijzingen, maar betekenen ook dat SDM niet met zekerheid kan bevestigen dat het apparaat nergens wordt gebruikt.</p>'
        : "";
      host.innerHTML = '<div class="overlay"><div class="dialog logical-delete-dialog" role="dialog" aria-modal="true">' +
        '<div class="logical-delete-content"><h2>Volledig logisch apparaat verwijderen</h2>' +
        '<p class="desc">Deze verwijdering is onomkeerbaar. Alleen SDM-logische functies en hun entiteitsregistraties worden verwijderd. Fysieke apparaten en fysieke entiteiten blijven bestaan.</p>' +
        '<div class="chips"><span class="chip ' + (complete ? 'ok' : 'warn') + '">' +
        (complete ? 'Verwijzingscontrole volledig' : 'Verwijzingscontrole onvolledig') + '</span>' +
        '<span class="chip neutral">' + Number(scan.capability_count || 0) + ' functies</span>' +
        '<span class="chip neutral">' + Number(scan.reference_count || 0) + ' bewezen</span>' +
        '<span class="chip neutral">' + possibleReferences.length + ' mogelijk</span></div>' +
        (rows ? '<h3>Bewezen verwijzingen</h3><div class="mig-items">' + rows + '</div>' : '') +
        (possibleRows ? '<h3>Mogelijke verwijzingen</h3><div class="mig-items">' + possibleRows + '</div>' : '') +
        (!rows && !possibleRows ? '<p class="muted small">' +
          (complete ? 'Geen bekende verwijzingen gevonden.' : 'Geen bewezen of mogelijke verwijzingen gevonden; de scan is onvolledig en kan geen zekerheid geven.') +
          '</p>' : '') +
        scanNotice + errors + migrationNotice +
        '<p class="muted small"><strong>Geforceerd verwijderen is uitsluitend een laatste redmiddel.</strong> Het verwijdert ook alle bijbehorende SDM-migratie- en herstelregistraties, inclusief rollbackstatussen en migratieback-ups. Gevonden verwijzingen in YAML en dashboards blijven ongewijzigd; automatiseringen, scripts of dashboards kunnen hierdoor stoppen. Fysieke apparaten en fysieke entiteiten blijven behouden.</p>' +
        '</div><div class="dlg-foot"><button class="btn" data-action="replacement-cancel" ' + (dlg.busy ? 'disabled' : '') + '>Annuleren</button>' +
        (migrationTransactions.length && pendingMigrations.length === 0
          ? '<button class="btn" data-action="logical-delete-keep-history" ' + (normalBlocked ? 'disabled' : '') + '>Migratiegegevens bewaren en apparaat verwijderen</button>' +
            '<button class="btn danger" data-action="logical-delete-delete-history" ' + (normalBlocked ? 'disabled' : '') + '>Migratiegegevens verwijderen en apparaat verwijderen</button>'
          : '<button class="btn danger" data-action="logical-delete-normal" ' + (normalBlocked ? 'disabled' : '') + '>Normaal verwijderen</button>') +
        '<button class="btn danger" data-action="logical-delete-force" ' + (dlg.busy ? 'disabled' : '') + '>' +
        (dlg.busy ? esc(this.t("busy")) : 'Geforceerd verwijderen') + '</button></div></div></div>';
      return;
    }
    if (dlg.kind === "migration") {
      const plan = dlg.plan;
      if (dlg.loading) {
        host.innerHTML = `<div class="overlay"><div class="dialog" role="dialog">
          <h2>${esc(this.t(dlg.capabilityOnly ? "mig_source_title" : "mig_device_title", { name: dlg.name }))}</h2>
          <p class="desc">${this.t(dlg.capabilityOnly ? "mig_source_loading" : "mig_device_loading")}</p>
          <div class="dlg-foot"><button class="btn" data-action="dlg-cancel">${this.t("cancel")}</button></div>
        </div></div>`;
        return;
      }
      if (dlg.error || !plan) {
        host.innerHTML = `<div class="overlay"><div class="dialog" role="dialog">
          <h2>${esc(this.t("mig_device_title", { name: dlg.name }))}</h2>
          <div class="banner" style="--c: var(--sdm-err)">${esc(dlg.error || this.t("mig_device_failed"))}</div>
          <div class="dlg-foot"><button class="btn" data-action="dlg-cancel">${this.t("close")}</button></div>
        </div></div>`;
        return;
      }
      const rows = (plan.items || []).map((item) => {
        const isDeviceId = item.reference_type === "device_id";
        const isEntityRegistryId = item.reference_type === "entity_registry_id";
        const isButtonTrigger = item.kind === "device_trigger_reference";
        const triggerField = isButtonTrigger ? String(item.field || "").split(".").pop() : "";
        const sourceLabel = isButtonTrigger && triggerField === "device_id"
          ? (item.source_device_name || item.entity_id)
          : isDeviceId
            ? (item.source_device_name || item.entity_id)
            : isEntityRegistryId
              ? (item.source_entity_name || item.entity_id)
              : item.entity_id;
        const targetLabel = isButtonTrigger && triggerField === "device_id"
          ? (item.target_device_name || item.logical_device || item.target_entity_id)
          : isDeviceId
            ? (item.target_device_name || item.logical_device || item.target_entity_id)
            : isEntityRegistryId
              ? (item.target_entity_name || item.target_entity_id)
              : (item.replacement || item.reason || "blocked");
        const referenceLabel = isButtonTrigger
          ? (this._lang === "nl" ? "SDM-knoptrigger · " + triggerField : "SDM button trigger · " + triggerField)
          : isDeviceId
            ? (this._lang === "nl" ? "Apparaat-ID" : "Device ID")
            : isEntityRegistryId
              ? (this._lang === "nl" ? "Entiteitsregister-ID" : "Entity registry ID")
              : "";
        return `<div class="mig-item">
          <span style="min-width:0;flex:1">
            <strong>${esc(item.path)}:${esc(item.line)}</strong> · ${esc(item.field)}<br>
            ${referenceLabel ? `<span class="muted small">${referenceLabel}</span> ` : ""}
            <code>${esc(sourceLabel)} → ${esc(targetLabel)}</code>
            ${item.status === "ready" ? `<span class="chip ok">${this._lang === "nl" ? "Wordt gemigreerd" : "Included in migration"}</span>` : `<span class="chip warn">${esc(item.reason || "blocked")}</span>`}
          </span></div>`;
      }).join("");
      const dynamicRows = (plan.dynamic_references || []).map((item) => `<div class="mig-item">
          <span style="min-width:0;flex:1">
            <strong>${esc(item.path || "YAML")}:${esc(item.line || "?")}</strong> · ${esc(item.field || "")}<br>
            <span class="muted small">${esc(item.kind || "")} · ${esc(item.reason || "")}</span>
            <span class="chip warn">${this._lang === "nl" ? "Blokkeert volledige migratie" : "Blocks full migration"}</span>
          </span></div>`).join("");
      const legacyDeviceReferences = Array.isArray(plan.legacy_device_references) ? plan.legacy_device_references : [];
      const legacyDeviceRows = legacyDeviceReferences.map((reference) => {
        const usageRows = [];
        for (const kind of ["automations", "scripts"]) {
          const ids = reference.runtime_usage?.[kind]?.entity_ids || [];
          for (const entityId of ids) {
            let editPath = null;
            if (kind === "automations") {
              const configId = this._hass.states?.[entityId]?.attributes?.id;
              if (configId) editPath = "/config/automation/edit/" + encodeURIComponent(configId);
            } else {
              const scriptId = entityId.startsWith("script.") ? entityId.slice(7) : entityId;
              editPath = "/config/script/edit/" + encodeURIComponent(scriptId);
            }
            const label = kind === "automations" ? this.t("automations") : this.t("scripts");
            usageRows.push(
              '<span class="chip neutral">' + esc(label) + ': ' + esc(entityId) + '</span>'
              + (editPath
                ? ' <button class="btn small" data-action="nav" data-value="' + esc(editPath) + '">'
                  + this.icon("mdi:pencil", 16) + ' ' + this.t("edit") + '</button>'
                : "")
            );
          }
        }
        const usage = usageRows.length
          ? usageRows.join(" ")
          : '<span class="muted small">' + esc(
            reference.runtime_usage?.status === "not_found_in_loaded_resources"
              ? this.t("legacy_device_no_usage")
              : this.t("legacy_device_usage_unavailable")
          ) + '</span>';
        const migrationReasonLabels = {
          button_device_action_migration_not_supported: this._lang === "nl"
            ? "Apparaatacties worden in deze fase niet omgezet."
            : "Device actions are not migrated in this phase.",
          button_trigger_platform_unsupported: this._lang === "nl"
            ? "Deze knoptrigger gebruikt een niet-ondersteund platform."
            : "This button trigger uses an unsupported platform.",
          button_trigger_fields_incomplete: this._lang === "nl"
            ? "De knoptrigger bevat niet alle vereiste velden."
            : "The button trigger is missing required fields.",
          button_trigger_action_not_supported: this._lang === "nl"
            ? "De fysieke knopactie heeft geen overeenkomstig SDM-eventtype."
            : "The physical button action has no matching SDM event type.",
          button_event_mapping_invalid: this._lang === "nl"
            ? "De SDM-knopactiemapping is ongeldig."
            : "The SDM button action mapping is invalid.",
          button_trigger_target_ambiguous: this._lang === "nl"
            ? "Meerdere SDM-knoppen komen overeen met deze trigger."
            : "Multiple SDM buttons match this trigger.",
          button_trigger_target_unavailable: this._lang === "nl"
            ? "De SDM-knop of apparaatregistratie ontbreekt."
            : "The SDM button or device registry entry is unavailable.",
          button_trigger_field_not_safely_replaceable: this._lang === "nl"
            ? "Een triggerwaarde kan niet veilig in YAML worden vervangen."
            : "A trigger value cannot be safely replaced in YAML.",
        };
        const migrationReason = migrationReasonLabels[reference.migration_reason]
          || reference.migration_reason;
        return '<div class="mig-item"><span style="min-width:0;flex:1">'
          + '<strong>' + esc(reference.path || "YAML") + ':' + esc(reference.line || "?") + '</strong> · '
          + esc(reference.field || "device_id") + '<br>'
          + '<span class="muted small">' + esc(
            reference.reference_type === "entity_registry_id"
              ? (this._lang === "nl" ? "Entiteitsregister-ID" : "Entity registry ID")
              : (this._lang === "nl" ? "Apparaat-ID" : "Device ID")
          ) + '</span> '
          + '<code>' + esc(reference.device_id || reference.entity_registry_id || "") + '</code>'
          + (migrationReason
            ? '<div class="muted small">' + esc(migrationReason) + '</div>'
            : "")
          + '<div class="chips" style="margin-top:6px">' + usage + '</div>'
          + (reference.reference_id
            ? '<button class="btn small" data-action="manual-reference-ignore"'
              + ' data-reference-id="' + esc(reference.reference_id) + '"'
              + ' data-kind="legacy_device" data-logical-id="' + esc(dlg.logicalId || "") + '"'
              + ' data-physical-device-id="' + esc(dlg.physicalDeviceId || "") + '"'
              + ' data-ignored="' + (reference.ignored ? "false" : "true") + '">'
              + this.t(reference.ignored ? "manual_reference_restore" : "manual_reference_skip") + '</button>'
            : "")
          + (reference.ignored ? '<span class="chip neutral">' + this.t("manual_reference_ignored") + '</span>' : "")
          + '</span></div>';
      }).join("");
      const preexistingSdmDeviceReferences = Array.isArray(plan.preexisting_sdm_device_references)
        ? plan.preexisting_sdm_device_references
        : [];
      const preexistingSdmDeviceRows = preexistingSdmDeviceReferences.map((reference) => {
        const matches = Array.isArray(reference.sdm_target_matches)
          ? reference.sdm_target_matches
          : [];
        const logicalNames = [...new Set(matches
          .map((match) => match.logical_name || match.logical_entity_id)
          .filter(Boolean))];
        return '<div class="mig-item"><span style="min-width:0;flex:1">'
          + '<strong>' + esc(reference.path || "YAML") + ':' + esc(reference.line || "?") + '</strong> · '
          + esc(reference.field || "target.device_id") + '<br>'
          + '<span class="muted small">' + (this._lang === "nl" ? "Bestaand SDM-apparaat" : "Existing SDM device") + '</span> '
          + '<code>' + esc(reference.device_id || "") + '</code> '
          + '<span class="chip ok">' + (this._lang === "nl" ? "Herkend · blijft behouden" : "Recognized · preserved") + '</span>'
          + (logicalNames.length ? '<div class="muted small">' + esc(logicalNames.join(", ")) + '</div>' : "")
          + '</span></div>';
      }).join("");
      const groupItems = (plan.group_migration || {}).items || [];
      const readyGroupReferenceCount = groupItems.reduce(
        (count, item) => count + (item.member_references || []).filter((reference) => reference.status === "ready").length,
        0
      );
      const hasGroupReferenceInventory = groupItems.some(
        (item) => Array.isArray(item.member_references)
      );
      const selectedGroupCount = hasGroupReferenceInventory
        ? readyGroupReferenceCount
        : Number(plan.group_ready || 0);
      const groupRows = groupItems.map((item) => {
        const memberRows = (item.member_references || []).map((reference) => `<div class="muted small" style="margin-top:8px;padding-left:10px">
            <span>options.entities[${Number(reference.member_index)}]</span><br>
            <code>${esc(reference.original_member_entity_id || reference.source_entity_id)} → ${esc(reference.target_entity_id || reference.reason || "geblokkeerd")}</code>
            ${reference.status === "ready" ? `<span class="chip ok">${this._lang === "nl" ? "Wordt gemigreerd" : "Included in migration"}</span>` : `<span class="chip warn">${esc(reference.reason || reference.status || "geblokkeerd")}</span>`}
          </div>`).join("");
        return `<div class="mig-item">
          <span style="min-width:0;flex:1">
            <strong>${esc(item.name || item.config_entry_id || this.t("mig_device_group_unknown"))}</strong><br>
            <span class="muted small">${esc(item.entity_id || item.group_type || "")} · ${esc(this.t("mig_device_group_members", { n: item.member_count ?? 0 }))}</span><br>
            <code>${(item.source_entity_ids || []).map((value) => esc(value)).join(", ")} → ${(item.target_entity_ids || []).map((value) => esc(value)).join(", ")}</code>
            ${item.status === "excluded" ? `<span class="chip">${esc(this.t("mig_device_group_excluded"))}</span>` : ""}
            ${item.status === "blocked" ? `<span class="chip warn">${esc(item.reason || "geblokkeerd")}</span>` : ""}
            ${memberRows}
          </span>
        </div>`;
      }).join("");
      const readyDashboardCount = (plan.dashboard_references || [])
        .filter((item) => item.status === "ready").length;
      const selectedDashboardCount = readyDashboardCount;
      const dashboardRows = (plan.dashboard_references || []).map((item) => `<div class="mig-item">
          <span style="min-width:0;flex:1">
            <strong>${esc(item.dashboard_title || item.dashboard || "Dashboard")} › ${esc(item.view_title || "Weergave")} › ${esc(item.card_type || "Kaart")}</strong><br>
            <span class="muted small">${esc(item.location || "")}</span><br>
            <code>${esc(item.entity_id || "")} → ${esc(item.target_entity_id || item.reason || "geblokkeerd")}</code>
            ${item.status === "ready" ? `<span class="chip ok">${this._lang === "nl" ? "Wordt gemigreerd" : "Included in migration"}</span>` : `<span class="chip warn">${esc(item.reason || "geblokkeerd")}</span>`}
          </span>
          <div class="chips">
            ${item.target_entity_id ? `<button class="btn small" data-action="copy" data-value="${esc(item.target_entity_id)}">${this.icon("mdi:content-copy", 16)} ${this.t("copy")}</button>` : ""}
            ${item.edit ? `<button class="btn small" data-action="nav" data-value="${esc(item.edit)}">${this.icon("mdi:pencil", 16)} ${this.t("edit")}</button>` : ""}
          </div>
        </div>`).join("");
      const dashboardScanRows = (plan.dashboard_scan_issues || []).map((item) => `<div class="mig-item">
        <span style="min-width:0;flex:1">
          <strong>${esc(item.title || item.url_path || "Dashboard")}</strong><br>
          <span class="muted small">${esc(item.mode || "dashboard")} · ${esc(item.scan_reason || item.reason || "scan_incomplete")}${item.error_type ? " · " + esc(item.error_type) : ""}</span>
        </span>
      </div>`).join("");
      const warnings = [];
      if (plan.unresolved_template_fields) warnings.push(this.t("mig_device_templates", { n: plan.unresolved_template_fields }));
      if (plan.unscoped_dynamic_reference_count) warnings.push(this.t("mig_device_unscoped_dynamic", { n: plan.unscoped_dynamic_reference_count }));
      const remainingDynamic = (plan.dynamic_references || []).length;
      if (remainingDynamic) warnings.push(this.t("mig_device_dynamic", { n: remainingDynamic }));
      const pendingLegacyReferences = legacyDeviceReferences.filter((reference) => !reference.ignored).length;
      if (pendingLegacyReferences) warnings.push(
        this.t("legacy_device_pending", { n: pendingLegacyReferences })
      );
      if (plan.dashboard_dynamic_blocked) warnings.push(this.t("mig_device_dashboard_blocked", { n: plan.dashboard_dynamic_blocked }));
    else if (plan.dashboard_scan_status !== "complete") warnings.push(this.t("mig_device_dashboard_blocked", { n: plan.dashboard_blocked || 1 }));
    else if (plan.dashboard_blocked) warnings.push(this.t("mig_device_dashboard_blocked", { n: plan.dashboard_blocked }));
      if (plan.blocked) warnings.push(this.t("mig_device_blocked", { n: plan.blocked }));
      const preexistingReferenceCount =
        Number(plan.preexisting_sdm_reference_count || 0) +
        Number(plan.dashboard_preexisting_sdm_reference_count || 0);
      if (preexistingReferenceCount > 0) warnings.push(
        this.t("mig_preexisting_sdm_notice", { n: preexistingReferenceCount })
      );
      if (plan.preexisting_sdm_reference_scan_complete === false) warnings.push(
        this.t("mig_preexisting_sdm_scan_failed")
      );
      const safe = plan.preexisting_sdm_reference_scan_complete !== false &&
        plan.blocked === 0 && remainingDynamic === 0 &&
        pendingLegacyReferences === 0 &&
        Number(plan.legacy_device_references_pending || 0) === 0 &&
        !(plan.invalid_skip_dynamic_reference_ids || []).length &&
        plan.scan_errors === 0 && plan.scan_complete === true &&
        plan.group_scan_complete === true &&
        plan.dashboard_scan_status === "complete" && !(plan.dashboard_blocked || 0);
      const readyYamlCount = (plan.items || []).filter((item) => item.status === "ready").length;
      const selectedYamlCount = readyYamlCount;
      const readyCount = selectedYamlCount
        + selectedGroupCount + selectedDashboardCount;
      const noOpPlan = !dlg.partialMigration &&
        plan.status === "nothing_to_migrate" && plan.total === 0;
      const applySafe = dlg.partialMigration
        ? plan.partial_migration === true && readyCount > 0 &&
          plan.preexisting_sdm_reference_scan_complete !== false &&
          !(plan.invalid_skip_dynamic_reference_ids || []).length
        : safe && (readyCount > 0 || noOpPlan);
      const hasPartialChild = (this._data?.logical_devices || []).some(
        (device) => device.partial_migration === true &&
          device.origin_source_id === dlg.logicalId
      );
      const partialAvailable = dlg.capabilityOnly && !dlg.partialMigration &&
        pendingLegacyReferences === 0 &&
        Number(plan.legacy_device_references_pending || 0) === 0 &&
        (hasPartialChild || (
          (plan.scan_complete !== true || plan.scan_errors > 0 ||
            plan.group_scan_complete !== true || plan.dashboard_scan_status !== "complete" ||
            plan.blocked > 0 || remainingDynamic > 0) &&
          readyYamlCount + readyDashboardCount + readyGroupReferenceCount > 0
        ));
      host.innerHTML = `<div class="overlay"><div class="dialog" role="dialog">
        <h2>${esc(this.t(dlg.capabilityOnly ? "mig_source_title" : "mig_device_title", { name: dlg.name }))}</h2>
        <p class="desc">${this.t(dlg.capabilityOnly ? "mig_source_desc" : "mig_device_desc")}</p>
        ${warnings.map((warning) => `<div class="banner" style="--c: var(--sdm-warn)">${esc(warning)}</div>`).join("")}
        ${dlg.partialMigration ? `<div class="banner" style="--c: var(--sdm-warn)">${this.t("mig_partial_notice")}</div>` : ""}
        ${dynamicRows ? `<p class="muted small">${esc(this.t("mig_device_dynamic_detail"))}</p><div class="mig-items">${dynamicRows}</div>` : ""}
        ${legacyDeviceRows ? `<section class="card" style="margin:10px 0;padding:12px">
          <h3>${this.t("legacy_device_title")} · ${legacyDeviceReferences.length}</h3>
          <p class="muted small">${this.t("legacy_device_text")}</p>
          <div class="mig-items">${legacyDeviceRows}</div>
        </section>` : ""}
        ${preexistingSdmDeviceRows ? `<section class="card" style="margin:10px 0;padding:12px">
          <h3>${this._lang === "nl" ? "Bestaande SDM-apparaatverwijzingen" : "Existing SDM device references"} · ${preexistingSdmDeviceReferences.length}</h3>
          <p class="muted small">${this._lang === "nl" ? "Deze automatisaties gebruiken al het SDM-apparaat. De verwijzingen worden herkend en niet opnieuw gemigreerd." : "These automations already target the SDM device. The references are recognized and will not be migrated again."}</p>
          <div class="mig-items">${preexistingSdmDeviceRows}</div>
        </section>` : ""}
        ${(!plan.scan_complete || plan.scan_errors) && !dlg.partialMigration ? `<div class="banner" style="--c: var(--sdm-err)">${this.t("mig_device_failed")}</div>` : ""}
        ${rows ? `<p class="muted small">${selectedYamlCount} veilige YAML-verwijzing(en) worden meegenomen.</p><div class="mig-items">${rows}</div>` : ""}
        ${groupRows ? `<p class="muted small">${selectedGroupCount} veilige groepsverwijzing(en) worden meegenomen; ${groupItems.filter((item) => item.status === "excluded").length} groepen uitgesloten.</p><div class="mig-items">${groupRows}</div>` : ""}
        ${plan.group_scan_complete === false ? `<div class="banner" style="--c: var(--sdm-err)">${esc(this.t("mig_device_group_scan_incomplete"))}</div>` : ""}
        ${dashboardRows ? `<p class="muted small">${selectedDashboardCount} veilige dashboardverwijzing(en) worden meegenomen.</p><div class="mig-items">${dashboardRows}</div>` : ""}
        ${dashboardScanRows ? `<p class="muted small">Dashboards die niet volledig konden worden gescand:</p><div class="mig-items">${dashboardScanRows}</div>` : ""}
        ${!rows && !dashboardRows && !dashboardScanRows && !groupRows && !legacyDeviceRows ? `<p class="muted small">${this.t("mig_device_none")}</p>` : ""}
        <div class="dlg-foot">
          <button class="btn" data-action="dlg-cancel" ${dlg.busy ? "disabled" : ""}>${dlg.busy ? this.t("busy") : this.t("cancel")}</button>
          ${partialAvailable ? "<button class=\"btn\" data-action=\"migration-partial-create\" " + (dlg.busy ? "disabled" : "") + ">" + this.t("mig_partial_create") + "</button>" : ""}
          <button class="btn primary" data-action="migration-device-apply"
            ${!applySafe || (dlg.partialMigration && readyCount === 0) || dlg.busy ? "disabled" : ""}>${dlg.busy ? this.t("busy") : this.t(noOpPlan ? "mig_device_noop_apply" : dlg.capabilityOnly ? "mig_source_apply" : "mig_device_apply")}</button>
        </div></div></div>`;
      return;
    }
    if (dlg.kind === "confirm") {
      const used = dlg.device.usage.total;
      host.innerHTML = `<div class="overlay"><div class="dialog" role="dialog">
        <h2>${this.t("remove_title")}</h2>
        <p class="desc">${esc(this.t("remove_text", { name: dlg.device.name }))}</p>
        ${used ? `<div class="banner" style="--c: var(--sdm-warn)">${esc(this.t("remove_used", { n: used }))}</div>` : ""}
        <div class="dlg-foot">
          <button class="btn" data-action="dlg-cancel">${this.t("cancel")}</button>
          <button class="btn danger" data-action="dlg-remove" ${dlg.busy ? "disabled" : ""}>${this.t("remove")}</button>
        </div></div></div>`;
      return;
    }
    // formulier
    const step = dlg.step;
    const title = step ? this.t(`step_${step}_title`) : this.t("busy");
    const desc = step ? this.t(`step_${step}_desc`, dlg.descriptionPlaceholders || {}) : "";
    const errors = dlg.errors || {};
    const fields = (dlg.schema || []).map((f) => this._fieldHtml(f, errors)).join("");
    const isLast = step && !["user", "manual", "device"].includes(step);
    host.innerHTML = `<div class="overlay"><div class="dialog" role="dialog" tabindex="-1">
      <h2>${esc(title)}</h2>${desc ? `<p class="desc">${esc(desc)}</p>` : ""}
      ${dlg.abort ? `<div class="banner" style="--c: var(--sdm-err)">${esc(dlg.abort)}</div>` : ""}
      ${dlg.submitError ? `<div class="banner" style="--c: var(--sdm-err)"><strong>Configuratiestap mislukt</strong><div>${esc(dlg.submitError)}</div></div>` : ""}
      ${fields}
      <div class="dlg-foot">
        <button class="btn" data-action="dlg-cancel">${dlg.abort ? this.t("close") : this.t("cancel")}</button>
        ${dlg.abort ? "" : `<button class="btn primary" data-action="dlg-submit" ${dlg.busy || !step ? "disabled" : ""}>${dlg.busy ? this.t("busy") : isLast ? this.t("save") : this.t("next")}</button>`}      </div></div></div>`;
    // Focus the dialog container for keyboard/screen-reader context, but
    // never autofocus a text field or native select on mobile.
    const dialog = host.querySelector(".dialog");
    if (dialog && !dlg.busy) dialog.focus();
  }

  // ---------------------------------------------------------------- opbouw
  _build() {
    if (this._built) return;
    this._built = true;
    const root = this.shadowRoot;
    root.innerHTML = `<style>${CSS}</style>
      <div class="page">
        <header class="top">
          <div class="menu" id="menu"></div>
          <img class="logo" id="logo" alt="">
          <div class="title"><h1>Smart Device Manager</h1><div class="sub" id="sub"></div></div>
          <div class="spacer"></div>
          <div id="topbtns"></div>
        </header>
        <nav class="tabs" id="tabs"></nav>
        <main id="content"></main>
        <footer class="f" id="footer"></footer>
      </div>
      <div id="dialog"></div><div class="toast" id="toast"></div>`;
    this._logoEl = root.getElementById("logo");
    const logo = (this._panel && this._panel.config && this._panel.config.logo) || "/smart_device_manager_static/logo.png";
    this._logoEl.src = logo;
    if (customElements.get("ha-menu-button")) {
      this._menu = document.createElement("ha-menu-button");
      this._menu.hass = this._hass;
      this._menu.narrow = this._narrow;
      root.getElementById("menu").appendChild(this._menu);
    }
    root.addEventListener("click", (ev) => this._onClick(ev));
    root.addEventListener("input", (ev) => this._onInput(ev));
    root.addEventListener("change", (ev) => this._onChange(ev));
    root.addEventListener("keydown", (ev) => this._onKeyDown(ev));
  }

  _onKeyDown(ev) {
    if (ev.key !== "Escape" || !this._dlg) return;
    if (this._dlg.openSelector) {
      ev.preventDefault();
      ev.stopPropagation();
      this._dlg.openSelector = null;
      this._renderDialog();
      return;
    }
    this._closeDialog();
  }

  async _onClick(ev) {
    const el = ev.target.closest("[data-action]");
    if (!el) {
      if (this._dlg?.openSelector && !ev.target.closest(".entity-select-menu, .entity-select-trigger")) {
        this._dlg.openSelector = null;
        this._renderDialog();
      }
      return;
    }
    const { action, value } = el.dataset;
    if (action === "tab") {
      this._tab = value;
      this._saveTab();
      this._renderAll();
      const needsLogicalDetails = (
        value === "logical" || value === "history"
      ) && this._data?.logical_details_loaded !== true;
      const needsDiscovery = (
        value === "migration" || value === "groups"
      ) && this._data?.discovery_loaded !== true;
      const needsLogbook = (
        value === "logbook" || value === "recovery"
      ) && this._data?.logbook_loaded !== true;
      if (needsLogicalDetails || needsDiscovery || needsLogbook) {
        void this._load(true);
      }
    }
    else if (action === "refresh") this._load();
    else if (action === "recovery-notice-dismiss") {
      this._migrationRecoveryNotice = null;
      this._lastHtml = "";
      this._renderContent();
    }
    else if (action === "flow-error-dismiss") {
      this._flowErrorNotice = null;
      try { window.sessionStorage?.removeItem("sdm-panel-flow-error"); } catch (e) { /* optioneel */ }
      this._lastHtml = "";
      this._renderContent();
    }
    else if (action === "logbook-clear") {
      const nl = this._lang === "nl";
      const confirmed = window.confirm(nl
        ? "Alle SDM-logboekgebeurtenissen wissen? Dit verwijdert geen migraties, rollbacktransacties, herstelbestanden of actieve diagnostische meldingen."
        : "Clear all SDM logbook events? This does not delete migrations, rollback transactions, recovery files or active diagnostic issues.");
      if (confirmed) {
        try {
          const result = await this._hass.callWS({
            type: "smart_device_manager/logbook_clear",
            confirm: true,
          });
          if (result?.success !== true) throw new Error("logbook_clear_not_confirmed");
          await this._refreshRecoveryHistory();
          this._logbookLimit = 100;
          this._showToast(nl
            ? `${result.removed_events || 0} logboekgebeurtenissen gewist.`
            : `${result.removed_events || 0} logbook events cleared.`);
          this._renderAll();
        } catch (err) {
          this._showToast(nl ? "Het logboek kon niet worden gewist." : "The logbook could not be cleared.");
        }
      }
    }
    else if (action === "logbook-more") {
      this._logbookLimit = Math.min(500, (this._logbookLimit || 100) + 100);
      this._renderContent();
    }
    else if (action === "recovery-history-more") {
      const total = Array.isArray(this._data?.migration_recovery) ? this._data.migration_recovery.length : 0;
      this._recoveryHistoryLimit = Math.min(total, (this._recoveryHistoryLimit || 100) + 100);
      this._renderContent();
    }
    else if (action === "nav") this._navigate(value);
    else if (action === "more-info") this._moreInfo(value);
    else if (action === "filter") { this._filter[el.dataset.scope] = value; this._renderContent(); }
    else if (action === "copy") this._copy(value);
    else if (action === "add") this._openFlow();
    else if (action === "edit") this._openFlow(value);
    else if (action === "whole-replacement-start") this._startWholeReplacement(value);
    else if (action === "whole-replacement-toggle-other") {
      if (this._dlg?.kind === "whole-replacement") {
        this._dlg.showOtherDevices = !this._dlg.showOtherDevices;
        this._renderDialog();
      }
    }
    else if (action === "whole-replacement-apply") this._applyWholeReplacement();
    else if (action === "whole-replacement-keep") this._commitWholeReplacement();
    else if (action === "logical-delete-start") this._startLogicalDelete(value);
    else if (action === "logical-delete-normal") this._applyLogicalDelete(false);
    else if (action === "logical-delete-keep-history") this._applyLogicalDelete(false, "keep");
    else if (action === "logical-delete-delete-history") this._applyLogicalDelete(false, "delete");
    else if (action === "logical-delete-rollback") this._rollbackLogicalDeleteTransaction(el.dataset.transactionId);
    else if (action === "logical-delete-force") this._applyLogicalDelete(true);
    else if (action === "replacement-rollback") this._rollbackReplacement(
      el.dataset.logical, el.dataset.transaction
    );
    else if (action === "replacement-accept") this._applyReplacement(
      el.dataset.logical, el.dataset.role, el.dataset.source, el.dataset.candidate
    );
    else if (action === "source-rename-accept") this._applySourceRename(
      el.dataset.logical, el.dataset.role, el.dataset.old, el.dataset.new, el.dataset.registryId
    );
    else if (action === "replacement-keep") this._finishReplacement("keep");
    else if (action === "replacement-cancel") this._closeDialog();
    else if (action === "rollback-artifacts-keep") this._resolveRollbackChoice(true);
    else if (action === "rollback-artifacts-delete") this._resolveRollbackChoice(false);
    else if (action === "rollback-artifacts-cancel") this._resolveRollbackChoice(null);
    else if (action === "rollback-mode-full") this._resolveRollbackChoice("full");
    else if (action === "rollback-mode-current") this._resolveRollbackChoice("keep-current-source");
    else if (action === "rollback-mode-cancel") this._resolveRollbackChoice(null);
    else if (action === "rollback-choice-keep") this._resolveRollbackChoice(true);
    else if (action === "rollback-choice-revert") this._resolveRollbackChoice(false);
    else if (action === "rollback-preexisting-restore") this._resolveRollbackChoice(true);
    else if (action === "rollback-preexisting-keep") this._resolveRollbackChoice(false);
    else if (action === "rollback-preexisting-cancel") this._resolveRollbackChoice(null);
    else if (action === "rollback-missing-skip") this._resolveRollbackChoice(true);
    else if (action === "rollback-missing-cancel") this._resolveRollbackChoice(null);
    else if (action === "rollback-missing-open-integrations") {
      this._resolveRollbackChoice(null);
      this._navigate(value || "/config/integrations");
    }
    else if (action === "source-visibility") this._setSourceVisibility(
      el.dataset.logical, el.dataset.entity, el.dataset.hidden === "true"
    );
    else if (action === "source-visibility-all") {
      const parentId = el.dataset.parent;
      const devices = (this._data.logical_devices || []).filter((device) =>
        (device.parent_id || device.id) === parentId
      );
      this._setDeviceSourceVisibility(devices, parentId, el.dataset.hidden === "true");
    }
    else if (action === "device-ignore") this._setDeviceIgnored(
      el.dataset.deviceId, el.dataset.name, el.dataset.ignored === "true"
    );
    else if (action === "group-exclusion") this._setGroupExcluded(
      el.dataset.groupEntryId, el.dataset.excluded === "true"
    );
    else if (action === "capability-ack") this._acknowledgeCapabilityChanges(value, el.dataset.reviewToken);
    else if (action === "capability-add") this._openFlowForCapabilitySuggestion({
      entity_id: el.dataset.sourceEntity,
      name: el.dataset.sourceName,
      domain: el.dataset.sourceDomain,
    });
    else if (action === "migration-source") this._openDeviceMigration(value, true);
    else if (action === "migration-device") this._openDeviceMigration(value, false, el.dataset.name || null);
    else if (action === "migration-physical") this._openPhysicalDeviceMigration(value, el.dataset.name || value);
    else if (action === "manual-reference-ignore") this._setManualReferenceIgnored(
      el.dataset.referenceId, el.dataset.kind, el.dataset.logicalId || null,
      el.dataset.ignored === "true", el.dataset.physicalDeviceId || null
    );
    else if (action === "migration-device-apply") this._applyDeviceMigration();
    else if (action === "migration-partial-create") this._createPartialMigrationDevice();
    else if (action === "yaml-migration-rollback") this._rollbackYamlMigration(value);
    else if (action === "recovery-delete") this._deleteRecoveryTransaction(value);
    else if (action === "remove") this._confirmRemove(value);
    else if (action === "toggle-sources") {
      const key = `sources:${value}`;
      if (this._expanded.has(key)) this._expanded.delete(key);
      else this._expanded.add(key);
      this._renderContent();
    }
    else if (action === "field-select-toggle") {
      if (!this._dlg) return;
      this._dlg.openSelector = this._dlg.openSelector === el.dataset.field ? null : el.dataset.field;
      this._renderDialog();
    }
    else if (action === "field-select-option") {
      if (!this._dlg) return;
      this._dlg.values[el.dataset.field] = el.dataset.value || "";
      this._dlg.openSelector = null;
      this._renderDialog();
    }
    else if (action === "dlg-cancel") this._closeDialog();
    else if (action === "dlg-submit") this._flowSubmit();
    else if (action === "dlg-remove") this._doRemove();
    else if (action === "toggle") {
      if (this._expanded.has(value)) this._expanded.delete(value); else this._expanded.add(value);
      this._renderContent();
    }
  }
  _onInput(ev) {
    const input = ev.target;
    if (input?.dataset?.wholeReplacementSearch !== undefined && this._dlg?.kind === "whole-replacement") {
      const query = String(input.value || "").trim().toLocaleLowerCase();
      this._dlg.deviceSearch = query;
      const options = this.shadowRoot?.querySelectorAll("[data-whole-replacement-option]") || [];
      options.forEach((option) => {
        const matches = !query || (option.dataset.search || "").includes(query);
        const standard = option.dataset.standard === "true";
        option.hidden = option.value !== this._dlg.selectedDeviceId &&
          (!matches || (!standard && !this._dlg.showOtherDevices && !query));
      });
      return;
    }
    if (input?.dataset?.selectorSearch && this._dlg) {
      const field = input.dataset.selectorSearch;
      const query = String(input.value || "").trim().toLocaleLowerCase();
      const menu = input.closest(".entity-select-menu");
      menu?.querySelectorAll("[data-selector-option]").forEach((option) => {
        option.hidden = query !== "" && !option.textContent.toLocaleLowerCase().includes(query);
      });
      return;
    }
    if (input && input.dataset && input.dataset.logFilter === "device") {
      this._logFilters.device = input.value || "";
      this._renderContent();
      return;
    }
    if (input && input.dataset && input.dataset.field && this._dlg) {
      this._dlg.values[input.dataset.field] = input.value;
      return;
    }
    if (input && input.dataset && input.dataset.scope) {
      this._search[input.dataset.scope] = input.value;
      this._renderContent();
    }
  }

  _onChange(ev) {
    const input = ev.target;
        if (input?.dataset?.wholeReplacementDevice !== undefined &&
      ["whole-replacement", "whole-replacement-button"].includes(this._dlg?.kind)) {
      this._dlg.selectedDeviceId = input.value || "";
      this._dlg.candidateEntities = {};
      const device = (this._dlg.preview?.devices || []).find((item) => item.device_id === input.value);
      if (this._dlg.kind === "whole-replacement-button") {
        const defaults = {};
        for (const [action, logicalType] of Object.entries(this._dlg.preview?.current_action_map || {})) {
          if (device?.actions?.includes(action) && !defaults[logicalType]) defaults[logicalType] = action;
        }
        this._dlg.actionMapping = defaults;
        this._dlg.newActions = [];
      } else {
        for (const capability of (device?.capabilities || [])) {
          if (capability.candidates?.length === 1) this._dlg.candidateEntities[capability.logical_id] = capability.candidates[0].entity_id;
        }
      }
      this._renderDialog();
      return;
    }
    if (input?.dataset?.wholeReplacementAction && this._dlg?.kind === "whole-replacement-button") {
      if (input.value) {
        this._dlg.actionMapping[input.dataset.wholeReplacementAction] = input.value;
        this._dlg.newActions = (this._dlg.newActions || []).filter((action) => action !== input.value);
      } else delete this._dlg.actionMapping[input.dataset.wholeReplacementAction];
      this._renderDialog();
      return;
    }
    if (input?.dataset?.wholeReplacementNewAction && this._dlg?.kind === "whole-replacement-button") {
      const selected = new Set(this._dlg.newActions || []);
      if (input.checked) selected.add(input.dataset.wholeReplacementNewAction);
      else selected.delete(input.dataset.wholeReplacementNewAction);
      this._dlg.newActions = [...selected];
      this._renderDialog();
      return;
    }
    if (input?.dataset?.wholeReplacementCapability && this._dlg?.kind === "whole-replacement") {
      if (input.value) this._dlg.candidateEntities[input.dataset.wholeReplacementCapability] = input.value;
      else delete this._dlg.candidateEntities[input.dataset.wholeReplacementCapability];
      this._renderDialog();
      return;
    }
    if (input?.dataset?.replacementCapability && this._dlg?.kind === "replacement-missing") {
      this._dlg.candidateEntities[input.dataset.replacementCapability] = input.value;
      return;
    }
    if (input?.dataset?.field && this._dlg) {
      // Native select controls reliably emit change in Android WebView even
      // when an input event is not forwarded. Keep the flow model in sync.
      this._dlg.values[input.dataset.field] = input.value;
      return;
    }
    if (!input || !input.dataset || !input.dataset.logFilter) return;
    const key = input.dataset.logFilter;
    if (["type", "severity", "from", "to"].includes(key)) {
      this._logFilters[key] = input.value || "all";
      this._renderContent();
    }
  }

  _scheduleRender() {
    if (this._renderTimer) return;
    this._renderTimer = setTimeout(() => { this._renderTimer = null; this._renderContent(); }, 700);
  }

  _apiContractCompatible() {
    return Number(this._data?.api_contract_version) === REQUIRED_API_CONTRACT_VERSION;
  }

  _logicalDeviceCount() {
    return new Set(
      (this._data?.logical_devices || []).map((device) => device.parent_id || device.id),
    ).size;
  }

  _logicalDeviceTypeCounts() {
    const types = new Map();
    for (const device of this._data?.logical_devices || []) {
      if (!types.has(device.type)) types.set(device.type, new Set());
      types.get(device.type).add(device.parent_id || device.id);
    }
    return types;
  }

  _renderAll() {
    if (!this._built) return;
    const root = this.shadowRoot;
    const d = this._data;
    root.getElementById("sub").textContent = d
      ? `v${d.version} · ${d.ha.devices} ${this._lang === "nl" ? "apparaten" : "devices"} · ${d.ha.entities} ${this._lang === "nl" ? "entiteiten" : "entities"}`
      : "";
    root.getElementById("topbtns").innerHTML = `
      <button class="btn" data-action="refresh">${this.icon("mdi:refresh", 18)} ${this.t("refresh")}</button>
      ${!d || this._apiContractCompatible() ? `<button class="btn primary" data-action="add">${this.icon("mdi:plus", 18)} ${this.t("add")}</button>` : ""}`;
    const migrationGroups = d ? this._migrationPhysicalGroups() : { physical: [], logical: [] };
    const migrationDeviceCount = migrationGroups.physical.length + migrationGroups.logical.length;
    const counts = d ? {
      logical: this._logicalDeviceCount(),
      zigbee: d.zigbee_devices.length,
      // The badge counts actionable migration work, not global review warnings.
      migration: this._migrationBadgeLoaded ? this._migrationBadgeCount : "…",
    } : { migration: "…" };
    const tabs = [["overview", "tab_overview"], ["logical", "tab_logical"], ["history", "tab_history"], ["zigbee", "tab_zigbee"], ["migration", "tab_migration"], ["groups", "tab_groups"], ["recovery", "tab_recovery"], ["logbook", "tab_logbook"]];
    root.getElementById("tabs").innerHTML = tabs.map(([id, label]) =>
      `<button class="tab ${this._tab === id ? "on" : ""}" data-action="tab" data-value="${id}">${this.t(label)}${
        counts[id] !== undefined && counts[id] !== 0 ? `<span class="count">${counts[id]}</span>` : ""}</button>`).join("");
    root.getElementById("footer").textContent = d ? `${this.t("footer")} v${d.version}` : "";
    this._lastHtml = "";
    this._renderContent();
  }

  _renderContent() {
    if (!this._built) return;
    const content = this.shadowRoot.getElementById("content");
    let html;
    if (this._data && !this._apiContractCompatible()) {
      html = `<div class="error" role="alert">${this.t("api_contract_mismatch")}<br><br><button class="btn" data-action="refresh">${this.t("retry")}</button></div>`;
    } else if (this._error) {
      html = `<div class="error" role="alert">${this.t("load_error")}<br><br><button class="btn" data-action="refresh">${this.t("retry")}</button></div>`;
    } else if (!this._data) {
      html = `<div class="loading">${this.t("loading")}</div>`;
    } else if (((this._tab === "logical" || this._tab === "history" || this._tab === "migration" || this._tab === "groups" || this._tab === "logbook" || this._tab === "recovery") && this._deferredLoadError)) {
      html = `<div class="error" role="alert">${this.t("load_error")}<br><br><button class="btn" data-action="refresh">${this.t("retry")}</button></div>`;
    } else if (((this._tab === "logical" || this._tab === "history") && !this._data.logical_details_loaded)
      || ((this._tab === "migration" || this._tab === "groups") && !this._data.discovery_loaded)
      || ((this._tab === "logbook" || this._tab === "recovery") && !this._data.logbook_loaded)) {
      html = `<div class="loading">${this.t("loading")}</div>`;
    } else if (this._tab === "overview") html = this._viewOverview();
    else if (this._tab === "logical") html = this._viewLogical();
    else if (this._tab === "history") html = this._viewHistory();
    else if (this._tab === "zigbee") html = this._viewZigbee();
    else if (this._tab === "migration") html = this._viewMigration();
    else if (this._tab === "groups") html = this._viewGroups();
    else if (this._tab === "recovery") html = this._viewRecovery();
    else html = this._viewLogbook();
    // Overview and Zigbee can still render the last known snapshot after a
    // transient WebSocket failure. Make that stale state explicit and provide
    // a retry action instead of silently presenting it as current.
    if (
      this._deferredLoadError
      && this._data
      && (this._tab === "overview" || this._tab === "zigbee")
    ) {
      html = `<div class="error" role="alert">${this.t("load_error")}<br><br><button class="btn" data-action="refresh">${this.t("retry")}</button></div>` + html;
    }
    if (html === this._lastHtml) return;
    if (this._flowErrorNotice) {
      html = `<div class="banner" style="--c: var(--sdm-err)"><strong>Fout bij bronwijziging</strong><div>${esc(this._flowErrorNotice)}</div><button class="btn small" data-action="flow-error-dismiss">Melding sluiten</button></div>` + html;
    }
    // behoud focus en cursor van het zoekveld
    const active = this.shadowRoot.activeElement;
    const focus = active && active.dataset && (active.dataset.scope || active.dataset.logFilter)
      ? { scope: active.dataset.scope, logFilter: active.dataset.logFilter, pos: active.selectionStart } : null;
    const scrollTop = this.scrollTop;
    content.innerHTML = html;
    this._lastHtml = html;
    this.scrollTop = scrollTop;
    if (focus) {
      const input = focus.logFilter
        ? content.querySelector(`[data-log-filter="${focus.logFilter}"]`)
        : content.querySelector(`input[data-scope="${focus.scope}"]`);
      if (input) { input.focus(); try { input.setSelectionRange(focus.pos, focus.pos); } catch (e) { /* ok */ } }
    }
  }

  // ---------------------------------------------------------------- migratie berekenen
  _migration() {
    const d = this._data;
    const perDevice = [];
    const todoMap = new Map();
    let viaSource = 0;
    let viaSdm = 0;
    for (const dev of d.logical_devices) {
      const seen = new Set();
      for (const src of dev.sources) {
        if (src.ignored) continue;
        for (const [group, items] of this._usageLists(this._srcUsage(src))) {
          for (const item of items) {
            const key = `${group}:${item.entity_id}`;
            if (!seen.has(key)) seen.add(key);
            if (!todoMap.has(key)) todoMap.set(key, { group, item, devices: new Map() });
            todoMap.get(key).devices.set(dev.id, dev);
          }
        }
      }
      // Wanneer alle fysieke bronnen van dit logische apparaat genegeerd zijn,
      // hoort ook het reeds gemigreerde gebruik niet in de migratievoortgang.
      // Bij minstens één actieve bron blijft het SDM-gebruik wel meetellen.
      const allSourcesIgnored =
        dev.sources.length > 0 && dev.sources.every((src) => src.ignored);
      const logicalTotal = allSourcesIgnored ? 0 : this._devUsage(dev).total;
      viaSource += seen.size;
      viaSdm += logicalTotal;
      perDevice.push({ dev, source: seen.size, sdm: logicalTotal });
    }
    const total = viaSource + viaSdm;
    return {
      perDevice, viaSource, viaSdm, total,
      pct: total ? Math.round((viaSdm / total) * 100) : null,
      todo: [...todoMap.values()],
    };
  }

  _migrationPhysicalGroups() {
    const physical = new Map();
    const logical = new Map();
    const ensureGroup = (collection, id, name) => {
      if (!collection.has(id)) collection.set(id, { id, name: name || id, items: new Map() });
      else if (name && collection.get(id).name === id) collection.get(id).name = name;
      return collection.get(id);
    };
    for (const dev of this._data?.logical_devices || []) {
      for (const source of dev.sources || []) {
        if (source.ignored) continue;
        const isPhysical = typeof source.device_id === "string" && source.device_id.length > 0;
        const collection = isPhysical ? physical : logical;
        const id = isPhysical ? source.device_id : dev.id;
        for (const [group, items] of this._usageLists(this._srcUsage(source))) {
          for (const item of items) {
            const target = ensureGroup(
              collection,
              id,
              isPhysical ? (source.device_name || dev.name || id) : dev.name,
            );
            const itemKey = [group, item.entity_id, source.id, dev.id].join(":");
            target.items.set(itemKey, { group, item, dev, source });
          }
        }
      }
    }

    // Legacy device_id references are review warnings, not entity usages.
    // They are shown only in the selected device's migration preview and must
    // never create migration groups or inflate the migration badge.
    const normalize = (collection) => [...collection.values()].map((group) => ({
      ...group,
      items: [...group.items.values()],
    }));
    return { physical: normalize(physical), logical: normalize(logical) };
  }

  // ---------------------------------------------------------------- weergave: overzicht
  _issueText(issue) {
    const count = Number(issue.count) || 0;
    const logicalDevices = this._lang === "nl"
      ? `${count} ${count === 1 ? "logisch apparaat" : "logische apparaten"}`
      : `${count} logical device${count === 1 ? "" : "s"}`;
    return this.t(`i_${issue.code}`, {
      device: issue.device,
      source: issue.source,
      count: issue.count,
      logical_devices: logicalDevices,
    });
  }

  _viewOverview() {
    const d = this._data;
    const mig = this._migration();
    const onFallback = d.issues.filter((i) => i.code === "on_fallback").length;
    const issues = d.issues;
    const worst = issues.some((i) => i.level === "error") ? "err" : issues.some((i) => i.level === "warning") ? "warn" : "ok";
    const z = d.zigbee;
    const bridgeUp = z.mqtt_available && z.bridge_state === "online";
    const kpi = (icon, cls, num, label, sub) => `
      <div class="card kpi"><div class="bubble ${cls}">${this.icon(icon, 26)}</div>
      <div><div class="num">${num}</div><div class="lbl">${label}</div><div class="sub">${sub}</div></div></div>`;
    // The type breakdown counts unique logical parent devices.
    const types = this._logicalDeviceTypeCounts();
    const issueRows = issues.length
      ? issues.map((i) => `<div class="row"><span class="dot ${i.level === "error" ? "err" : i.level === "warning" ? "warn" : "info"}"></span><div>${esc(this._issueText(i))}</div></div>`).join("")
      : `<div class="allok">${this.icon("mdi:check-circle", 26)} ${this.t("all_ok")}</div>`;
    return `
      <div class="grid kpis">
        ${kpi("mdi:swap-horizontal-circle", "ok", this._logicalDeviceCount(), this.t("kpi_logical"),
          onFallback ? this.t("kpi_logical_sub_fallback", { n: onFallback }) : this.t("kpi_logical_sub_ok"))}
        ${kpi("mdi:zigbee", bridgeUp ? "ok" : "warn", z.inventory_received ? z.device_count : this.t("unknown"), this.t("kpi_zigbee"),
          `${this.t("bridge")}: ${z.mqtt_available ? esc(z.bridge_state || this.t("unknown")) : this.t("mqtt_missing")}${z.version ? " · " + esc(z.version) : ""}`)}
        ${kpi("mdi:progress-check", "info", !d.discovery_loaded || mig.pct === null ? "–" : `${mig.pct}%`, this.t("kpi_migration"),
          !d.discovery_loaded ? this.t("inventory_not_loaded") : (mig.total ? this.t("kpi_migration_sub", { a: mig.viaSdm, b: mig.total }) : this.t("kpi_migration_none")))}
        ${kpi(worst === "ok" ? "mdi:shield-check" : "mdi:alert-circle", worst, issues.length || "0", this.t("kpi_issues"),
          issues.length ? "" : this.t("kpi_issues_none"))}
      </div>
      <div class="grid two">
        <div class="card"><h2>${this.t("status")}</h2>${issueRows}</div>
        <div class="grid">
          <div class="card"><h2>${this.t("quick")}</h2>
            <p class="muted small" style="margin:0 0 14px">${this.t("quick_text")}</p>
            <div class="foot" style="margin-top:0">
              <button class="btn primary small" data-action="add">${this.icon("mdi:plus", 16)} ${this.t("add")}</button>
              <button class="btn small" data-action="nav" data-value="${INTEGRATION_PATH}">${this.icon("mdi:cog", 16)} ${this.t("settings")}</button>
            </div></div>
          <div class="card"><h2>${this.t("types")}</h2>
            <div class="chips">${types.size
              ? [...types.entries()].map(([k, deviceIds]) => `<span class="chip neutral">${this.icon(TYPE_ICONS[k] || "mdi:devices", 14)} ${esc(this.typeLabel(k))} · ${deviceIds.size}</span>`).join("")
              : `<span class="muted small">${this.t("no_logical")}</span>`}</div></div>
        </div>
      </div>`;
  }

  // ---------------------------------------------------------------- vervangingsdetectie
  _replacementBlock() {
    const proposals = this._data.replacement_suggestions || [];
    const renames = this._data.source_rename_suggestions || [];
    if (!proposals.length && !renames.length) return "";
    return `<div class="card">
      ${renames.length ? `<h2>Hernoemde fysieke bronnen</h2>
        <p class="muted small">Home Assistant heeft een entity_id gewijzigd. SDM heeft dezelfde registry-identiteit herkend. De bron blijft ongewijzigd totdat je de nieuwe ID expliciet bevestigt.</p>
        ${renames.map((item) => `<div class="todo">
          <div><div class="name-cell">${esc(item.logical_name)} · ${item.source_role === "fallback" ? "reservebron" : "hoofdbron"}</div>
            <div class="muted small">Oud: <code>${esc(item.old_entity_id)}</code></div>
            <div class="muted small">Nieuw: <code>${esc(item.new_entity_id)}</code></div>
            <button class="btn small primary" data-action="source-rename-accept"
              data-logical="${esc(item.logical_id)}" data-role="${esc(item.source_role)}"
              data-old="${esc(item.old_entity_id)}" data-new="${esc(item.new_entity_id)}"
              data-registry-id="${esc(item.registry_entry_id)}">Nieuwe entity_id bevestigen</button>
          </div></div>`).join("")}` : ""}
      ${proposals.length ? `<h2>Vervangingsvoorstellen</h2>
        <p class="muted small">SDM heeft mogelijke vervangers gevonden. Er verandert niets voordat je een voorstel bevestigt.</p>
        ${proposals.map((p) => `<div class="todo">
          <div><div class="name-cell">${esc(p.logical_name)} · ${esc(this.t(p.source_role))}</div>
            <div class="muted small">Huidige bron: ${esc(p.source_entity)}</div>
            ${p.candidates.map((candidate) => `<div class="src">
              <span class="id">${esc(candidate.name || candidate.entity_id)}</span>
              <span class="chip neutral">${esc(candidate.reason)}</span>
              <button class="btn small primary" data-action="replacement-accept"
                data-logical="${esc(p.logical_id)}" data-role="${esc(p.source_role)}"
                data-source="${esc(p.source_entity)}" data-candidate="${esc(candidate.entity_id)}">
                Koppeling vervangen
              </button>
            </div>`).join("")}
          </div></div>`).join("")}` : ""}
    </div>`;
  }

  _viewHistory() {
    const nl = this._lang === "nl";
    const transactions = new Map();
    for (const device of (this._data.logical_devices || [])) {
      const records = Array.isArray(device.replacement_history) ? device.replacement_history : [];
      const activeRecords = records.filter((item) => item && item.status !== "rolled_back");
      const latestActiveId = activeRecords.length
        ? activeRecords[activeRecords.length - 1].transaction_id : null;
      for (const item of records) {
        if (!item || typeof item.transaction_id !== "string" || !item.transaction_id) continue;
        if (!transactions.has(item.transaction_id)) {
          transactions.set(item.transaction_id, {
            ...item,
            transaction_id: item.transaction_id,
            parent_name: device.parent_name || device.name,
            parent_id: item.parent_id || device.parent_id || device.id,
            created_at: item.created_at || "",
            items: [],
          });
        }
        transactions.get(item.transaction_id).items.push({
          ...item,
          logical_id: device.id,
          logical_name: device.name,
          latest_for_capability: item.transaction_id === latestActiveId,
        });
      }
    }

    const history = [...transactions.values()].sort((a, b) =>
      String(b.created_at || "").localeCompare(String(a.created_at || ""))
    );
    if (!history.length) {
      return `<div class="card empty">
        ${this.icon("mdi:history", 42)}
        <h2>${nl ? "Geschiedenis bronvervangingen" : "Source replacement history"}</h2>
        <p>${nl ? "Er zijn nog geen fysieke bronvervangingen geregistreerd." : "No physical source replacements have been recorded yet."}</p>
      </div>`;
    }

    const rows = history.map((transaction) => {
      const key = `source-history:${transaction.transaction_id}`;
      const expanded = this._expanded?.has(key) === true;
      const items = transaction.items || [];
      const expected = Number.isInteger(transaction.transaction_size)
        ? transaction.transaction_size : items.length;
      const complete = items.length === expected;
      const rolledBackCount = items.filter((item) => item.status === "rolled_back").length;
      const rolledBack = rolledBackCount === items.length;
      const partiallyRolledBack = rolledBackCount > 0 && !rolledBack;
      const rollbackSupported = items.every((item) => item.rollback_supported !== false);
      const latest = items.every((item) => item.latest_for_capability);
      const canRollback = !rolledBack && !partiallyRolledBack && rollbackSupported && complete && latest;
      const status = rolledBack
        ? { label: nl ? "Teruggedraaid" : "Rolled back", cls: "ok" }
        : partiallyRolledBack
          ? { label: nl ? "Gedeeltelijk teruggedraaid" : "Partially rolled back", cls: "warn" }
          : !rollbackSupported
            ? { label: nl ? "Niet veilig herstelbaar" : "Not safely reversible", cls: "warn" }
            : { label: nl ? "Actief" : "Active", cls: "neutral" };
      const date = transaction.created_at ? new Date(transaction.created_at).toLocaleString() : "";
      const detailRows = items.map((item) => {
        const after = item.after || {};
        const capabilityState = after.capability_removed
          ? `<span class="chip warn">${nl ? "Verwijderd" : "Removed"}</span>`
          : after.source_suspended
            ? `<span class="chip warn">${nl ? "Behouden en opgeschort" : "Kept and suspended"}</span>`
            : "";
        return `<div class="src">
          <div style="min-width:0;flex:1">
            <div class="name-cell">${esc(item.logical_name || (nl ? "SDM-functie" : "SDM capability"))}</div>
            <div class="muted small">${esc(this.t(item.source_role || "primary"))}</div>
            <div class="muted small"><code>${esc(item.source_from || "–")}</code> → <code>${esc(item.source_to || "–")}</code></div>
            ${capabilityState}
          </div>
        </div>`;
      }).join("");
      const rollbackDate = items.find((item) => item.rolled_back_at)?.rolled_back_at;
      const rollbackDateLabel = rollbackDate && !Number.isNaN(Date.parse(rollbackDate))
        ? new Date(rollbackDate).toLocaleString() : (rollbackDate || "");
      const action = rolledBack
        ? `<span class="muted small">${nl ? "Teruggedraaid op" : "Rolled back on"} ${esc(rollbackDateLabel)}</span>`
        : !complete
          ? `<span class="muted small">${nl ? "Geschiedenis onvolledig; terugdraaien is geblokkeerd." : "History is incomplete; rollback is blocked."}</span>`
          : !rollbackSupported
            ? `<span class="muted small">${nl ? "Deze vervanging bevat een functie die niet veilig kan worden teruggedraaid." : "This replacement includes a capability that cannot be safely rolled back."}</span>`
            : !latest
              ? `<span class="muted small">${nl ? "Draai eerst de nieuwere bronvervanging(en) terug." : "Roll back newer source replacements first."}</span>`
              : `<button class="btn small danger" data-action="replacement-rollback"
                  data-logical="${esc(items[0]?.logical_id || transaction.parent_id)}"
                  data-transaction="${esc(transaction.transaction_id)}">${nl ? "Vorige bron herstellen" : "Restore previous source"}</button>`;
      return `<div class="card">
        <div class="head">
          <div style="flex:1;min-width:0">
            <div class="name">${esc(transaction.parent_name || (nl ? "Logisch apparaat" : "Logical device"))}</div>
            <div class="muted small">${esc(date)} · ${items.length}/${expected} ${nl ? "functies" : "capabilities"}</div>
          </div>
          <span class="chip ${status.cls}">${status.label}</span>
        </div>
        <button class="source-toggle" type="button" data-action="toggle" data-value="${esc(key)}" aria-expanded="${expanded}">
          <span class="source-toggle-label">${nl ? "Details bronvervanging" : "Replacement details"}</span>
          ${this.icon(expanded ? "mdi:chevron-up" : "mdi:chevron-down", 18)}
        </button>
        ${expanded ? `<div class="function-details">
          ${detailRows}
          <div class="foot">${action}</div>
        </div>` : ""}
      </div>`;
    }).join("");

    return `<div class="grid">
      <div class="card">
        <h2>${nl ? "Geschiedenis bronvervangingen" : "Source replacement history"}</h2>
        <p class="muted small">${nl
          ? "Elke volledige fysieke bronvervanging staat als één dossier. Open een dossier voor de betrokken functies en de herstelstatus. Teruggedraaide vervangingen blijven zichtbaar."
          : "Each complete physical source replacement is shown as one record. Expand it to review affected capabilities and rollback status. Rolled-back replacements remain visible."}</p>
        <div class="muted small">${history.length} ${nl ? "vervangingsdossier(s)" : "replacement record(s)"}</div>
      </div>
      ${rows}
    </div>`;
  }

  async _rollbackReplacement(logicalId, transactionId) {
    if (!logicalId || !transactionId) return;
    const accepted = window.confirm(
      "Wil je deze bronvervanging terugdraaien? SDM herstelt alle functies uit dezelfde vervanging. Dit kan alleen als alle vorige fysieke bronnen nog beschikbaar zijn."
    );
    if (!accepted) return;
    try {
      const result = await this._hass.callWS({
        type: "smart_device_manager/replacement_rollback",
        logical_id: logicalId,
        transaction_id: transactionId,
      });
      const count = result?.restored_capabilities?.length || 0;
      this._showToast(`${count} functie(s) teruggezet naar de vorige bron.`);
      await this._refreshSoon(true);
    } catch (err) {
      this._showReplacementError(err);
      await this._load(true);
    }
  }

  async _setSourceVisibility(logicalId, entityId, hidden) {
    if (!logicalId || !entityId) return;
    if (hidden && !window.confirm(this.t("source_hide_confirm"))) return;
    try {
      const result = await this._hass.callWS({
        type: "smart_device_manager/source_visibility",
        logical_id: logicalId,
        entity_id: entityId,
        hidden,
      });
      if (result?.success !== true) throw new Error("source_visibility_not_confirmed");
      await this._load(true, true);
    } catch (err) {
      this._showToast(this.t("source_visibility_failed") + " " + String(err?.message || err?.code || ""));
      await this._load(true, true);
    }
  }

  _sourceVisibilityControl(devices, parentId) {
    const sources = [...new Map((devices || []).flatMap((device) =>
      (device.sources || [])
        .filter((source) => source.kind === "entity" && source.can_toggle_visibility)
        .map((source) => [source.id, { ...source, logical_id: device.id }])
    )).values()];
    if (!sources.length) return "";
    const hiddenCount = sources.filter((source) => source.hidden_by_sdm).length;
    const allHidden = hiddenCount === sources.length;
    const mixed = hiddenCount > 0 && !allHidden;
    const nextHidden = !allHidden;
    const label = this.t(nextHidden ? "source_hide_all" : "source_show_all");
    const stateLabel = mixed ? this.t("source_mixed") : this.t(allHidden ? "source_hidden" : "source_visible");
    return `<span class="source-visibility-control source-visibility-master">
      <span class="muted small">${stateLabel}</span>
      <button type="button" class="source-visibility-switch" role="switch" aria-checked="${String(allHidden)}"
        data-mixed="${String(mixed)}" aria-label="${stateLabel}. ${label}" title="${label}" data-action="source-visibility-all"
        data-parent="${esc(parentId)}" data-hidden="${nextHidden ? "true" : "false"}"></button>
    </span>`;
  }

  async _setDeviceSourceVisibility(devices, parentId, hidden) {
    const sources = [...new Map((devices || []).flatMap((device) =>
      (device.sources || [])
        .filter((source) => source.kind === "entity" && source.can_toggle_visibility
          && (hidden ? !source.hidden_by_sdm : source.hidden_by_sdm))
        .map((source) => [source.id, { ...source, logical_id: device.id }])
    )).values()];
    if (!sources.length) return;
    if (hidden && !window.confirm(this.t("source_hide_all_confirm"))) return;
    try {
      const result = await this._hass.callWS({
        type: "smart_device_manager/source_visibility",
        parent_id: parentId,
        hidden,
      });
      if (result?.success !== true) throw new Error("source_visibility_not_confirmed");
      this._showToast(hidden ? this.t("source_hidden") : this.t("source_visible"));
    } catch (_err) {
      this._showToast(this.t("source_visibility_failed"));
    }
    await this._load(true, true);
  }

  async _setDeviceIgnored(deviceId, name, ignored) {
    if (!deviceId || !name) return;
    try {
      await this._hass.callWS({
        type: "smart_device_manager/device_ignore",
        device_id: deviceId,
        name,
        ignored,
      });
      this._showToast(ignored ? "Het apparaat wordt overgeslagen bij migratie." : "Het apparaat telt opnieuw mee voor migratie.");
      await this._refreshSoon(true);
    } catch (err) {
      this._showToast("De instelling kon niet worden opgeslagen. Vernieuw het overzicht en probeer opnieuw.");
      await this._load(true);
    }
  }

  async _setGroupExcluded(groupEntryId, excluded) {
    if (!groupEntryId) return;
    try {
      await this._hass.callWS({
        type: "smart_device_manager/group_exclusion",
        group_entry_id: groupEntryId,
        excluded,
      });
      this._showToast(this.t(excluded ? "group_saved" : "group_restored"));
      await this._load(true, true);
    } catch (err) {
      this._showToast(this.t("group_save_failed"));
      await this._load(true);
    }
  }

  async _acknowledgeCapabilityChanges(logicalId, reviewToken) {
    if (!logicalId || !reviewToken) return;
    this._capabilityAckInProgress ||= new Set();
    const requestKey = JSON.stringify([logicalId, reviewToken]);
    if (this._capabilityAckInProgress.has(requestKey)) {
      this._showToast(this.t("busy"));
      return;
    }
    this._capabilityAckInProgress.add(requestKey);
    try {
      await this._hass.callWS({
        type: "smart_device_manager/capability_acknowledge",
        logical_id: logicalId,
        review_token: reviewToken,
      });
      this._showToast(this.t("capability_ack_success"));
      await this._load(true);
    } catch (err) {
      this._showToast("De wijziging kon niet worden bevestigd. Vernieuw het overzicht en probeer opnieuw.");
      await this._load(true);
    } finally {
      this._capabilityAckInProgress.delete(requestKey);
    }
  }

  async _applyReplacement(logicalId, role, sourceEntity, candidateEntity) {
    this._replacementInProgress ||= new Set();
    const requestKey = JSON.stringify([logicalId, role, sourceEntity, candidateEntity]);
    if (this._replacementInProgress.has(requestKey)) {
      this._showToast(this.t("busy"));
      return;
    }
    this._replacementInProgress.add(requestKey);
    try {
      const preview = await this._hass.callWS({
        type: "smart_device_manager/replacement_preview",
        logical_id: logicalId,
        source_role: role,
        source_entity: sourceEntity,
        candidate_entity: candidateEntity,
      });
      const missing = preview?.missing_capabilities || [];
      const capabilities = preview?.capabilities || [];
      if (missing.length || capabilities.length) {
        const candidateEntities = {};
        for (const item of capabilities) {
          if (item.logical_id === logicalId) candidateEntities[item.logical_id] = candidateEntity;
          else if (item.candidates?.length === 1) candidateEntities[item.logical_id] = item.candidates[0].entity_id;
        }
        this._dlg = {
          kind: "replacement-missing",
          logicalId, role, sourceEntity, candidateEntity,
          missing, capabilities, candidateEntities,
          missingIds: preview?.missing_capability_ids || missing.map((item) => item.logical_id),
          busy: false,
        };
        this._renderDialog();
        return;
      }
      const accepted = window.confirm(
        `Wil je ${sourceEntity} voor ${role === "primary" ? "de hoofdbron" : "de extra knopbron"} vervangen door ${candidateEntity}?`
      );
      if (!accepted) return;
      this._replacementInProgress.delete(requestKey);
      await this._submitReplacement(
        logicalId, role, sourceEntity, candidateEntity, null,
        preview?.missing_capability_ids || [], {}
      );
    } catch (err) {
      this._showReplacementError(err);
      await this._load(true);
    } finally {
      this._replacementInProgress.delete(requestKey);
    }
  }

  async _finishReplacement(missingAction) {
    const dlg = this._dlg;
    if (!dlg || dlg.kind !== "replacement-missing" || dlg.busy) return;
    dlg.busy = true;
    this._renderDialog();
    try {
      const unresolved = (dlg.capabilities || []).filter((item) => item.candidates?.length && !dlg.candidateEntities[item.logical_id]);
      if (unresolved.length) throw new Error("parent_capability_candidate_not_valid");
      await this._submitReplacement(
        dlg.logicalId, dlg.role, dlg.sourceEntity, dlg.candidateEntity, missingAction, dlg.missingIds,
        dlg.candidateEntities || {}
      );
    } catch (err) {
      dlg.busy = false;
      this._renderDialog();
      this._showReplacementError(err);
      await this._load(true);
    }
  }

  async _submitReplacement(logicalId, role, sourceEntity, candidateEntity, missingAction, missingCapabilityIds = null, candidateEntities = null) {
    const requestKey = JSON.stringify([logicalId, role, sourceEntity, candidateEntity]);
    this._replacementInProgress ||= new Set();
    if (this._replacementInProgress.has(requestKey)) {
      this._showToast(this.t("busy"));
      return;
    }
    this._replacementInProgress.add(requestKey);
    try {
      const payload = {
        type: "smart_device_manager/replacement_apply",
        logical_id: logicalId,
        source_role: role,
        source_entity: sourceEntity,
        candidate_entity: candidateEntity,
      };
      if (missingAction) payload.missing_action = missingAction;
      if (missingCapabilityIds !== null) payload.missing_capability_ids = missingCapabilityIds;
      if (candidateEntities && Object.keys(candidateEntities).length) payload.candidate_entities = candidateEntities;
      const result = await this._hass.callWS(payload);
      this._dlg = null;
      this._renderDialog();
      const count = result?.updated_capabilities?.length || 1;
      const preserved = result?.missing_capabilities?.length || 0;
      this._showToast(preserved
        ? `${count} functies gekoppeld; ${preserved} functies ${missingAction === "keep" ? "bewaard voor later herstel" : "verwijderd"}.`
        : count > 1 ? `${count} functies samen gekoppeld.` : "De vervangende bron is gekoppeld.");
      await this._refreshSoon(true);
    } finally {
      this._replacementInProgress.delete(requestKey);
    }
  }

  _showReplacementError(err) {
    const reason = String(err?.message || err?.data?.message || err || "");
    const diagnostics = [
      ["parent_replacement_device_identity_unknown", "err_replacement_device_identity"],
      ["parent_replacement_mixes_button_capability", "err_replacement_mixes_button"],
      ["parent_capability_source_device_mismatch", "err_replacement_source_mismatch"],
      ["parent_capability_replacement_not_available", "err_replacement_unavailable"],
      ["parent_capability_replacement_ambiguous", "err_replacement_ambiguous"],
      ["parent_capability_replacement_ambiguous_or_missing", "err_replacement_ambiguous"],
      ["selected_candidate_not_valid_for_parent", "err_replacement_candidate_invalid"],
      ["parent_capability_candidate_not_valid", "err_replacement_candidate_invalid"],
      ["parent_replacement_mapping_unknown_capability", "err_replacement_candidate_invalid"],
      ["parent_capabilities_share_replacement_entity", "err_replacement_shared_entity"],
      ["parent_replacement_delete_unsafe", "err_replacement_delete_unsafe"],
      ["parent_replacement_signature_unavailable", "err_replacement_signature"],
      ["missing_capabilities_changed", "err_missing_capabilities_changed"],
      ["missing_capabilities_require_choice", "err_missing_capabilities_choice"],
      ["parent_replacement_update_failed", "err_replacement_update_failed"],
      ["parent_replacement_rollback_failed", "err_replacement_rollback_failed"],
      ["replacement_rollback_order_conflict", "err_replacement_rollback_order"],
      ["replacement_rollback_conflict", "err_replacement_rollback_conflict"],
      ["replacement_rollback_source_unavailable", "err_replacement_rollback_unavailable"],
      ["replacement_history_not_found", "err_replacement_history_not_found"],
      ["replacement_rollback_unsupported", "err_replacement_rollback_unsupported"],
    ];
    const key = diagnostics.find(([code]) => reason.includes(code))?.[1];
    this._showToast(this.t(key || "err_replacement_generic"));
  }

  // ---------------------------------------------------------------- weergave: logische apparaten
  _usageBlock(device) {
    const mig = this._migration().perDevice.find((p) => p.dev.id === device.id);
    const total = mig.source + mig.sdm;
    const pct = total ? Math.round((mig.sdm / total) * 100) : 0;
    const key = `use:${device.id}`;
    const open = this._expanded.has(key);
    let list = "";
    if (open) {
      const blocks = [];
      const make = (title, usage) => this._usageLists(usage).map(([g, items]) =>
        `<div class="grp">${title} · ${this.t(g)}</div><ul>${items.map((i) =>
          `<li><span>${esc(i.name)} ${this._chips(i)}</span>${i.edit ? `<button class="btn link" data-action="nav" data-value="${esc(i.edit)}">${this.t("edit")}</button>` : ""}</li>`).join("")}</ul>`).join("");
      device.sources.filter((s) => !s.ignored).forEach((s) => blocks.push(make(`${this.t(s.role)}`, this._srcUsage(s))));
      blocks.push(make("SDM", this._devUsage(device)));
      list = blocks.join("") || `<div class="muted small" style="margin-top:8px">${this.t("not_used")}</div>`;
    }
    return `<div class="use">
      <div class="sec">${this.t("used_in")}</div>
      ${total ? `<div class="bar"><i style="width:${pct}%"></i></div>
        <div class="muted small" style="margin-top:6px">${mig.source} ${this.t("via_source")} · ${mig.sdm} ${this.t("via_sdm")}</div>`
        : `<div class="muted small">${this.t("not_used")}</div>`}
      ${open ? list : ""}
      <button class="btn link" data-action="toggle" data-value="${esc(key)}">${open ? this.t("hide_usage") : this.t("show_usage")}</button></div>`;
  }

  _sourceRows(device) {
    const key = `sources:${device.id}`;
    const open = this._expanded?.has(key) === true;
    const active = this._activeSource(device);
    const summaries = device.sources.map((s) => {
      let stateText;
      let cls;
      if (s.suspended) {
        stateText = this.t("standby");
        cls = "warn";
      } else if (s.kind === "zigbee") {
        if (!this._data.zigbee.mqtt_available) {
          stateText = this.t("mqtt_missing");
          cls = "err";
        } else if (this._data.zigbee.bridge_state === "offline" || s.state === "offline") {
          stateText = this.t("offline");
          cls = "err";
        } else if (s.exists === false) {
          stateText = this.t("missing");
          cls = "err";
        } else if (s.exists === null || s.exists === undefined) {
          stateText = this.t("unknown");
          cls = "neutral";
        } else {
          stateText = this.t("online");
          cls = "ok";
        }
      } else {
        const up = this._isUp(s.id);
        const isActive = active && active.id === s.id;
        stateText = !up ? this.t("missing") : isActive ? this.t("active") : this.t("online");
        cls = !up ? "err" : isActive ? "ok" : "neutral";
      }
      const ignored = s.ignored ? `<span class="chip warn">${this.t("zigbee_ignored")}</span>` : "";
      const visibilitySummary = s.kind === "entity" && s.entity_hidden
        ? `<span class="chip neutral">${this.t(s.hidden_by_sdm ? "source_hidden" : "source_hidden_external")}</span>`
        : s.can_toggle_visibility ? `<span class="chip neutral">${this.t("source_visible")}</span>` : "";
      return `<span class="source-summary-item"><span class="source-summary-name" title="${esc(s.name || s.id)}">${esc(s.name || s.id)}</span><span class="chip ${cls}">${esc(stateText)}</span>${ignored}${visibilitySummary}</span>`;
    }).join("");
    const ignoreActions = device.sources.filter((s) => s.device_id).map((s) =>
      `<button class="btn link source-ignore-action" data-action="device-ignore" data-device-id="${esc(s.device_id)}" data-name="${esc(s.name || s.id || "")}" data-ignored="${s.ignored ? "false" : "true"}">${this.t(s.ignored ? "zigbee_restore" : "zigbee_ignore")}</button>`
    ).join("");
    return `<div class="source-panel">
      <button class="source-toggle" type="button" data-action="toggle-sources" data-value="${esc(device.id)}" aria-expanded="${open}">
        <span class="source-toggle-label">${this.t("sources")} · ${device.sources.length}</span>
        <span class="source-summary">${summaries}</span>
        ${this.icon(open ? "mdi:chevron-up" : "mdi:chevron-down", 18)}
      </button>
      ${ignoreActions ? `<div class="source-actions">${ignoreActions}</div>` : ""}
      ${open ? `<div class="source-details">${this._sourceDetailRows(device)}</div>` : ""}
    </div>`;
  }

  _sourceDetailRows(device) {
    const active = this._activeSource(device);
    return device.sources.map((s) => {
      let stateText;
      let cls;
      if (s.kind === "zigbee") {
        if (!this._data.zigbee.mqtt_available) {
          stateText = this.t("mqtt_missing");
          cls = "err";
        } else if (this._data.zigbee.bridge_state === "offline") {
          stateText = this.t("offline");
          cls = "err";
        } else if (s.exists === null || s.exists === undefined) {
          stateText = this.t("unknown");
          cls = "neutral";
        } else if (!s.exists) {
          stateText = this.t("missing");
          cls = "err";
        } else if (s.state === "offline") {
          stateText = this.t("offline");
          cls = "err";
        } else {
          stateText = this.t("online");
          cls = "ok";
        }
        const ignored = s.ignored ? `<span class="chip warn">${this.t("zigbee_ignored")}</span>` : "";
        const ignore = s.device_id ? `<button class="btn link" data-action="device-ignore" data-device-id="${esc(s.device_id)}" data-name="${esc(s.name)}" data-ignored="${s.ignored ? "false" : "true"}">${this.t(s.ignored ? "zigbee_restore" : "zigbee_ignore")}</button>` : "";
        return `<div class="src"><span class="role">${this.t(s.role)}</span><span class="id">${esc(s.name)}</span>
          <span class="chip ${cls}">${stateText}</span>${ignored}${ignore}</div>`;
      }
      if (s.suspended) {
        return `<div class="src"><span class="role">${this.t(s.role)}</span>
          <span class="id">${esc(s.id)}</span>
          <span class="chip warn">Bewaard · wacht op geschikte vervanger</span></div>`;
      }
      const up = this._isUp(s.id);
      const isActive = active && active.id === s.id;
      stateText = this._state(s.id) ? this._format(s.id) : this.t("missing");
      cls = !up ? "err" : isActive ? "ok" : "neutral";
      const ignored = s.ignored ? `<span class="chip warn">${this.t("zigbee_ignored")}</span>` : "";
      const ignore = s.device_id ? `<button class="btn link" data-action="device-ignore" data-device-id="${esc(s.device_id)}" data-name="${esc(s.name)}" data-ignored="${s.ignored ? "false" : "true"}">${this.t(s.ignored ? "zigbee_restore" : "zigbee_ignore")}</button>` : "";
      const visibility = s.entity_hidden && !s.can_toggle_visibility
        ? `<span class="chip neutral">${this.t("source_hidden_external")}</span>` : "";
      const visibilityControl = s.kind === "entity" && s.can_toggle_visibility
        ? `<span class="source-visibility-control"><span class="muted small">${this.t(s.hidden_by_sdm ? "source_hidden" : "source_hide")}</span><button type="button" class="source-visibility-switch" role="switch" aria-checked="${s.hidden_by_sdm ? "true" : "false"}" aria-label="${this.t(s.hidden_by_sdm ? "source_show" : "source_hide")}" data-action="source-visibility" data-logical="${esc(device.id)}" data-entity="${esc(s.id)}" data-hidden="${s.hidden_by_sdm ? "false" : "true"}"></button></span>`
        : "";
      return `<div class="src"><span class="role">${this.t(s.role)}</span>
        <span class="id" data-action="more-info" data-value="${esc(s.id)}">${esc(s.id)}</span>
        <span class="chip ${cls}">${isActive ? this.t("active") + " · " : ""}${esc(stateText)}</span>${ignored}${ignore}${visibility}${visibilityControl}</div>`;
    }).join("");
  }

  _capabilityLabel(value) {
    const labels = (I18N[this._lang] || I18N.en).capability_labels || {};
    return labels[value] || value;
  }

  _capabilityReconciliationBlock(device) {
    const change = device.capability_reconciliation;
    if (!change) return "";
    const statusNote = change.status === "temporarily_unavailable"
      ? `<p class="muted small">${this.t("capability_waiting")}</p>`
      : change.status === "source_missing"
        ? `<p class="muted small">${this.t("capability_missing")}</p>`
        : change.status === "incomplete"
          ? `<p class="muted small">${this.t("capability_incomplete")}</p>`
          : "";
    if (!change.pending) return statusNote;
    const chips = (items) => (items || []).map((item) =>
      `<span class="chip neutral">${esc(this._capabilityLabel(item))}</span>`).join(" ") || "–";
    const suggestions = (change.suggested_entities || []).map((item) =>
      `<div class="src capability-source"><span class="id">${esc(item.name || item.entity_id)}</span><span class="muted small">${esc(item.entity_id)}</span><button class="btn link" data-action="capability-add" data-source-entity="${esc(item.entity_id)}" data-source-name="${esc(item.name || item.entity_id)}" data-source-domain="${esc(item.domain)}">${this.t("capability_add_entity")}</button></div>`
    ).join("");
    return `<div class="card" style="margin:10px 0;padding:12px;border:1px solid var(--divider-color)">
      <div class="sec">${this.t("capability_title")}</div>
      <div class="capability-row"><span class="muted small">${this.t("capability_added")}:</span><div class="capability-values">${chips(change.added_capabilities)}</div></div>
      <div class="capability-row" style="margin-top:5px"><span class="muted small">${this.t("capability_removed")}:</span><div class="capability-values">${chips(change.removed_capabilities)}</div></div>
      ${suggestions ? `<div class="sec" style="margin-top:8px">${this.t("capability_suggested")}</div>${suggestions}` : ""}
      ${statusNote}
      <p class="muted small">${this.t("capability_preserve")}</p>
      <button class="btn small" data-action="capability-ack" data-value="${esc(device.id)}" data-review-token="${esc(change.review_token || "")}" ${statusNote ? "disabled" : ""}>${this.t("capability_ack")}</button>
    </div>`;
  }

  _deviceCard(device, options = {}) {
    const status = this._deviceStatus(device);
    const icon = TYPE_ICONS[device.type] || "mdi:devices";
    const value = device.entity_id ? this._format(device.entity_id) : this.t("missing");
    const types = device.platform === "event" && device.event_types.length
      ? `<div><div class="sec">${this.t("actions")}</div><div class="chips">${device.event_types.map((t) => `<span class="chip neutral">${esc(t)}</span>`).join("")}</div></div>`
      : "";
    const recovery = (this._data.migration_recovery || [])
      .filter((item) => item.logical_device_id === device.id && this._canRetryRollback(item))
      .sort((a, b) => Date.parse(b.created_at || "") - Date.parse(a.created_at || ""))[0];
    let migrationAction = "";
    if (recovery && !options.hideMigration) {
      const rollbackBusy = recovery.rollback_in_progress === true
        || this._rollbackInProgress?.has(recovery.id) === true;
      const retryingPartial = recovery.status === "rolled_back"
        && !this._isTerminalRollback(recovery);
      const label = this.t(rollbackBusy
        ? "mig_rollback_running"
        : (recovery.status === "rollback_pending" || retryingPartial)
          ? "mig_rollback_retry" : "mig_rollback");
      migrationAction = recovery.rollback_blocked_by_later
        ? `<button class="btn small danger" disabled title="${esc(this.t("mig_rollback_order"))}">${this.icon("mdi:backup-restore", 16)} ${label}</button><span class="muted small">${this.t("mig_rollback_order")}</span>`
        : rollbackBusy
          ? `<button class="btn small danger" disabled>${this.icon("mdi:backup-restore", 16)} ${label}</button>`
          : `<button class="btn small danger" data-action="yaml-migration-rollback" data-value="${esc(recovery.id)}">${this.icon("mdi:backup-restore", 16)} ${label}</button>`;
    } else if (!options.hideMigration && device.entity_id && device.sources.some((source) => source.kind === "entity" && !source.ignored)) {
      migrationAction = `<button class="btn small" data-action="migration-source" data-value="${esc(device.id)}">${this.icon("mdi:auto-fix", 16)} ${this.t("mig_source")}</button>`;
    }
    const parentId = device.parent_id || device.id;
    const hasDeviceMigrationSource = device.sources.some((source) =>
      !source.ignored && (
        source.kind === "entity" ||
        (device.type === "button" && source.kind === "zigbee")
      )
    );
    const deviceMigrationAction = options.showDeviceMigration && !recovery
      && device.entity_id
      && hasDeviceMigrationSource
      ? `<button class="btn small" data-action="migration-device" data-value="${esc(device.id)}" data-name="${esc(device.parent_name || device.name)}">${this.icon("mdi:auto-fix", 16)} ${this.t("mig_device")}</button>`
      : "";
    const wholeActions = options.hideWholeActions ? "" : `
      <button class="btn small" data-action="whole-replacement-start" data-value="${esc(parentId)}">${this.icon("mdi:swap-horizontal", 16)} ${this.t("whole_replace")}</button>
      <button class="btn small danger-text" data-action="logical-delete-start" data-value="${esc(parentId)}">${this.icon("mdi:delete-outline", 16)} ${this.t("whole_delete")}</button>`;
    return `<div class="card dev" style="--c: var(--sdm-${status.cls === "info" ? "accent" : status.cls})">
      <div class="head"><div class="bubble">${this.icon(icon, 24)}</div>
        <div style="flex:1;min-width:0"><div class="name">${esc(device.name)} ${device.partial_migration ? '<span class="chip warn">${this.t("mig_partial_badge")}</span>' : ""}</div>
          <div class="eid" data-action="more-info" data-value="${esc(device.entity_id || "")}">${esc(device.entity_id || "–")}</div></div>
        <span class="chip ${status.cls}">${status.text}</span>
        ${options.hideVisibilityControl ? "" : this._sourceVisibilityControl(
          (this._data.logical_devices || []).filter((item) => (item.parent_id || item.id) === parentId),
          parentId
        )}</div>
      ${device.platform === "event" ? "" : `<div class="now"><span class="val state" data-state="${esc(device.entity_id ? (this._state(device.entity_id) || {}).state : "")}">${esc(value)}</span>
        <span class="chip neutral">${esc(this.typeLabel(device.type))}</span></div>`}
      ${device.platform === "event" ? `<div class="now"><span class="chip neutral">${esc(this.typeLabel(device.type))}</span></div>` : ""}
      ${types}
      ${this._sourceRows(device)}
      ${this._capabilityReconciliationBlock(device)}
      ${this._usageBlock(device)}
      <div class="foot">
        <button class="btn small" data-action="more-info" data-value="${esc(device.entity_id || "")}">${this.icon("mdi:open-in-new", 16)} ${this.t("open_entity")}</button>
        ${migrationAction}
        ${deviceMigrationAction}
        <button class="btn small" data-action="edit" data-value="${esc(device.id)}">${this.icon("mdi:swap-horizontal", 16)} ${this.t("edit_source")}</button>
        ${wholeActions}
      </div></div>`;
  }

  _viewLogical() {
    const d = this._data;
    if (!d.logical_devices.length) {
      return `<div class="card empty">${this.icon("mdi:swap-horizontal-circle-outline", 48)}<p>${this.t("no_logical")}</p>
        <button class="btn primary" data-action="add">${this.icon("mdi:plus", 18)} ${this.t("add")}</button></div>`;
    }
    const filter = this._filter.logical;
    const search = this._search.logical.trim().toLowerCase();
    const kinds = [...new Set(d.logical_devices.map((x) => x.type))];
    const shown = d.logical_devices.filter((x) =>
      (filter === "all" || x.type === filter) &&
      (!search || `${x.parent_name || ""} ${x.name} ${x.entity_id} ${x.sources.map((s) => s.id).join(" ")}`.toLowerCase().includes(search)));
    const parentGroups = new Map();
    shown.forEach((device) => {
      const parentId = device.parent_id || device.id;
      if (!parentGroups.has(parentId)) parentGroups.set(parentId, []);
      parentGroups.get(parentId).push(device);
    });
    const groupedCards = [...parentGroups.entries()].map(([parentId, children]) => {
      if (children.length === 1) return this._deviceCard(children[0], { showDeviceMigration: true });
      const parentName = children[0].parent_name || children[0].name;
      const expandedKey = `functions:${parentId}`;
      const expanded = this._expanded?.has(expandedKey) === true;
      const groupRecovery = (this._data.migration_recovery || [])
        .filter((item) => item.logical_device_id === parentId && this._canRetryRollback(item))
        .sort((a, b) => Date.parse(b.created_at || "") - Date.parse(a.created_at || ""))[0];
      let deviceMigrationAction = "";
      if (groupRecovery) {
        const rollbackBusy = groupRecovery.rollback_in_progress === true
          || this._rollbackInProgress?.has(groupRecovery.id) === true;
        const label = this.t(rollbackBusy
          ? "mig_rollback_running"
          : groupRecovery.status === "rollback_pending" ? "mig_rollback_retry" : "mig_rollback");
        deviceMigrationAction = groupRecovery.rollback_blocked_by_later
          ? `<button class="btn small danger" disabled title="${esc(this.t("mig_rollback_order"))}">${this.icon("mdi:backup-restore", 16)} ${label}</button><span class="muted small">${this.t("mig_rollback_order")}</span>`
          : rollbackBusy
            ? `<button class="btn small danger" disabled>${this.icon("mdi:backup-restore", 16)} ${label}</button>`
            : `<button class="btn small danger" data-action="yaml-migration-rollback" data-value="${esc(groupRecovery.id)}">${this.icon("mdi:backup-restore", 16)} ${label}</button>`;
      } else if (children.some((child) => child.entity_id
        && child.sources.some((source) => !source.ignored && (
          source.kind === "entity" ||
          (child.type === "button" && source.kind === "zigbee")
        )))) {
        deviceMigrationAction = `<button class="btn small" data-action="migration-device" data-value="${esc(children[0].id)}" data-name="${esc(parentName)}">${this.icon("mdi:auto-fix", 16)} ${this.t("mig_device")}</button>`;
      }
      const summaries = children.map((child) =>
        `<span class="function-summary-item"><span class="function-summary-name" title="${esc(child.name)}">${esc(child.name)}</span><span class="muted">${esc(this.typeLabel(child.type))}</span></span>`
      ).join("");
      const allParentChildren = d.logical_devices.filter((item) =>
        (item.parent_id || item.id) === parentId
      );
      return `<div class="card logical-parent-group">
        <div class="head"><div class="bubble">${this.icon("mdi:devices", 22)}</div>
          <div style="flex:1;min-width:0"><div class="name">${esc(parentName)}</div>
          <div class="muted small">${children.length} functies binnen één logisch SDM-apparaat</div></div>
          <span class="chip neutral">${children.length} functies</span>
          ${this._sourceVisibilityControl(allParentChildren, parentId)}</div>
        <button class="source-toggle function-toggle" type="button" data-action="toggle" data-value="${esc(expandedKey)}" aria-expanded="${expanded}">
          <span class="source-toggle-label">Functies</span>
          <span class="function-summary">${summaries}</span>
          ${this.icon(expanded ? "mdi:chevron-up" : "mdi:chevron-down", 18)}
        </button>
        ${expanded ? `<div class="function-details"><div class="grid devices">${children.map((child) => this._deviceCard(child, { hideMigration: Boolean(groupRecovery), hideWholeActions: true, hideVisibilityControl: true })).join("")}</div></div>` : ""}
        <div class="foot">${deviceMigrationAction}
          <button class="btn small" data-action="whole-replacement-start" data-value="${esc(parentId)}">${this.icon("mdi:swap-horizontal", 16)} ${this.t("whole_replace")}</button>
          <button class="btn small danger-text" data-action="logical-delete-start" data-value="${esc(parentId)}">${this.icon("mdi:delete-outline", 16)} ${this.t("whole_delete")}</button>
        </div>
      </div>`;
    }).join("");
    return `${this._replacementBlock()}<div class="toolbar">
        <input class="search" data-scope="logical" type="search" placeholder="${this.t("search")}" value="${esc(this._search.logical)}">
        <div class="chips">
          <button class="chip neutral ${filter === "all" ? "on" : ""}" data-action="filter" data-scope="logical" data-value="all">${this.t("all")}</button>
          ${kinds.map((k) => `<button class="chip neutral ${filter === k ? "on" : ""}" data-action="filter" data-scope="logical" data-value="${k}">${esc(this.typeLabel(k))}</button>`).join("")}
        </div></div>
      ${shown.length ? `<div class="grid devices">${groupedCards}</div>` : `<div class="card empty">${this.t("no_results")}</div>`}`;
  }

  // ---------------------------------------------------------------- weergave: Zigbee
  _viewZigbee() {
    const d = this._data;
    const z = d.zigbee;
    const filter = this._filter.zigbee;
    const search = this._search.zigbee.trim().toLowerCase();
    const kinds = Object.entries(z.per_kind || {});
    const rows = d.zigbee_devices.filter((x) =>
      (filter === "all" || x.kind === filter) &&
      (!search || `${x.name} ${x.vendor || ""} ${x.model || ""} ${x.capabilities.join(" ")}`.toLowerCase().includes(search)));
    const hasAvailability = d.zigbee_devices.some((x) => x.availability);
    const power = (p) => !p ? "–" : /batter/i.test(p) ? this.t("power_battery") : /mains/i.test(p) ? this.t("power_mains") : esc(p);
    const status = (x) => {
      if (!x.supported) return `<span class="chip warn">${this.t("unsupported")}</span>`;
      if (!x.availability) return `<span class="muted small">–</span>`;
      return `<span class="chip ${x.availability === "online" ? "ok" : "err"}">${this.t(x.availability === "online" ? "online" : "offline")}</span>`;
    };
    return `${!z.inventory_received ? `<p class="muted small">${this.t("zigbee_inventory_waiting")}</p>` : ""}<div class="toolbar">
        <input class="search" data-scope="zigbee" type="search" placeholder="${this.t("search")}" value="${esc(this._search.zigbee)}">
        <div class="chips">
          <button class="chip neutral ${filter === "all" ? "on" : ""}" data-action="filter" data-scope="zigbee" data-value="all">${this.t("all")} · ${d.zigbee_devices.length}</button>
          ${kinds.map(([k, n]) => `<button class="chip neutral ${filter === k ? "on" : ""}" data-action="filter" data-scope="zigbee" data-value="${esc(k)}">${esc(this.kindLabel(k))} · ${n}</button>`).join("")}
        </div></div>
      ${!hasAvailability && d.zigbee_devices.length ? `<p class="muted small" style="margin:-4px 0 14px">${this.t("zigbee_offline_hint")}</p>` : ""}
      <div class="card tablewrap">${rows.length ? `<table><thead><tr>
        <th>${this.t("zigbee_name")}</th><th>${this.t("zigbee_model")}</th><th>${this.t("zigbee_kind")}</th>
        <th>${this.t("zigbee_caps")}</th><th>${this.t("zigbee_power")}</th><th>${this.t("zigbee_status")}</th><th>${this.t("zigbee_linked")}</th><th>${this.t("zigbee_migration")}</th></tr></thead><tbody>
        ${rows.map((x) => `<tr>
          <td class="name-cell">${esc(x.name)}</td>
          <td>${esc([x.vendor, x.model].filter(Boolean).join(" · ") || "–")}</td>
          <td><span class="chip neutral">${this.icon(KIND_ICONS[x.kind] || "mdi:devices", 14)} ${esc(this.kindLabel(x.kind))}</span></td>
          <td><div class="chips">${x.capabilities.map((c) => `<span class="chip neutral">${esc(c)}</span>`).join("") || "–"}</div></td>
          <td>${power(x.power_source)}</td><td>${status(x)}</td>
          <td>${x.logical.length ? x.logical.map((n) => `<span class="chip ok">${esc(n)}</span>`).join(" ") : "–"}</td>
          <td>${x.device_id ? (x.ignored ? `<span class="chip warn">${this.t("zigbee_ignored")}</span><button class="btn small" data-action="device-ignore" data-device-id="${esc(x.device_id)}" data-name="${esc(x.name)}" data-ignored="false">${this.t("zigbee_restore")}</button>` : `<button class="btn small" data-action="device-ignore" data-device-id="${esc(x.device_id)}" data-name="${esc(x.name)}" data-ignored="true">${this.t("zigbee_ignore")}</button>`) : "–"}</td></tr>`).join("")}
        </tbody></table>` : `<div class="empty">${this.t("no_results")}</div>`}</div>`;
  }

  // ---------------------------------------------------------------- YAML-migratievoorstel (alleen preview)
  _yamlMigrationBlock() {
    const plan = this._data && this._data.yaml_migration_plan;
    if (!plan) return "";
    const nl = this._lang === "nl";
    const title = nl ? "Automatisch YAML-migratievoorstel" : "Automatic YAML migration preview";
    const description = nl
      ? "Controleer het voorstel. Bij uitvoering maakt SDM eerst back-ups van alle betrokken bestanden."
: "Review the proposal. When applied, SDM first backs up every affected file."
    const yamlBlocked = Math.max(
      0, Number(plan.blocked || 0) - Number(plan.dashboard_blocked || 0)
    );
    const yamlReasonCounts = (plan.items || []).reduce((counts, item) => {
      if (item.status === "blocked") {
        const reason = item.reason || "unknown";
        counts[reason] = (counts[reason] || 0) + 1;
      }
      return counts;
    }, {});
    const reasonSummary = Object.entries(yamlReasonCounts)
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .map(([reason, count]) => `${reason}: ${count}`)
      .join(" · ");
    const status = plan.status === "ready_for_review"
      ? (nl ? "Klaar voor controle" : "Ready for review")
      : plan.status === "nothing_to_migrate"
        ? (nl ? "Geen migratie nodig" : "Nothing to migrate")
        : (nl ? "Handmatige controle vereist" : "Manual review required");
    const statusClass = plan.status === "ready_for_review" ? "ok" :
      plan.status === "nothing_to_migrate" ? "neutral" : "warn";
    const rows = (plan.items || []).slice(0, 30).map((item) => {
      const target = item.replacement || (nl ? "Geblokkeerd: " : "Blocked: ") + (item.reason || "unknown");
      return `<div class="todo"><div style="min-width:0;flex:1">
        <div class="name-cell">${esc(item.path)}:${esc(item.line)} · ${esc(item.field)}</div>
        <div class="muted small"><code>${esc(item.entity_id)}</code> → <code>${esc(target)}</code></div>
      </div><span class="chip ${item.status === "ready" ? "ok" : "warn"}">${item.status === "ready" ? (nl ? "Voorstel" : "Proposed") : (nl ? "Geblokkeerd" : "Blocked")}</span></div>`;
    }).join("");
    const warnings = [];
    if (plan.unresolved_dynamic_references) warnings.push(
      nl ? `${plan.unresolved_dynamic_references} dynamische verwijzing(en) vragen controle` : `${plan.unresolved_dynamic_references} dynamic reference(s) need review`
    );
    if (plan.unresolved_template_fields) warnings.push(
      nl ? `${plan.unresolved_template_fields} YAML-sjabloonveld(en) niet inhoudelijk gecontroleerd` : `${plan.unresolved_template_fields} YAML template field(s) not inspected`
    );
    if (plan.scan_errors) warnings.push(
      nl ? `${plan.scan_errors} scanfout(en)` : `${plan.scan_errors} scan error(s)`
    );
    if (plan.dashboard_dynamic_blocked) warnings.push(this.t("mig_device_dashboard_blocked", { n: plan.dashboard_dynamic_blocked }));
    else if (plan.dashboard_scan_status !== "complete") warnings.push(this.t("mig_device_dashboard_blocked", { n: plan.dashboard_blocked || 1 }));
    else if (plan.dashboard_blocked) warnings.push(this.t("mig_bulk_dashboard"));
    if (!plan.scan_complete) warnings.push(
      nl ? "De YAML-scan is onvolledig" : "The YAML scan is incomplete"
    );
    const summary = nl
      ? `${plan.ready} YAML-voorstel(len) · ${yamlBlocked} YAML geblokkeerd · ${plan.dashboard_blocked || 0} dashboardverwijzing(en) · ${plan.skipped_ignored} genegeerd overgeslagen`
      : `${plan.ready} YAML proposal(s) · ${yamlBlocked} YAML blocked · ${plan.dashboard_blocked || 0} dashboard reference(s) · ${plan.skipped_ignored} ignored skipped`;
    return `<div class="card"><h2>${title}</h2>
      <p class="muted small">${description}</p>
      <div class="chips"><span class="chip ${statusClass}">${status}</span><span class="chip neutral">${esc(summary)}</span></div>
      ${warnings.length ? `<p class="muted small">${esc(warnings.join(" · "))}</p>` : ""}
      ${reasonSummary ? `<p class="muted small">${nl ? "Redenen voor geblokkeerde YAML-items: " : "Blocked YAML item reasons: "}${esc(reasonSummary)}</p>` : ""}
      ${rows || `<p class="muted small">${nl ? "Geen statische YAML-verwijzingen gevonden die aan een SDM-bron gekoppeld zijn." : "No static YAML references matched an SDM source."}</p>`}
      ${(plan.items || []).length > 30 ? `<p class="muted small">${nl ? "Eerste 30 voorstellen getoond." : "Showing the first 30 proposals."}</p>` : ""}
      <p class="muted small">${nl ? "Uitgevoerde wijzigingen: 0" : "Changes applied: 0"}</p>
    </div>`;
  }

  _legacyDeviceReferences(logicalId) {
    const references = this._data?.configuration_discovery?.yaml_entity_references?.device_references;
    if (!Array.isArray(references)) return [];    const selected = (this._data.logical_devices || []).find((item) => item.id === logicalId);
    const parentId = selected?.parent_id || logicalId;
    const capabilityIds = new Set((this._data.logical_devices || [])
      .filter((item) => (item.parent_id || item.id) === parentId)
      .map((item) => item.id));
    return references.filter((reference) =>
      Array.isArray(reference.sdm_matches)
      && reference.sdm_matches.some((match) => capabilityIds.has(match.logical_device_id))
    );
  }

  async _setManualReferenceIgnored(referenceId, kind, logicalId, ignored, physicalDeviceId = null) {
    if (!referenceId || !["legacy_device", "unlinked_zigbee_entity"].includes(kind)) return;
    try {
      await this._hass.callWS({
        type: "smart_device_manager/manual_reference_ignore",
        reference_id: referenceId, kind, logical_id: logicalId || undefined, ignored,
      });
      await this._load(true);
      if (kind === "legacy_device" && physicalDeviceId) {
        const source = (this._data.logical_devices || []).flatMap((device) => device.sources || [])
          .find((item) => item.device_id === physicalDeviceId);
        await this._openPhysicalDeviceMigration(physicalDeviceId, source?.device_name || physicalDeviceId);
      } else if (kind === "legacy_device" && logicalId) {
        await this._openDeviceMigration(logicalId);
      }
      this._showToast(ignored ? this.t("manual_reference_ignored") : this.t("manual_reference_restore"));
    } catch (err) {
      this._showToast("De keuze kon niet worden opgeslagen. Vernieuw het overzicht en probeer opnieuw.");
      await this._load(true);
    }
  }
  async _openDeviceMigration(logicalId, capabilityOnly = false, displayName = null, partialMigration = false) {
    const device = (this._data.logical_devices || []).find((item) => item.id === logicalId);
    if (!device) return;
    const dlg = {
      kind: "migration", logicalId, capabilityOnly, partialMigration,
      name: displayName || device.name, loading: true, busy: false,
    };
    this._dlg = dlg;
    this._renderDialog();
    try {
      const plan = await this._hass.callWS({
        type: "smart_device_manager/yaml_migration_preview_device",
        logical_id: logicalId,
        ...(capabilityOnly ? { capability_only: true } : {}),
        ...(partialMigration ? { partial_migration: true } : {}),
      });
      if (this._dlg !== dlg) return;
      dlg.plan = plan;
      dlg.loading = false;
      this._renderDialog();
    } catch (err) {
      if (this._dlg !== dlg) return;
      dlg.loading = false;
      dlg.error = this.t("mig_device_failed");
      this._renderDialog();
    }
  }

  async _openPhysicalDeviceMigration(physicalDeviceId, name) {
    if (!physicalDeviceId) return;
    const dlg = {
      kind: "migration",
      physicalDeviceId,
      name: name || physicalDeviceId,
      loading: true,
      busy: false,
    };
    this._dlg = dlg;
    this._renderDialog();
    try {
      const plan = await this._hass.callWS({
        type: "smart_device_manager/yaml_migration_preview_device",
        physical_device_id: physicalDeviceId,
      });
      if (this._dlg !== dlg) return;
      dlg.plan = plan;
      dlg.loading = false;
      this._renderDialog();
    } catch (err) {
      if (this._dlg !== dlg) return;
      dlg.loading = false;
      dlg.error = this.t("mig_device_failed");
      this._renderDialog();
    }
  }

  async _createPartialMigrationDevice() {
    const dlg = this._dlg;
    if (!dlg || dlg.kind !== "migration" || !dlg.capabilityOnly || dlg.partialMigration || dlg.busy) return;
    dlg.busy = true;
    this._renderDialog();
    try {
      const result = await this._hass.callWS({
        type: "smart_device_manager/yaml_migration_create_partial_device",
        logical_id: dlg.logicalId,
      });
      if (result?.success !== true || !result.capability_logical_id) {
        throw new Error("partial_migration_child_create_failed");
      }
      this._dlg = null;
      this._renderDialog();
      this._showToast(this.t("mig_partial_created"));
      let child = null;
      for (let attempt = 0; attempt < 6; attempt += 1) {
        await new Promise((resolve) => setTimeout(resolve, 500));
        await this._load(true, true);
        child = (this._data.logical_devices || []).find(
          (item) => item.id === result.capability_logical_id
        );
        if (child?.entity_id) break;
      }
      if (!child?.entity_id) {
        this._showToast("Het nieuwe logische apparaat is aangemaakt, maar nog niet beschikbaar. Vernieuw het SDM-overzicht en probeer de bronmigratie opnieuw.");
        return;
      }
      await this._openDeviceMigration(result.capability_logical_id, true, child.name, true);
    } catch (err) {
      if (this._dlg === dlg) {
        dlg.busy = false;
        dlg.error = this.t("mig_device_failed");
        this._renderDialog();
      } else {
        this._showToast("Het afzonderlijke logische apparaat kon niet worden aangemaakt. Vernieuw het overzicht en probeer opnieuw.");
      }
    }
  }
  async _applyDeviceMigration() {
    const dlg = this._dlg;
    if (!dlg || dlg.kind !== "migration" || dlg.busy || !dlg.plan) return;
    const plan = dlg.plan;
    const pendingLegacyReferences = (Array.isArray(plan.legacy_device_references)
      ? plan.legacy_device_references : []).filter((reference) => !reference.ignored).length;
    // Older aggregate plans do not expose per-reference YAML inventory.
    // Older aggregate plans do not expose per-reference inventory. Every
    // safe reference is included automatically; there is no migration selection.
    const hasYamlInventory = Array.isArray(plan.items);
    const selectedYamlCount = hasYamlInventory
      ? plan.items.filter((item) => item.status === "ready").length
      : Math.max(0, Number(plan.ready || 0) - Number(plan.dashboard_ready || 0) - Number(plan.group_ready || 0));
    const selectedDashboardCount = Number(plan.dashboard_ready || 0);
    const selectedGroupCount = Number(plan.group_reference_ready ?? plan.group_ready ?? 0);
    const selectedReadyCount = selectedYamlCount + selectedGroupCount + selectedDashboardCount;
    const hasPreexistingSdmDeviceReferences =
      Array.isArray(plan.preexisting_sdm_device_references) &&
      plan.preexisting_sdm_device_references.length > 0;
    const preexistingSdmReferenceCount =
      Number(plan.preexisting_sdm_reference_count || 0) +
      Number(plan.dashboard_preexisting_sdm_reference_count || 0);
    const noOpMigration = !dlg.partialMigration &&
      plan.status === "nothing_to_migrate" &&
      selectedReadyCount === 0 && plan.total === 0;
    const preexistingOnlyMigration = !dlg.partialMigration &&
      plan.status === "nothing_to_migrate" &&
      selectedReadyCount === 0 && plan.total === 0 &&
      (preexistingSdmReferenceCount > 0 || hasPreexistingSdmDeviceReferences);
    if (
      (dlg.partialMigration
        ? plan.status !== "ready_for_review"
          || plan.partial_migration !== true
          || !selectedReadyCount
          || pendingLegacyReferences > 0
          || Number(plan.legacy_device_references_pending || 0) > 0
          || (plan.invalid_skip_dynamic_reference_ids || []).length > 0
        : (plan.status !== "ready_for_review" && !noOpMigration && !preexistingOnlyMigration)
          || plan.blocked > 0
          || Number(plan.legacy_device_references_pending || 0) > 0
          || pendingLegacyReferences > 0
          || plan.scan_complete !== true
          || plan.group_scan_complete !== true
          || plan.dashboard_scan_status !== "complete"
          || Number(plan.dashboard_blocked || 0) > 0
          || plan.scan_errors > 0
          || Number(plan.unresolved_dynamic_references || 0) > 0
          || (plan.dynamic_references || []).length > 0
          || (plan.invalid_skip_dynamic_reference_ids || []).length > 0
          || (!selectedReadyCount && plan.total !== 0))
    ) return;
    if (!window.confirm(this.t(noOpMigration
      ? "mig_device_noop_confirm"
      : dlg.partialMigration
        ? "mig_partial_confirm"
        : dlg.capabilityOnly ? "mig_source_confirm" : "mig_device_confirm"))) return;
    dlg.busy = true;
    this._renderDialog();
    const migrationStartedAt = Date.now();
    const recoveryLogicalId = plan.logical_device_id || dlg.logicalId || null;
    try {
      const result = await this._hass.callWS({
        type: "smart_device_manager/yaml_migration_apply_device",
        ...(dlg.physicalDeviceId
          ? { physical_device_id: dlg.physicalDeviceId }
          : { logical_id: dlg.logicalId }),
        ...(dlg.capabilityOnly ? { capability_only: true } : {}),
        ...(dlg.partialMigration ? { partial_migration: true } : {}),
      });
      if (result?.success !== true || result.status !== "verified") {
        throw new Error("migration_transaction_not_verified");
      }
      if (this._dlg === dlg) {
        this._dlg = null;
        this._renderDialog();
        this._showToast(this.t(result.no_op ? "mig_device_noop_success" : "mig_device_success"));
      }
      // A device migration changes the static YAML/dashboard/group inventory.
      // Force a fresh discovery even if the active tab changed while the dialog
      // was open; a lightweight overview can otherwise leave stale migration rows.
      await this._load(true, true);
    } catch (err) {
      if (this._dlg !== dlg) return;
      // Release the modal immediately. The discovery refresh can take much
      // longer than the transaction response; keeping the busy dialog open
      // would hide the recovery action that explains what happened.
      this._dlg = null;
      this._renderDialog();
      this._showToast(this.t("mig_device_failed"));
      // Recovery status is cheap and durable; refresh it before the expensive
      // discovery inventory so a pending rollback remains visible promptly.
      const recoveryResult = await this._refreshRecoveryHistory();
      const recovery = Array.isArray(recoveryResult) ? recoveryResult : [];
      const rollbackableStatuses = new Set(["backed_up", "applying", "verified", "rollback_pending", "failed"]);
      const matchingTransaction = recovery.find((item) => {
        if (!rollbackableStatuses.has(item.status)) return false;
        if (recoveryLogicalId && item.logical_device_id !== recoveryLogicalId) return false;
        const createdAt = Date.parse(item.created_at || "");
        return Number.isFinite(createdAt) && createdAt >= migrationStartedAt - 5000;
      });
      this._migrationRecoveryNotice = {
        transactionId: matchingTransaction?.id || null,
        logicalDeviceId: recoveryLogicalId,
      };
      this._tab = "recovery";
      this._saveTab();
      this._renderAll();
      await this._load(true, true);
    }
  }

  _resolveRollbackChoice(keep) {
    if (!this._rollbackChoiceResolver) return;
    const resolve = this._rollbackChoiceResolver;
    this._rollbackChoiceResolver = null;
    this._dlg = null;
    this._renderDialog();
    resolve(keep);
  }

  _askRollbackMode() {
    this._dlg = { kind: "rollback-mode-choice" };
    this._renderDialog();
    return new Promise((resolve) => {
      this._rollbackChoiceResolver = resolve;
    });
  }

  _askRollbackChoice() {
    this._dlg = { kind: "rollback-choice" };
    this._renderDialog();
    return new Promise((resolve) => {
      this._rollbackChoiceResolver = resolve;
    });
  }

  _askRecoveryArtifactsChoice() {
    this._dlg = { kind: "rollback-artifacts-choice" };
    this._renderDialog();
    return new Promise((resolve) => {
      this._rollbackChoiceResolver = resolve;
    });
  }

  _askPreexistingRollbackChoice(count) {
    this._dlg = { kind: "rollback-preexisting-choice", count };
    this._renderDialog();
    return new Promise((resolve) => {
      this._rollbackChoiceResolver = resolve;
    });
  }

  _askMissingRollbackComponentsChoice(items) {
    this._dlg = {
      kind: "rollback-missing-components-choice",
      items: Array.isArray(items) ? items : [],
    };
    this._renderDialog();
    return new Promise((resolve) => {
      this._rollbackChoiceResolver = resolve;
    });
  }

  _isFullyVerifiedRollback(verification) {
    if (!verification || verification.success !== true) return false;
    if (Array.isArray(verification.failed_files) && verification.failed_files.length) return false;
    for (const key of [
      "file_results", "component_results", "group_results",
      "dashboard_runtime_results", "automation_runtime_results",
    ]) {
      if (Array.isArray(verification[key]) && verification[key].some((item) =>
        ["failed", "partial", "pending", "not_run"].includes(item?.status)
      )) return false;
    }
    // Older builds could leave the progress-only partial marker set after
    // every component had reached a durable terminal outcome. Reconcile only
    // when the complete component journal is present and explicitly complete.
    if (verification.partial === true) {
      if (!Array.isArray(verification.component_results)
        || !verification.component_results.length
        || verification.component_results.some((item) =>
          !item || !["restored", "skipped", "unchanged"].includes(item.status)
        )) return false;
    }
    return true;
  }

  _isTerminalRollback(transaction) {
    // The backend owns terminal-state classification. Keep the local fallback
    // only for older overview payloads that predate rollback_terminal.
    if (typeof transaction?.rollback_terminal === "boolean") {
      return transaction.rollback_terminal;
    }
    return transaction?.status === "rolled_back"
      && (transaction.recovery_artifacts_deleted === true
        || this._isFullyVerifiedRollback(transaction.rollback_verification));
  }

  _canRetryRollback(transaction) {
    if (!transaction || transaction.recovery_artifacts_deleted === true) return false;
    // An explicit zero means cleanup already removed the backups. Older
    // payloads may omit backup_count; let the backend validate those manifests.
    if (Number.isInteger(transaction.backup_count) && transaction.backup_count <= 0) return false;
    if (["backed_up", "applying", "verified", "rollback_pending", "failed"].includes(transaction.status)) return true;
    return transaction.status === "rolled_back" && !this._isTerminalRollback(transaction);
  }

  _needsRecoveryAction(transaction) {
    if (!transaction || transaction.rollback_in_progress === true) return false;
    // A successful migration remains rollback-capable, but that is an option,
    // not work the user must perform. Only an incomplete rollback that can be
    // retried contributes to the "Action needed" counter.
    if (transaction.status === "rollback_pending") {
      return this._canRetryRollback(transaction);
    }
    return transaction.status === "rolled_back"
      && !this._isTerminalRollback(transaction)
      && this._canRetryRollback(transaction);
  }

  async _rollbackYamlMigration(transactionId, { preserveArtifacts = false } = {}) {
    if (!transactionId) return false;
    if (this._data && !this._apiContractCompatible()) {
      this._showToast(this.t("api_contract_mismatch"));
      return false;
    }
    this._rollbackInProgress ||= new Set();
    if (this._rollbackInProgress.has(transactionId)) {
      this._showToast(this.t("busy"));
      return;
    }

    // Lock synchronously, before any await, so rapid duplicate clicks cannot
    // both pass the guard while the recovery history is being refreshed.
    this._rollbackInProgress.add(transactionId);
    this._renderAll();
    try {
      // The overview may be stale after a migration from another tab or device.
      // Refresh the lightweight recovery list before presenting a rollback action.
      const recovery = await this._refreshRecoveryHistory();
      if (this._logbookError) {
        this._showToast(this.t("mig_rollback_unknown"));
        return;
      }
      const transaction = recovery.find((item) => item.id === transactionId);
      if (transaction?.rollback_blocked_by_later) {
        this._showToast(this.t("mig_rollback_order"));
        return;
      }
      if (!transaction) {
        this._showToast(this.t("mig_rollback_failed"));
        return;
      }
      const recordedRollbackMode = transaction.rollback_verification?.mode;
      let rollbackMode;
      if (preserveArtifacts || recordedRollbackMode === "full") {
        rollbackMode = "full";
      } else if (recordedRollbackMode === "keep_current_source") {
        rollbackMode = "keep-current-source";
      } else {
        // Offer the two-mode choice only when the live physical source differs
        // from the original source recorded by this migration transaction.
        const sourceStatus = await this._hass.callWS({
          type: "smart_device_manager/yaml_migration_rollback_source_status",
          transaction_id: transactionId,
        });
        if (sourceStatus?.success !== true) {
          throw new Error("rollback_source_status_not_verified");
        }
        rollbackMode = sourceStatus.source_change_status === "unchanged"
          ? "full"
          : await this._askRollbackMode();
      }
      if (rollbackMode === null) return false;
      const keepCurrentSource = rollbackMode === "keep-current-source";
      let skipMissingGroups = false;
      const missingComponentsPreview = await this._hass.callWS({
        type: "smart_device_manager/yaml_migration_rollback_missing_components_preview",
        transaction_id: transactionId,
      });
      if (missingComponentsPreview?.success !== true) {
        throw new Error("rollback_missing_components_preview_not_verified");
      }
      const missingComponents = Array.isArray(missingComponentsPreview.missing_components)
        ? missingComponentsPreview.missing_components : [];
      if (missingComponents.length) {
        skipMissingGroups = await this._askMissingRollbackComponentsChoice(missingComponents);
        if (skipMissingGroups === null) return false;
      }
      const files = (transaction.scope || []).map((path) => `• ${path}`);
      const mappings = (transaction.mappings || []).map(
        (item) => `• ${item.sdm_entity_id} → ${item.original_entity_id}`
      );
      const keepAdded = await this._askRollbackChoice();
      if (keepAdded === null) return false;
      const revertAdded = !keepAdded;
      const recordedPreexistingChoice = transaction.metadata?.restore_preexisting_sdm_references;
      let preexistingCount = Number(
        transaction.metadata?.preexisting_sdm_reference_count || 0
      );
      let restorePreexisting = typeof recordedPreexistingChoice === "boolean"
        ? recordedPreexistingChoice
        : false;
      if (preexistingCount > 0) {
        // The migration-time count is only historical. Recheck the live YAML
        // before asking whether surviving pre-existing references should be
        // restored; deleted automations must not trigger an irrelevant choice.
        const preexistingPreview = await this._hass.callWS({
          type: "smart_device_manager/yaml_migration_rollback_preview",
          transaction_id: transactionId,
        });
        if (preexistingPreview?.success !== true) {
          throw new Error("rollback_preexisting_preview_not_verified");
        }
        preexistingCount = Number(preexistingPreview.preexisting_reference_count || 0);
        if (preexistingCount > 0 && typeof recordedPreexistingChoice !== "boolean") {
          restorePreexisting = await this._askPreexistingRollbackChoice(preexistingCount);
          if (restorePreexisting === null) return false;
        }
      }
      let currentSourcePreview = null;
      if (keepCurrentSource) {
        currentSourcePreview = await this._hass.callWS({
          type: "smart_device_manager/yaml_migration_rollback_current_source_preview",
          transaction_id: transactionId,
          restore_preexisting_sdm_references: restorePreexisting,
        });
        if (currentSourcePreview?.success !== true) {
          throw new Error("rollback_current_source_preview_not_verified");
        }
      }
      const recordedKeepRecoveryFiles = transaction.metadata?.keep_recovery_files;
      const keepRecoveryFiles = preserveArtifacts || skipMissingGroups
        ? true
        : typeof recordedKeepRecoveryFiles === "boolean"
          ? recordedKeepRecoveryFiles
          : await this._askRecoveryArtifactsChoice();
      if (keepRecoveryFiles === null) return false;
      const preview = [
        this.t("mig_rollback_preview_title"),
        "",
        this.t("mig_rollback_preview_files"),
        ...(files.length ? files : ["• —"]),
        "",
        this.t("mig_rollback_preview_mappings"),
        ...(mappings.length ? mappings : [this.t("mig_rollback_preview_empty")]),
        "",
        ...(keepCurrentSource ? [
          this.t("mig_rollback_current_preview"),
          this.t("mig_rollback_current_compatible").replace(
            "{n}", String(currentSourcePreview.compatible_count || 0)
          ),
          this.t("mig_rollback_current_manual").replace(
            "{n}", String(currentSourcePreview.manual_review_count || 0)
          ),
          ...(!keepAdded ? [this.t("mig_rollback_current_added_refs_note")] : []),
          ...(currentSourcePreview.manual_review_items || []).map((item) => {
            const missing = Array.isArray(item.missing_capabilities)
              ? item.missing_capabilities.join(", ")
              : "";
            const reason = missing
              ? `${item.reason || "unknown"} · ${this._lang === "nl" ? "ontbrekende functies" : "missing capabilities"}: ${missing}`
              : String(item.reason || "unknown");
            return this.t("mig_rollback_current_manual_item").replace(
              "{path}", String(item.path || "—")
            ).replace("{field}", String(item.field || "—")).replace(
              "{reason}", reason
            );
          }),
          "",
        ] : []),
        this.t("mig_rollback_preview_sensitive"),
        "",
        keepRecoveryFiles
          ? (skipMissingGroups
            ? (this._lang === "nl"
              ? "Herstelbestanden blijven bewaard omdat onderdelen worden overgeslagen."
              : "Recovery files will be retained because components are being skipped.")
            : (this._lang === "nl" ? "Keuze: herstelbestanden 7 dagen bewaren." : "Choice: keep recovery files for 7 days."))
          : (this._lang === "nl" ? "Keuze: herstelbestanden verwijderen na volledig geslaagde rollback." : "Choice: delete recovery files after a fully successful rollback."),
        "",
        revertAdded ? this.t("mig_rollback_choice_revert") : this.t("mig_rollback_choice_keep"),
        "",
        ...(preexistingCount > 0 ? [
          restorePreexisting
            ? this.t("mig_rollback_preexisting_restore").replace("{n}", String(preexistingCount))
            : this.t("mig_rollback_preexisting_keep"),
          "",
        ] : []),
        this.t("mig_rollback_confirm"),
      ].join("\n");
      if (!window.confirm(preview)) return false;

      const result = await this._hass.callWS({
        type: "smart_device_manager/yaml_migration_rollback",
        transaction_id: transactionId,
        revert_added_sdm_references: revertAdded,
        restore_preexisting_sdm_references: restorePreexisting,
        keep_recovery_files: keepRecoveryFiles,
        keep_current_source: keepCurrentSource,
        skip_missing_groups: skipMissingGroups,
      });
      if (
        result?.success !== true
        || result.status !== "rolled_back"
        || !this._isFullyVerifiedRollback(result.rollback_verification)
      ) {
        throw new Error("rollback_not_verified");
      }
      await this._refreshRecoveryHistory();
      // Rollback changes the same discovery inventory as migration. Refresh it
      // explicitly so restored group members disappear from the migrated list.
      await this._load(true, true);
      this._showToast(this.t("mig_rollback_success"));
      return true;
    } catch (err) {
      // The overview inventory can take minutes. Recovery state is available
      // through the lightweight logbook endpoint and must be checked there.
      const recoveryResult = await this._refreshRecoveryHistory();
      const recovery = Array.isArray(recoveryResult) ? recoveryResult : [];
      const latest = recovery.find((item) => item.id === transactionId);
      if (latest) {
        // A failed/partial rollback has actionable per-file and per-reference
        // diagnostics in the recovery center. Preserve the actual WebSocket
        // error too: some safety checks fail before file-level results exist.
        this._migrationRecoveryNotice = {
          transactionId,
          kind: "rollback",
          detail: String(err?.message || err?.code || "onbekende fout").slice(0, 240),
        };
        this._tab = "recovery";
        this._saveTab();
        this._renderAll();
      }
      if (latest?.rollback_in_progress === true) {
        this._showToast(this.t("mig_rollback_waiting"));
        void this._watchRollbackCompletion(transactionId);
      } else if (this._isTerminalRollback(latest)) {
        // The backend may have completed and persisted the rollback even when
        // the WebSocket confirmation was lost. The durable, complete result is authoritative.
        await this._load(true, true);
        this._showToast(this.t("mig_rollback_success"));
      } else if (latest?.status === "rolled_back" || latest?.status === "rollback_pending") {
        this._showToast(this.t(latest.rollback_verification?.partial === true
          ? "mig_rollback_partial" : "mig_rollback_pending_info"));
      } else if (latest?.status === "rollback_pending") {
        this._showToast(this.t(latest.rollback_verification?.partial === true
          ? "mig_rollback_partial" : "mig_rollback_pending_info"));
      } else {
        this._showToast(this.t("mig_rollback_unknown"));
      }
      return this._isTerminalRollback(latest);
    } finally {
      this._rollbackInProgress.delete(transactionId);
      this._renderAll();
    }
  }

  async _deleteRecoveryTransaction(transactionId) {
    if (!transactionId) return;
    const recovery = await this._refreshRecoveryHistory();
    if (this._logbookError) {
      this._showToast(this.t("mig_rollback_unknown"));
      return;
    }
    const transaction = recovery.find((item) => item.id === transactionId);
    if (!transaction) {
      this._showToast(this.t("mig_rollback_failed"));
      return;
    }
    if (["preparing", "applying"].includes(transaction.status) || transaction.rollback_in_progress === true) {
      this._showToast(this._lang === "nl"
        ? "Deze migratie of herstelactie is nog bezig en kan niet worden verwijderd."
        : "This migration or recovery action is still running and cannot be deleted.");
      return;
    }
    const name = transaction.logical_device_name || (this._lang === "nl" ? "deze migratie" : "this migration");
    const confirmed = window.confirm(this._lang === "nl"
      ? `Herstelgeschiedenis verwijderen voor ${name}?

De herstelregistratie, alle bijbehorende back-ups en logboekregels worden definitief verwijderd. YAML, dashboards, automatiseringen en apparaten worden niet gewijzigd. Je kunt deze migratie daarna niet meer terugdraaien. Deze actie kan niet ongedaan worden gemaakt.`
      : `Delete recovery history for ${name}?

The recovery record, all associated backups and logbook entries will be permanently deleted. YAML, dashboards, automations and devices will not be changed. This migration can no longer be rolled back. This cannot be undone.`);
    if (!confirmed) return;

    try {
      const result = await this._hass.callWS({
        type: "smart_device_manager/recovery_delete",
        transaction_id: transactionId,
        confirm: true,
      });
      if (result?.success !== true) throw new Error("recovery_delete_not_verified");
    } catch (err) {
      const reason = String(err?.message || err?.code || "onbekende fout").slice(0, 180);
      this._showToast(this._lang === "nl"
        ? `Herstelgeschiedenis niet verwijderd: ${reason}`
        : `Recovery history was not deleted: ${reason}`);
      await this._refreshRecoveryHistory();
      return;
    }

    // De backend heeft de verwijdering bevestigd. Een mislukte refresh mag
    // dit niet ten onrechte presenteren alsof de registratie behouden bleef.
    await this._refreshRecoveryHistory();
    if (this._logbookError) {
      this._showToast(this._lang === "nl"
        ? "Herstelgeschiedenis is verwijderd, maar het overzicht kon niet worden vernieuwd. Herlaad het paneel."
        : "Recovery history was deleted, but the overview could not be refreshed. Reload the panel.");
      return;
    }
    this._showToast(this._lang === "nl"
      ? "Herstelgeschiedenis en bijbehorende back-ups verwijderd."
      : "Recovery history and associated backups deleted.");
  }

  async _watchRollbackCompletion(transactionId) {
    this._rollbackWatchers ||= new Set();
    if (this._rollbackWatchers.has(transactionId)) return;
    this._rollbackWatchers.add(transactionId);
    try {
      // Recovery can legitimately take longer than five minutes. Keep polling
      // the lightweight durable-status endpoint while this panel remains mounted.
      // Leaving the panel stops this watcher; the transaction itself continues
      // safely in the backend and can be checked again when the panel is reopened.
      while (this.isConnected !== false && this._rollbackWatchers.has(transactionId)) {
        await new Promise((resolve) => setTimeout(resolve, 3000));
        if (this.isConnected === false) return;
        const recovery = await this._refreshRecoveryHistory();
        const latest = recovery.find((item) => item.id === transactionId);
        if (!latest || latest.rollback_in_progress === true) continue;
        if (["backed_up", "applying", "verified"].includes(latest.status)) continue;
        if (this._isTerminalRollback(latest)) {
          await this._load(true, true);
          this._showToast(this.t("mig_rollback_success"));
        } else if (latest.status === "rolled_back" || latest.status === "rollback_pending") {
          this._showToast(this.t(latest.rollback_verification?.partial === true
          ? "mig_rollback_partial" : "mig_rollback_pending_info"));
        } else if (latest.status === "failed") {
          this._showToast(this.t("mig_rollback_failed"));
        } else {
          this._showToast(this.t("mig_rollback_unknown"));
        }
        return;
      }
    } finally {
      this._rollbackWatchers.delete(transactionId);
    }
  }

  _migrationRecoveryBlock() {
    const transactions = this._data.migration_recovery || [];
    const nl = this._lang === "nl";
    const visibleTransactions = transactions.slice(0, this._recoveryHistoryLimit || 100);
    const rowFor = (item) => {
      const rollbackBusy = item.rollback_in_progress === true
        || this._rollbackInProgress?.has(item.id) === true;
      const status = this.t(rollbackBusy ? "mig_status_rollback_running" : `mig_status_${item.status}`);
      const canRollback = this._canRetryRollback(item);
      const retryingPartial = item.status === "rolled_back"
        && !this._isTerminalRollback(item);
      const action = rollbackBusy
        ? this.t("mig_rollback_running")
        : (item.status === "rollback_pending" || retryingPartial)
          ? this.t("mig_rollback_retry")
          : this.t("mig_rollback");
      const scope = (item.scope || []).map((path) =>
        String(path).startsWith("@sdm-logical-device:")
          ? (nl ? "SDM-apparaatidentiteit (geen configuratiebestand)" : "SDM device identity (no configuration file)")
          : esc(path)
      ).join(", ");
      const date = item.created_at ? new Date(item.created_at).toLocaleString() : "";
      const rollbackVerification = item.rollback_verification || {};
      const rollbackFileResults = Array.isArray(rollbackVerification.file_results)
        ? rollbackVerification.file_results : [];
      const rollbackFailedFiles = Array.isArray(rollbackVerification.failed_files)
        ? rollbackVerification.failed_files : [];
      const rollbackComponents = Array.isArray(rollbackVerification.component_results)
        ? rollbackVerification.component_results : [];
      const rollbackComponentLabels = {
        file: nl ? "Configuratiebestand" : "Configuration file",
        group: nl ? "UI-groep" : "UI group",
        dashboard_runtime: nl ? "Dashboard in Home Assistant" : "Dashboard runtime",
        logical_device_snapshot: nl ? "SDM-apparaatidentiteit" : "SDM device identity",
        automation_runtime: nl ? "Automatiseringen herladen" : "Automation reload",
      };
      const rollbackComponentStatusLabels = {
        restored: nl ? "Hersteld en gecontroleerd" : "Restored and verified",
        unchanged: nl ? "Geen configuratiewijzigingen te herstellen" : "No configuration changes to restore",
        failed: nl ? "Mislukt — actie vereist" : "Failed — action required",
        skipped: nl ? "Bewust overgeslagen" : "Intentionally skipped",
        not_run: nl ? "Nog niet uitgevoerd" : "Not run yet",
      };
      const rollbackComponentReasonLabels = {
        group_runtime_restore_unavailable: nl
          ? "De UI-groep is niet beschikbaar. Andere onderdelen kunnen wel hersteld worden."
          : "The UI group is unavailable. Other components can still be restored.",
        group_changed_during_rollback: nl
          ? "De UI-groep veranderde tijdens het herstel. SDM heeft de wijziging beschermd en de poging gestopt."
          : "The UI group changed during rollback. SDM protected the edit and stopped the attempt.",
        group_rollback_conflict_changed: nl
          ? "De huidige groepsinstellingen wijken af van de migratie. Controleer de groep vóór een nieuwe poging."
          : "The current group options differ from the migration. Review the group before retrying.",
        group_options_snapshot_invalid: nl
          ? "De opgeslagen groepsback-up is ongeldig. Deze groep kan niet automatisch worden hersteld."
          : "The saved group backup is invalid. This group cannot be restored automatically.",
        group_backup_invalid: nl
          ? "De groepsback-up kan niet veilig worden gelezen."
          : "The group backup cannot be read safely.",
        dashboard_storage_file_missing_manual_backup_required: nl
          ? "Het dashboardopslagbestand ontbreekt. SDM zet dit niet terug; herstel het indien nodig vanuit een Home Assistant-back-up."
          : "The dashboard storage file is missing. SDM will not recreate it; restore it from a Home Assistant backup if needed.",
        dashboard_runtime_restore_unavailable: nl
          ? "Het dashboard is niet actief of niet beschikbaar in Home Assistant."
          : "The dashboard is not active or available in Home Assistant.",
        dashboard_runtime_identity_changed: nl
          ? "Het dashboardbestand hoort niet meer bij het actieve dashboard."
          : "The dashboard file no longer belongs to the active dashboard.",
        dashboard_storage_runtime_restore_failed: nl
          ? "Het bestand is hersteld, maar de actieve dashboardweergave kon niet worden bijgewerkt."
          : "The file was restored, but the active dashboard view could not be refreshed.",
        dashboard_runtime_restore_failed: nl
          ? "Het dashboardbestand is hersteld, maar de runtime-synchronisatie mislukte."
          : "The dashboard file was restored, but runtime synchronization failed.",
        rollback_partial_restore: nl
          ? "Niet alle onderdelen zijn hersteld. Los de vermelde fout op en probeer opnieuw."
          : "Not all components were restored. Resolve the listed issue and retry.",
        rollback_components_pending: nl
          ? "Automatiseringen worden pas herladen zodra alle andere herstelonderdelen klaar zijn."
          : "Automations will reload only after all other rollback components are complete.",
        automation_runtime_reload_failed: nl
          ? "De configuratie is hersteld, maar Home Assistant kon de automatiseringen niet herladen."
          : "The configuration was restored, but Home Assistant could not reload automations.",
      };
      const rollbackComponentDetails = rollbackComponents
        .filter((component) => component.component !== "file" || component.status === "not_run")
        .map((component) => {
          const label = rollbackComponentLabels[component.component] || component.component || "–";
          const status = rollbackComponentStatusLabels[component.status] || component.status || "–";
          const reason = component.reason
            ? (rollbackComponentReasonLabels[component.reason] || component.reason)
            : "";
          return `<div class="muted small" style="margin-top:8px">
            <b>${esc(label)} · ${esc(status)}</b>: <code>${esc(component.path || "–")}</code>
            ${reason ? `<div>${esc(reason)}</div>` : ""}
          </div>`;
        }).join("");
      const rollbackFileStatusLabels = {
        restored: nl ? "Bestand hersteld" : "File restored",
        already_restored: nl ? "Bestand was al hersteld" : "File already restored",
        already_original: nl ? "Bestand was al origineel" : "File already original",
        partial: nl ? "Gedeeltelijk hersteld" : "Partially restored",
        failed: nl ? "Bestand niet hersteld" : "File not restored",
      };
      const rollbackFileReasonLabels = {
        rollback_automation_reference_scope_unavailable: nl
          ? "SDM kon de automatisatie niet veilig aan dit apparaat koppelen. Het bestand is ongewijzigd gelaten."
          : "SDM could not safely identify this device's automation reference. The file was left unchanged.",
      };
      const referenceStatusLabels = {
        restored: nl ? "Verwijzing hersteld" : "Reference restored",
        already_restored: nl ? "Verwijzing was al hersteld" : "Reference already restored",
        preserved: nl ? "Bestaande SDM-verwijzing behouden" : "Pre-existing SDM reference preserved",
        skipped_deleted: nl ? "Automatisatie verwijderd — overgeslagen" : "Automation deleted — skipped",
        skipped_removed: nl ? "Verwijzing verwijderd — overgeslagen" : "Reference removed — skipped",
        failed: nl ? "Verwijzing niet hersteld" : "Reference not restored",
        skipped: nl ? "Overgeslagen — handmatige aanpassing vereist" : "Skipped — manual action required",
      };
      const referenceReasonLabels = {
        rollback_reference_automation_deleted: nl
          ? "De volledige automatisatie is na de migratie verwijderd. SDM maakt ze niet opnieuw aan."
          : "The automation was deleted after migration. SDM will not recreate it.",
        rollback_reference_removed_after_migration: nl
          ? "Deze verwijzing is na de migratie verwijderd. SDM laat ze verwijderd."
          : "This reference was removed after migration. SDM leaves it removed.",
        rollback_reference_conflict_changed: nl
          ? "De verwijzing is intussen gewijzigd. SDM overschrijft die wijziging niet."
          : "The reference has since changed. SDM will not overwrite that change.",
        rollback_reference_automation_id_ambiguous: nl
          ? "De automatisatie-ID is niet uniek. SDM heeft niets gewijzigd."
          : "The automation ID is not unique. SDM made no change.",
        rollback_reference_automation_identity_missing: nl
          ? "Deze automatisatie heeft geen stabiel ID. SDM kan de verwijzing na wijzigingen niet veilig lokaliseren."
          : "This automation has no stable ID. SDM cannot safely locate the reference after edits.",
        rollback_reference_root_structure_changed: nl
          ? "De structuur van het YAML-bestand is gewijzigd. SDM heeft niets aangepast."
          : "The YAML file structure changed. SDM made no changes.",
        rollback_source_missing_capabilities: nl
          ? "De huidige fysieke bron ondersteunt niet alle functies van de oorspronkelijke bron."
          : "The current physical source does not support all capabilities of the original source.",
        rollback_current_source_unavailable: nl
          ? "De huidige fysieke bron is niet beschikbaar of de inventaris is onvolledig."
          : "The current physical source is unavailable or its inventory is incomplete.",
        rollback_source_domain_incompatible: nl
          ? "Het domein van de huidige bron is niet compatibel."
          : "The current source domain is incompatible.",
        rollback_source_device_class_incompatible: nl
          ? "De apparaatklasse van de huidige bron wijkt af."
          : "The current source device class differs.",
        rollback_source_unit_incompatible: nl
          ? "De meeteenheid van de huidige bron wijkt af."
          : "The current source unit differs.",
        rollback_original_source_signature_incomplete: nl
          ? "De oorspronkelijke bron heeft geen volledige opgeslagen capability-signatuur."
          : "The original source has no complete stored capability signature.",
        rollback_source_entity_signature_missing: nl
          ? "De capability-signatuur van een bronentiteit ontbreekt."
          : "A source entity capability signature is missing.",
        rollback_action_capability_unknown: nl
          ? "De actie of service kon niet veilig worden herkend. Controleer deze verwijzing handmatig."
          : "The action or service could not be identified safely. Review this reference manually.",
        rollback_current_source_target_unavailable: nl
          ? "SDM kon geen uniek fysiek hersteldoel bepalen."
          : "SDM could not resolve a unique physical restore target.",
        rollback_source_inventory_incomplete: nl
          ? "De volledige apparaat-inventaris ontbreekt; een device_id-verwijzing kan daarom niet veilig worden hersteld."
          : "The complete device inventory is missing, so a device_id reference cannot be restored safely.",
        rollback_source_entity_unavailable: nl
          ? "De geselecteerde fysieke bron is uitgeschakeld of niet beschikbaar."
          : "The selected physical source is disabled or unavailable.",
      };
      const representedFailurePaths = new Set(rollbackFileResults.map((file) => file.path));
      const unrepresentedFailures = rollbackFailedFiles.filter((failure) => !representedFailurePaths.has(failure.path));
      const rollbackFailureDetails = unrepresentedFailures.map((failure) => `<div class="muted small" style="margin-top:8px"><b>${nl ? "Bestand niet hersteld" : "File not restored"}</b>: <code>${esc(failure.path || "–")}</code> · ${esc(failure.reason || "–")}${failure.details ? `<details><summary>${nl ? "Foutdetails" : "Failure details"}</summary><pre>${esc(JSON.stringify(failure.details, null, 2))}</pre></details>` : ""}</div>`).join("");
      const rollbackFileDetails = rollbackFileResults.map((file) => {
        const references = Array.isArray(file.reference_results) ? file.reference_results : [];
        const referenceRows = references.map((reference) => {
          const reason = referenceReasonLabels[reference.reason] || reference.reason || "";
          const technical = reference.reason
            ? `<details class="muted small"><summary>${nl ? "Technische details" : "Technical details"}</summary><code>${esc(reference.reason)}</code></details>`
            : "";
          const missingCapabilities = Array.isArray(reference.missing_capabilities)
            ? reference.missing_capabilities.filter((value) => typeof value === "string")
            : [];
          const compatibilityDetail = missingCapabilities.length
            ? `<div>${nl ? "Ontbrekende functies" : "Missing capabilities"}: <code>${missingCapabilities.map(esc).join(", ")}</code></div>`
            : (reference.original_value !== undefined || reference.current_value !== undefined)
              ? `<div>${nl ? "Oorspronkelijk" : "Original"}: <code>${esc(reference.original_value ?? "—")}</code> → ${nl ? "huidig" : "current"}: <code>${esc(reference.current_value ?? "—")}</code></div>`
              : "";
          const additionalCount = Number.isInteger(reference.additional_count)
            ? `<div>${nl ? "Extra verwijzingen" : "Additional references"}: ${reference.additional_count}</div>`
            : "";
          return `<div class="muted small" style="margin:6px 0 6px 12px">
            <div><b>${esc(referenceStatusLabels[reference.status] || reference.status || "–")}</b>
              ${reference.automation_name ? ` · ${esc(reference.automation_name)}` : ""}
              ${reference.automation_id ? ` · ${nl ? "Automatisatie-ID" : "Automation ID"}: <code>${esc(reference.automation_id)}</code>` : ""}
              ${reference.preexisting ? ` · ${nl ? "Bestaande SDM-verwijzing" : "Pre-existing SDM reference"}` : ""}</div>
            <div><code>${esc(reference.target_entity_id || "–")}</code> → <code>${esc(reference.restore_entity_id || reference.current_source_entity_id || reference.entity_id || "–")}</code>
              ${reference.field ? ` · ${esc(reference.field)}` : ""}</div>
            ${reason ? `<div>${esc(reason)}</div>` : ""}
            ${compatibilityDetail}
            ${additionalCount}
            ${reference.edit_url ? `<button class="btn link" data-action="nav" data-value="${esc(reference.edit_url)}">${nl ? "Open automatisatie in Home Assistant" : "Open automation in Home Assistant"}</button>` : ""}
            ${technical}
          </div>`;
        }).join("");
        return `<div class="muted small" style="margin-top:8px">
          <b>${esc(rollbackFileStatusLabels[file.status] || file.status || "–")}</b>:
          <code>${esc(file.path || "–")}</code>${file.reason ? ` · ${esc(rollbackFileReasonLabels[file.reason] || file.reason)}` : ""}
          ${referenceRows}
          ${file.details ? `<details class="muted small"><summary>${nl ? "Details gedeeltelijk herstel" : "Partial restore details"}</summary><pre>${esc(JSON.stringify(file.details, null, 2))}</pre></details>` : ""}
        </div>`;
      }).join("");
      const errorCode = typeof item.error === "string"
        ? item.error
        : (typeof item.error?.reason === "string" ? item.error.reason : "");
      const errorReasonLabels = {
        rollback_conflict_file_changed: nl
          ? "Het bestand is intussen gewijzigd. SDM heeft die wijziging beschermd en dit onderdeel niet overschreven."
          : "The file has changed since migration. SDM protected that edit and did not overwrite this component.",
        rollback_order_conflict: nl
          ? "Een nieuwere migratie gebruikt hetzelfde bestand. Draai die eerst terug."
          : "A newer migration uses the same file. Roll it back first.",
        backup_integrity_check_failed: nl
          ? "De back-upcontrole is mislukt. SDM gebruikt deze back-up niet."
          : "Backup integrity verification failed. SDM will not use this backup.",
        backup_payload_invalid: nl
          ? "De opgeslagen back-upgegevens zijn ongeldig. Dit onderdeel kan niet veilig worden hersteld."
          : "The saved backup data is invalid. This component cannot be restored safely.",
        transaction_manifest_invalid: nl
          ? "De herstelregistratie is ongeldig. SDM heeft geen onveilige herstelactie uitgevoerd."
          : "The recovery manifest is invalid. SDM did not perform an unsafe restore.",
        rollback_partial_source_missing: nl
          ? "Het afzonderlijke SDM-bronapparaat bestaat niet meer. Dit herstel kan niet doorgaan."
          : "The separate SDM source device no longer exists. This rollback cannot continue.",
        rollback_partial_source_entity_missing: nl
          ? "De oorspronkelijke fysieke entiteit bestaat niet meer. SDM kan deze bron niet herstellen."
          : "The original physical entity no longer exists. SDM cannot restore this source.",
        rollback_preexisting_choice_locked: nl
          ? "De eerdere keuze voor bestaande SDM-verwijzingen ligt al vast. Gebruik dezelfde keuze bij opnieuw proberen."
          : "The earlier choice for pre-existing SDM references is locked. Use the same choice when retrying.",
      };
      const errorMessage = errorCode === "interrupted_before_apply"
        ? this.t("mig_error_interrupted_before_apply")
        : errorCode === "rollback_partial_restore"
          ? this.t("mig_rollback_partial")
          : errorReasonLabels[errorCode] || errorCode;
      const highlighted = this._migrationRecoveryNotice?.transactionId === item.id;
      return `<div class="todo" ${highlighted ? 'style="outline:2px solid var(--sdm-err);outline-offset:2px"' : ""}>
        <div style="min-width:0;flex:1">
          <div class="name-cell">${item.logical_device_name ? esc(item.logical_device_name) + " · " : ""}${esc(status)} · ${esc(date)}${highlighted ? ` · ${nl ? "Herstelactie voor deze mislukte migratie" : "Recovery for this failed migration"}` : ""}</div>
          <div class="muted small">${scope} · ${item.backup_count} ${nl ? "back-ups" : "backups"}</div>
          ${!canRollback && Number(item.backup_count || 0) === 0 && !this._isTerminalRollback(item)
            ? `<div class="muted small">${nl ? "Geen herstelback-ups beschikbaar; automatische herstelpoging is niet veilig mogelijk." : "No recovery backups remain; an automatic recovery retry is not safe."}</div>`
            : ""}
          ${errorCode ? `<div class="muted small">${nl ? "Melding" : "Issue"}: ${esc(errorMessage)}</div>` : ""}
          ${rollbackVerification.reason ? `<div class="muted small">${nl ? "Rollbackreden" : "Rollback reason"}: ${esc(rollbackComponentReasonLabels[rollbackVerification.reason] || errorReasonLabels[rollbackVerification.reason] || rollbackVerification.reason)}</div>` : ""}
          ${rollbackVerification.conflict ? `<details class="muted small"><summary>${nl ? "Conflictdetails" : "Conflict details"}</summary><pre>${esc(JSON.stringify(rollbackVerification.conflict, null, 2))}</pre></details>` : ""}
          ${rollbackFileDetails}
          ${rollbackComponentDetails}
          ${rollbackFailureDetails}
          ${item.error_details?.path ? `<div class="muted small">${nl ? "Conflicterend bestand" : "Conflicting file"}: <code>${esc(item.error_details.path)}</code></div>` : ""}
          ${item.error_details?.current_sha256 ? `<div class="muted small">${nl ? "Hash huidige inhoud" : "Current content hash"}: <code>${esc(item.error_details.current_sha256)}</code></div>` : ""}
          ${item.error_details?.expected_migrated_sha256 ? `<div class="muted small">${nl ? "Verwachte hash na migratie" : "Expected migrated hash"}: <code>${esc(item.error_details.expected_migrated_sha256)}</code></div>` : ""}
          ${item.error_details?.original_sha256 ? `<div class="muted small">${nl ? "Hash oorspronkelijke back-up" : "Original backup hash"}: <code>${esc(item.error_details.original_sha256)}</code></div>` : ""}
        </div>
        ${canRollback && !item.rollback_blocked_by_later ? `<button class="btn small danger" ${rollbackBusy ? "disabled" : `data-action="yaml-migration-rollback" data-value="${esc(item.id)}"`}>${this.icon("mdi:backup-restore", 16)} ${action}</button>` : ""}
        ${canRollback && item.rollback_blocked_by_later ? `<div class="muted small">${this.t("mig_rollback_order")}</div>` : ""}
        ${item.status === "rolled_back" && rollbackVerification.success === true && !rollbackBusy
          ? `<button class="btn small" data-action="recovery-delete" data-value="${esc(item.id)}">${this.icon("mdi:delete-outline", 16)} ${nl ? "Herstelgeschiedenis verwijderen" : "Delete recovery history"}</button>`
          : ""}
      </div>`;
    };
    const isCompleted = (item) => this._isTerminalRollback(item);
    const pendingTransactions = visibleTransactions.filter((item) => !isCompleted(item));
    const completedTransactions = visibleTransactions.filter(isCompleted);
    const rows = pendingTransactions.map(rowFor).join("");
    const completedRows = completedTransactions.map(rowFor).join("");
    return `<div class="card">
      <h2>${this.t("mig_recovery_title")}</h2>
      ${rows || (!completedRows ? `<p class="muted small">${this.t("mig_recovery_empty")}</p>` : "")}
      ${completedRows ? `<details class="migration-history">
        <summary>${nl ? "Volledig teruggedraaide transacties" : "Fully rolled-back transactions"} (${completedTransactions.length})</summary>
        ${completedRows}
      </details>` : ""}
      ${transactions.length > visibleTransactions.length ? `<button class="btn small" data-action="recovery-history-more">${nl ? "Toon oudere transacties" : "Show older transactions"} (${visibleTransactions.length}/${transactions.length})</button>` : transactions.length ? `<p class="muted small">${nl ? "Alle " : "All "}${transactions.length} ${nl ? "transacties getoond" : "transactions shown"}</p>` : ""}
    </div>`;
  }


  _viewGroups() {
    const groupInventory = this._data.ui_group_helpers || { items: [], excluded_items: [] };
    const groupRows = (groupInventory.items || []).map((group) => {
      const entityIds = (group.entity_ids || []).join(", ") || "–";
      const reason = group.exclusion_reason || group.compatibility?.reason || group.reason;
      const status = group.excluded
        ? this.t("group_excluded")
        : group.compatibility?.status === "compatible"
          ? this.t("group_compatible")
          : this.t("group_blocked");
      return `<div class="todo">
        <div style="min-width:0;flex:1">
          <div class="name-cell">${esc(group.name || group.config_entry_id)} <span class="chip neutral">${esc(group.group_type || "–")}</span></div>
          <div class="muted small"><code>${esc(entityIds)}</code></div>
          <div class="muted small">${esc(status)} · ${esc(group.member_count ?? (group.members || []).length)} leden${reason ? ` · ${this.t("group_reason")}: ${esc(reason)}` : ""}</div>
        </div>
        <button class="btn small ${group.excluded ? "" : "primary"}" data-action="group-exclusion"
          data-group-entry-id="${esc(group.config_entry_id)}" data-excluded="${group.excluded ? "false" : "true"}">
          ${this.t(group.excluded ? "group_include" : "group_exclude")}
        </button>
      </div>`;
    }).join("");
    const staleExcluded = (groupInventory.excluded_items || []).filter((group) => group.stale).map((group) =>
      `<div class="todo"><div style="min-width:0;flex:1">
        <div class="name-cell">${esc(group.name)} <span class="chip warn">${this.t("group_stale")}</span></div>
        <div class="muted small"><code>${esc(group.entity_id || group.config_entry_id)}</code> · ${esc(group.group_type)}</div>
        <div class="muted small">${this.t("group_reason")}: ${esc(group.reason || "user_excluded")}</div>
      </div><button class="btn small" data-action="group-exclusion"
        data-group-entry-id="${esc(group.config_entry_id)}" data-excluded="false">${this.t("group_include")}</button></div>`
    ).join("");
    const groupSection = `<div class="card"><h2>${this.t("groups_exclusion_title")}</h2>
      <p class="muted small">${this.t("groups_exclusion_desc")}</p>
      ${groupRows || `<p class="muted small">${this.t("group_no_items")}</p>`}
      ${staleExcluded}
      <p class="muted small">${groupInventory.excluded_count || 0} ${this.t("group_excluded").toLowerCase()}</p>
    </div>`;
    return `<div class="grid">${groupSection}</div>`;
  }

  // ---------------------------------------------------------------- herstelcentrum
  _viewRecovery() {
    const transactions = this._data.migration_recovery || [];
    const nl = this._lang === "nl";
    const counts = {
      pending: transactions.filter((item) => this._needsRecoveryAction(item)).length,
      completed: transactions.filter((item) => this._isTerminalRollback(item)).length,
      failed: transactions.filter((item) => item.status === "failed").length,
    };
    const failureNotice = this._migrationRecoveryNotice
      ? `<div class="banner" style="--c: var(--sdm-err)" role="alert">
          ${this._migrationRecoveryNotice.kind === "rollback"
            ? (nl ? "Terugdraaien is niet volledig bevestigd. Bekijk de resultaten per bestand en verwijzing hieronder." : "Rollback was not fully confirmed. Review the per-file and per-reference results below.")
            : this.t("mig_recovery_failure_notice")}
          ${this._migrationRecoveryNotice.detail
            ? `<div class="muted small">${nl ? "Technische foutmelding" : "Technical error"}: <code>${esc(this._migrationRecoveryNotice.detail)}</code></div>`
            : ""}
          <button class="btn small" data-action="recovery-notice-dismiss">${nl ? "Melding sluiten" : "Dismiss"}</button>
        </div>`
      : "";
    return `<div class="grid">
      ${failureNotice}
      <div class="card">
        <h2>${nl ? "Herstelcentrum" : "Recovery center"}</h2>
        <p class="muted small">${nl
          ? "Hier vind je alle migraties waarvoor herstelgegevens bestaan. SDM zet alleen eigen migratiewijzigingen terug, bewaart latere gebruikersaanpassingen en maakt verwijderde automatisaties niet opnieuw aan."
          : "All migrations with recovery data are listed here. SDM reverts only its own migration changes, preserves later user edits and never recreates deleted automations."}</p>
        <div class="chips" style="gap:8px;margin:12px 0">
          <span class="chip neutral">${nl ? "Actie nodig" : "Action needed"}: ${counts.pending}</span>
          <span class="chip neutral">${nl ? "Teruggedraaid" : "Rolled back"}: ${counts.completed}</span>
          <span class="chip neutral">${nl ? "Mislukt" : "Failed"}: ${counts.failed}</span>
        </div>
      </div>
      ${this._migrationRecoveryBlock()}
    </div>`;
  }

  // ---------------------------------------------------------------- SDM-logboek
  _viewLogbook() {
    const events = this._data.sdm_log_events || [];
    const nl = this._lang === "nl";
    const filters = this._logFilters;
    const severity = (value) => value === "error" ? (nl ? "Fout" : "Error")
      : value === "warning" ? (nl ? "Waarschuwing" : "Warning") : "Info";
    const typeLabel = (value) => ({
      system: nl ? "Systeem" : "System",
      migration: nl ? "Migratie" : "Migration",
      recovery: nl ? "Herstel" : "Recovery",
      yaml_proposal: nl ? "YAML-voorstel" : "YAML proposal",
    }[value] || value || "SDM");
    const visible = events.filter((event) => {
      const date = event.created_at ? new Date(event.created_at) : null;
      const day = date && !Number.isNaN(date.getTime())
        ? [date.getFullYear(), String(date.getMonth() + 1).padStart(2, "0"), String(date.getDate()).padStart(2, "0")].join("-") : "";
      if (filters.type !== "all" && event.event_type !== filters.type) return false;
      if (filters.severity !== "all" && event.severity !== filters.severity) return false;
      if (filters.device && !String(event.logical_device_name || "").toLocaleLowerCase().includes(filters.device.toLocaleLowerCase())) return false;
      if (filters.from && (!day || day < filters.from)) return false;
      if (filters.to && (!day || day > filters.to)) return false;
      return true;
    });
    const eventRows = visible.slice(0, this._logbookLimit || 100).map((event) => {
      const date = event.created_at ? new Date(event.created_at).toLocaleString() : "";
      const level = event.severity || "info";
      const expanded = this._expanded.has(`log:${event.id}`);
      return `<div class="todo">
        <div style="min-width:0;flex:1">
          <button class="mig-device-toggle" style="width:100%;text-align:left" data-action="toggle" data-value="log:${esc(event.id)}" aria-expanded="${expanded}">
            <span class="mig-device-caret">${this.icon(expanded ? "mdi:chevron-down" : "mdi:chevron-right", 18)}</span>
            <span class="name-cell">${esc(date)} · ${esc(event.title || "")}</span>
          </button>
          <div class="muted small">${esc(event.logical_device_name || typeLabel(event.event_type))} · ${esc(typeLabel(event.event_type))}</div>
          ${expanded ? `<div class="muted small" style="margin-top:8px">${esc(event.message || "")}</div>
            ${event.reference ? `<div class="muted small"><code>${esc(event.reference)}</code></div>` : ""}
            <div class="muted small">${nl ? "Gebeurtenis-ID" : "Event ID"}: <code>${esc(event.id)}</code></div>` : ""}
        </div>
        <span class="chip ${level === "error" ? "err" : level === "warning" ? "warn" : "neutral"}">${severity(level)}</span>
      </div>`;
    }).join("");
    const proposals = this._yamlMigrationBlock();
    return `<div class="grid">
      <div class="card">
        <h2>${nl ? "SDM-gebeurtenissen" : "SDM events"}</h2>
        <div class="chips" style="justify-content:flex-end;margin:8px 0">
          <button class="btn small danger" data-action="logbook-clear">${nl ? "Logboek leegmaken" : "Clear logbook"}</button>
        </div>
        <p class="muted small">${nl ? "Alleen gebeurtenissen die Smart Device Manager zelf registreert. Algemene Home Assistant-logboeken worden niet ingelezen." : "Only events explicitly recorded by Smart Device Manager. General Home Assistant logs are not read."}</p>
        <div class="chips" style="gap:10px;flex-wrap:wrap;margin:12px 0">
          <label class="muted small">Type<br><select class="btn" data-log-filter="type">
            <option value="all" ${filters.type === "all" ? "selected" : ""}>${nl ? "Alle types" : "All types"}</option>
            <option value="system" ${filters.type === "system" ? "selected" : ""}>${typeLabel("system")}</option>
            <option value="migration" ${filters.type === "migration" ? "selected" : ""}>${typeLabel("migration")}</option>
            <option value="recovery" ${filters.type === "recovery" ? "selected" : ""}>${typeLabel("recovery")}</option>
            <option value="yaml_proposal" ${filters.type === "yaml_proposal" ? "selected" : ""}>${typeLabel("yaml_proposal")}</option>
          </select></label>
          <label class="muted small">${nl ? "Ernst" : "Severity"}<br><select class="btn" data-log-filter="severity">
            <option value="all" ${filters.severity === "all" ? "selected" : ""}>${nl ? "Alle niveaus" : "All levels"}</option>
            <option value="info" ${filters.severity === "info" ? "selected" : ""}>Info</option>
            <option value="warning" ${filters.severity === "warning" ? "selected" : ""}>${severity("warning")}</option>
            <option value="error" ${filters.severity === "error" ? "selected" : ""}>${severity("error")}</option>
          </select></label>
          <label class="muted small">${nl ? "Apparaat" : "Device"}<br><input class="btn" type="search" data-log-filter="device" value="${esc(filters.device)}" placeholder="${nl ? "Zoek apparaat" : "Find device"}"></label>
          <label class="muted small">${nl ? "Vanaf" : "From"}<br><input class="btn" type="date" data-log-filter="from" value="${esc(filters.from)}"></label>
          <label class="muted small">${nl ? "Tot en met" : "To"}<br><input class="btn" type="date" data-log-filter="to" value="${esc(filters.to)}"></label>
          <span class="muted small" style="align-self:end">${visible.length} / ${events.length}</span>
        </div>
        ${eventRows || `<p class="muted small">${nl ? "Geen gebeurtenissen gevonden voor deze filters." : "No events match these filters."}</p>`}
        ${visible.length > (this._logbookLimit || 100) ? `<button class="btn small" data-action="logbook-more">${nl ? "Meer gebeurtenissen laden" : "Load more events"} · ${Math.min(visible.length, (this._logbookLimit || 100) + 100)} / ${visible.length}</button>` : ""}
      </div>
      ${proposals}
    </div>`;
  }

  _viewMigration() {
    const mig = this._migration();
    const yamlReferences = this._data.configuration_discovery?.yaml_entity_references || {};
    const entityReferences = Array.isArray(yamlReferences.references)
      ? yamlReferences.references : [];
    const usageIds = (reference, kind) => {
      const ids = reference?.runtime_usage?.[kind]?.entity_ids;
      return Array.isArray(ids) ? ids : [];
    };
    const mixedReferences = [];
    const mixedReferenceKeys = new Set();
    for (const dev of this._data.logical_devices || []) {
      if (!dev.entity_id) continue;
      const physicalIds = new Set((dev.sources || [])
        .filter((source) => source.kind === "entity" && !source.ignored)
        .map((source) => source.id));
      const physicalRefs = entityReferences.filter((reference) => physicalIds.has(reference.entity_id));
      const sdmRefs = entityReferences.filter((reference) => reference.entity_id === dev.entity_id);
      for (const kind of ["automations", "scripts"]) {
        const physicalUsage = new Set(physicalRefs.flatMap((reference) => usageIds(reference, kind)));
        const sdmUsage = new Set(sdmRefs.flatMap((reference) => usageIds(reference, kind)));
        for (const entityId of physicalUsage) {
          const key = `${dev.id}:${kind}:${entityId}`;
          if (sdmUsage.has(entityId) && !mixedReferenceKeys.has(key)) {
            mixedReferenceKeys.add(key);
            const physicalEntities = physicalRefs
              .filter((reference) => usageIds(reference, kind).includes(entityId))
              .map((reference) => reference.entity_id);
            mixedReferences.push({ dev, kind, entityId, physicalEntities });
          }
        }
      }
    }
    const mixedRows = mixedReferences.map(({ dev, kind, entityId, physicalEntities }) =>
      `<div class="mig-device-item"><div>
        <div class="name-cell">${esc(entityId)} · ${esc(dev.name)}</div>
        <div class="muted small">${esc(kind === "automations" ? this.t("automations") : this.t("scripts"))} · fysieke bron: ${physicalEntities.map(esc).join(", ")}</div>
        <div class="muted small">SDM-entiteit: ${esc(dev.entity_id)}</div>
      </div></div>`
    ).join("");
    const rowFor = ({ dev, source, sdm }) => {
      const total = source + sdm;
      const pct = total ? Math.round((sdm / total) * 100) : 0;
      return `<tr><td class="name-cell">${esc(dev.name)}</td>
        <td><span class="chip neutral">${esc(this.typeLabel(dev.type))}</span></td>
        <td>${source}</td><td>${sdm}</td>
        <td style="min-width:140px">${total ? `<div class="bar"><i style="width:${pct}%"></i></div><span class="muted small">${pct}%</span>` : `<span class="muted small">${this.t("not_used")}</span>`}</td></tr>`;
    };
    const migrationGroups = this._migrationPhysicalGroups();
    const renderMigrationGroup = (group, physical) => {
      const expansionKey = physical ? `migration:physical:${group.id}` : `migration:logical:${group.id}`;
      const expanded = this._expanded.has(expansionKey);
      const title = this.t("mig_device_title", { name: group.name });
      const rows = group.items.map(({ group: usageGroup, item, dev, source }) => `<div class="mig-device-item">
        <div>
          <div class="name-cell">${esc(item.name)} ${this._chips(item)}</div>
          <div class="muted small">${usageGroup === "legacy_device_reference"
            ? (this._lang === "nl" ? "Oude device_id-verwijzing" : "Legacy device_id reference")
            : this.t(usageGroup)} · ${esc(source.id)} → <b>${esc(dev.entity_id || dev.name)}</b></div>
        </div>
        <div class="chips">
          ${dev.entity_id ? `<button class="btn small" data-action="copy" data-value="${esc(dev.entity_id)}">${this.icon("mdi:content-copy", 16)} ${this.t("copy")}</button>` : ""}
          ${item.edit ? `<button class="btn small" data-action="nav" data-value="${esc(item.edit)}">${this.icon("mdi:pencil", 16)} ${this.t("edit")}</button>` : ""}
        </div>
      </div>`).join("");
      const action = physical ? "migration-physical" : "migration-device";
      return `<section class="mig-device-group">
        <div class="mig-device-head">
          <button class="mig-device-toggle" data-action="toggle" data-value="${esc(expansionKey)}" aria-expanded="${expanded}">
            <span class="mig-device-caret">${this.icon(expanded ? "mdi:chevron-down" : "mdi:chevron-right", 20)}</span>
            <span class="mig-device-name">${esc(group.name)}</span>
            <span class="chip neutral">${group.items.length}</span>
          </button>
          <button class="btn small icon-only" data-action="${action}" data-value="${esc(group.id)}" data-name="${esc(group.name)}"
            title="${esc(title)}" aria-label="${esc(title)}">${this.icon("mdi:auto-fix", 16)}</button>
        </div>
        ${expanded ? `<div class="mig-device-items">${rows}</div>` : ""}
      </section>`;
    };
    const todo = [
      ...migrationGroups.physical.map((group) => renderMigrationGroup(group, true)),
      ...migrationGroups.logical.map((group) => renderMigrationGroup(group, false)),
    ].join("");
    const dinfo = this._data.dashboards || { scanned: [], skipped: [] };
    const dashSummary = [
      dinfo.scanned.length ? this.t("dash_scanned", { n: dinfo.scanned.length }) : "",
      dinfo.skipped.length ? this.t("dash_skipped", { n: dinfo.skipped.length }) : "",
    ].filter(Boolean).join(" · ");
    const hasCode = mig.todo.some((x) => x.item.in_code || x.item.in_template);
    return `<div class="grid">
      <div class="card"><h2>${this.t("dash_title")}</h2><p class="muted small">${this.t("dash_text")}</p></div>
      <div class="card"><h2>${this.t("mig_title")}</h2><div class="progress-big">
        <div class="ring" style="--p:${mig.pct ?? 0}"><span>${mig.pct === null ? "–" : mig.pct + "%"}</span></div>
        <div style="flex:1;min-width:240px"><p class="muted" style="margin:0 0 8px">${this.t("mig_text")}</p>
          <div class="chips"><span class="chip ok">${mig.viaSdm} ${this.t("via_sdm")}</span><span class="chip warn">${mig.viaSource} ${this.t("via_source")}</span></div>
          <p class="muted small" style="margin:12px 0 0">""</p></div></div></div>
      <div class="card"><h2>${this.t("mig_todo")}</h2>
        <p class="muted small" style="margin:0 0 6px">${this.t("mig_todo_text")}</p>
        ${hasCode ? `<p class="muted small" style="margin:0 0 6px">${this.t("code_hint")}</p>` : ""}
        ${todo || `<div class="allok" style="padding:14px 0">${this.icon("mdi:check-circle", 24)} ${mig.total ? this.t("mig_done") : this.t("mig_nothing")}</div>`}</div>
      ${mig.perDevice.length ? `<div class="card tablewrap"><table><thead><tr><th>${this.t("zigbee_name")}</th><th>${this.t("zigbee_kind")}</th>
        <th>${this.t("via_source")}</th><th>${this.t("via_sdm")}</th><th>${this.t("kpi_migration")}</th></tr></thead><tbody>
        ${mig.perDevice.map(rowFor).join("")}</tbody></table></div>` : ""}
      ${mixedReferences.length ? `<div class="card">
        <h2>${this.t("mixed_refs_title")} · ${mixedReferences.length}</h2>
        <p class="muted small">${this.t("mixed_refs_text")}</p>
        <div class="mig-device-items">${mixedRows}</div>
      </div>` : ""}
    </div>`;
  }
}

if (!customElements.get("sdm-panel")) customElements.define("sdm-panel", SdmPanel);