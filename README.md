<p align="center"><img src="https://raw.githubusercontent.com/daviddecrock/smart-device-manager-public/main/images/logo.png" width="200" alt="Smart Device Manager"></p>

# Smart Device Manager

[![Validate](https://github.com/daviddecrock/smart-device-manager-public/actions/workflows/validate.yml/badge.svg)](https://github.com/daviddecrock/smart-device-manager-public/actions/workflows/validate.yml)
[![Tests](https://github.com/daviddecrock/smart-device-manager-public/actions/workflows/tests.yml/badge.svg)](https://github.com/daviddecrock/smart-device-manager-public/actions/workflows/tests.yml)
[![Release](https://img.shields.io/github/v/release/daviddecrock/smart-device-manager-public)](https://github.com/daviddecrock/smart-device-manager-public/releases)
[![Openen in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=daviddecrock&repository=smart-device-manager-public&category=integration)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**Nederlands** | [English](#english)

 > **Ontwikkelversie 0.13.0 — geen productieversie.** De geautomatiseerde testmatrix dekt Home Assistant 2026.9.2 en 2026.11.1. De synthetische schaalcampagne en de geautomatiseerde migratie- en rollbackregressies zijn onderdeel van de test suite. Dit is geen verklaring dat alle Home Assistant-integraties of apparaatcombinaties live zijn gevalideerd.

Smart Device Manager (SDM) is een Home Assistant-integratie die **logische apparaten** maakt. Een logisch apparaat is een vaste entiteit waar je automatiseringen en dashboards naar verwijzen, gekoppeld aan een fysiek apparaat (de bron). Vervang je het fysieke apparaat, dan wijzig je alleen de koppeling. Je automatiseringen blijven werken. Opdrachten aan de SDM-entiteit worden doorgestuurd naar de op dat moment gekoppelde fysieke entiteit. Die fysieke entiteit blijft zichtbaar in Home Assistant en mag in traces of logboeken verschijnen als doel van de doorgestuurde opdracht; dat is normaal. Automatiseringen, scripts en dashboardkaarten verwijzen naar de SDM-entiteit, niet naar de fysieke bron.

## Ontwerpprincipe: brede compatibiliteit

SDM is niet beperkt tot Zigbee of één fabrikant. Het ontwerp is gericht op zoveel mogelijk Home Assistant-apparaten, entiteiten en integraties. SDM beoordeelt ondersteuning op basis van de werkelijk beschikbare mogelijkheden en het gedrag van een entiteit. Waar volledige overname niet veilig of technisch mogelijk is, toont SDM duidelijk welke functies gedeeltelijk ondersteund, niet ondersteund of geblokkeerd zijn. Dit is een uitbreidingsdoel; het betekent niet dat elke integratie vandaag al volledig getest of ondersteund is. Zie [de architectuurprincipes](docs/SDM_ARCHITECTURE_PRINCIPLES.md).

## Wat kan het

| Type | Wat wordt overgenomen |
|---|---|
| Schakelaar | aan/uit (bron: schakelaar of lamp) |
| Lamp | helderheid, kleurtemperatuur, kleur (hs, xy, rgb, rgbw, rgbww), effecten, transition, flash |
| Rolluik | open, dicht, stop, positie, kanteling |
| Klimaat | modus, doeltemperatuur, presets, ventilator, zwenken, vochtigheid |
| Ventilator | snelheid, standen, zwenken, richting |
| Slot | vergrendelen, ontgrendelen, openen, code |
| Aan/uit-sensor | beweging, contact, rook, lek, ... met het type van de bron |
| Sensor | elk type, met eenheid en statistiekklasse van de bron |
| Temperatuur, vochtigheid, vermogen, energie | vaste sensortypes |
| Knop | acties van Zigbee2MQTT-knoppen (enkel, dubbel, lang, ...) met optionele vertaling van actienamen |

Verder:
- **Eén expliciete bron.** Gewone logische apparaten hebben precies één fysieke bron. Valt die uit, dan wordt de SDM-entiteit `unavailable`; er is geen automatische overschakeling. Een logische knop mag daarnaast een tweede, onafhankelijke fysieke knopbron gebruiken: acties van beide knoppen worden afzonderlijk verwerkt. Dat is geen reservebron of failover.
- **Zigbee2MQTT-inventaris.** Leest je Zigbee-apparaten en deelt ze in per soort en mogelijkheid.
- **Migratie uitsluiten.** Je kunt een volledig fysiek Home Assistant-apparaat (alle bijbehorende entiteiten) tijdelijk uitsluiten van migratie. De keuze blijft bewaard en kan op elk moment ongedaan worden gemaakt.
- **Dynamische mogelijkheden.** SDM volgt de functies die de gekozen fysieke bron daadwerkelijk aanbiedt. Toegevoegde of verdwenen functies worden zichtbaar ter beoordeling; nieuwe entiteiten op hetzelfde fysieke apparaat kunnen als extra logisch apparaat worden voorgesteld. Bestaande SDM-entiteiten en entity-ID's blijven behouden. Tijdelijke onbeschikbaarheid of onvolledige apparaatmetadata geldt nooit als bewijs dat een functie verdwenen is. Zie [capability discovery en reconciliation](docs/CAPABILITY_RECONCILIATION.md).
- **Waar gebruikt.** De actie `smart_device_manager.where_used` toont in welke automatiseringen, scripts, scenes en groepen een entiteit voorkomt.
- Alleen lezen waar geen opdrachten nodig zijn, en geen polling.

## Beheerpaneel

Na de installatie verschijnt **Smart Device Manager** in de zijbalk van Home Assistant (alleen voor beheerders). Daar zie je op één plek:

- een **overzicht** met aantallen, de status van Zigbee2MQTT en aandachtspunten, zoals onbeschikbare bronnen;
- alle **logische apparaten** met hun live toestand, fysieke bron(nen) en waar ze gebruikt worden;
- je **Zigbee-apparaten** per soort en mogelijkheid;
- **toevoegen, koppeling wijzigen en verwijderen** van logische apparaten, rechtstreeks in het paneel;
- de **migratiecontrole**: statische verwijzingen in ondersteunde YAML-configuratie, Lovelace-dashboards en compatibele UI-gemaakte Home Assistant-groepen. Per logisch apparaat worden alle gevonden verwijzingen naar de actieve fysieke bron(nen) samen gemigreerd. UI-groepen kunnen afzonderlijk en blijvend worden uitgesloten en later opnieuw opgenomen. Dynamische YAML-verwijzingen kunnen alleen bewust worden overgeslagen; ze blijven dan ongewijzigd. Niet-ondersteunde of onveilige verwijzingen blokkeren de migratie. Jinja wordt nooit uitgevoerd;
- de **rollbackactie** rechtstreeks bij een logisch apparaat nadat een migratie is uitgevoerd. Bij een lopende rollback kun je het herstel opnieuw proberen; als een nieuwere transactie eerst moet worden teruggedraaid, wordt de actie uitgeschakeld met een duidelijke melding.
- **legacy- en gemengde verwijzingen**: YAML-verwijzingen met `device_id` worden apart getoond en nooit automatisch omgezet. SDM meldt ook automatiseringen die tegelijk een fysieke bron en SDM-entiteit gebruiken. Deze aandachtspunten moeten handmatig worden beoordeeld of bewust ongewijzigd blijven; een 100%-score voor entiteitsmigratie betekent niet dat deze legacy-verwijzingen zijn opgelost. Een fysieke entiteit die in een trace verschijnt omdat SDM een opdracht doorstuurt, is geen niet-gemigreerde automatisatiereferentie: de migratie controleert configuratieverwijzingen, niet de verwachte runtime-doorsturing.


## Installatie

### Via HACS
Gebruik de knop **Openen in HACS** bovenaan deze pagina. Je kunt de repository ook handmatig toevoegen:
1. HACS → drie puntjes → **Aangepaste repositories**.
2. Voeg `https://github.com/daviddecrock/smart-device-manager-public` toe als categorie **Integratie**.
3. Installeer **Smart Device Manager** en herstart Home Assistant.


### Handmatig
1. Kopieer de map `custom_components/smart_device_manager` naar `/config/custom_components/`.
2. Herstart Home Assistant.

Voeg daarna de integratie toe via **Instellingen → Apparaten en diensten → Integratie toevoegen → Smart Device Manager**.

## Gebruik
1. Open Smart Device Manager en kies **Logisch apparaat toevoegen**.
2. Geef een naam en kies het type. De entiteit krijgt de naam `SDM <naam>`.
3. Kies de fysieke bron. Alleen bij een knop kun je optioneel een tweede, onafhankelijke knopbron kiezen.
4. Vervang je later een apparaat: kies **Koppeling wijzigen**. De entiteit en je automatiseringen blijven hetzelfde.

   Heeft één logisch apparaat meerdere functies en biedt het nieuwe fysieke toestel er minder aan, dan toont SDM alle ontbrekende functies samen. **Bewaren** houdt de SDM-entiteiten en entity-ID's intact, maakt ze onbeschikbaar en bewaart de bronkenmerken zodat ze bij een latere vervanging met meer functies opnieuw gekoppeld kunnen worden. **Verwijderen** verwijdert de ontbrekende entiteiten en hun bronkoppelingen. Annuleren laat de volledige configuratie ongewijzigd.

Voor Zigbee2MQTT gebruikt de integratie de bestaande MQTT-integratie van Home Assistant. De standaard basistopic is `zigbee2mqtt` en is aanpasbaar via het tandwiel van de integratie.
Het basistopic is een MQTT-topicpad: `+`, `#` en nultekens zijn niet toegestaan, zodat SDM geen onbedoelde wildcard-abonnementen kan registreren. Voor knopabonnementen moeten Zigbee2MQTT-apparaatnamen één topicniveau vormen; namen met `/`, `+`, `#` of nultekens worden niet als knopbron aangeboden.

De MQTT-status geeft de **werkelijke brokerverbinding** weer, niet alleen of de Home Assistant-integratie geladen is. Bij een verbroken brokerverbinding of een expliciet offline gemelde Zigbee2MQTT-bridge worden Zigbee-functies als niet beschikbaar gemeld en oude bridge- en apparaatstatussen gewist. Na herstel verschijnen ze pas opnieuw na verse berichten. Vóór de eerste apparatenlijst blijft de aanwezigheid onbekend. Daarna blijft een logische knop alleen beschikbaar als minstens één ingestelde knopbron in de actuele apparatenlijst staat en niet expliciet offline is. Acties van een verdwenen of expliciet offline knopbron worden genegeerd; een andere ingestelde knopbron blijft onafhankelijk werken. Na een MQTT-herverbinding wacht SDM opnieuw op een verse apparatenlijst. Tot die lijst binnen is, toont het beheerpaneel geen verouderde Zigbee-apparaten en worden vervangingsvoorstellen tijdelijk gepauzeerd. Ook late knopberichten worden in die tussenperiode genegeerd. Na een MQTT-herverbinding accepteert SDM de retained apparatenlijst als actuele snapshot zolang de bridge niet expliciet offline staat. Als de bridge zelf offline meldt, worden apparatenlijsten tijdens die offline-status genegeerd; na herstel accepteert SDM de opnieuw gepubliceerde lijst. Na herstel start een nog niet gestarte adapter meteen; bestaande abonnementen worden door Home Assistant hersteld en knoppen die tijdens de storing zijn toegevoegd, worden alsnog ingeschreven. SDM voorkomt daarbij dubbele abonnementen.

## Migratie en herstel
- De migratie is per logisch apparaat transactioneel: ondersteunde YAML-verwijzingen, dashboardverwijzingen en compatibele UI-groepen worden samen verwerkt. De groepsopties worden vooraf gecontroleerd en met checksum geback-upt. Een onvolledige scan, onveilige verwijzing, gewijzigde groepsleden of dubbelzinnig doel blokkeert de uitvoering.
- UI-groepen die een actieve fysieke bron bevatten, worden per groep getoond met naam, entiteit-ID, type en leden. Compatibele groepen worden standaard meegenomen; expliciet uitgesloten groepen blijven ongewijzigd en zijn afzonderlijk opnieuw op te nemen.
- Ondersteunde Lovelace YAML- en opslagdashboards worden mee gemigreerd. Dynamische dashboardverwijzingen en onvolledige dashboardscans blokkeren de uitvoering.
- SDM maakt en controleert eerst back-ups van alle betrokken YAML- en dashboardbestanden én de oorspronkelijke opties van elke UI-groep. Daarna worden de wijzigingen geschreven en geverifieerd; Lovelace-configuraties worden opnieuw ingelezen. Rollback controleert hashes en groepsopties en weigert latere handmatige wijzigingen te overschrijven. Transacties met overlappende entiteitsverwijzingen of dezelfde UI-groep moeten van nieuw naar oud worden teruggedraaid. Onafhankelijke apparaatmigraties in hetzelfde YAML-bestand kunnen in beide volgordes worden teruggedraaid; oudere transacties zonder mappingmetadata blijven bewust conservatief beschermd.
- `verified` bevestigt de verwachte bestandsinhoud, de herladen dashboardconfiguratie en de toegepaste UI-groepsopties. Het bevestigt niet dat automatiseringen functioneel werken. Wanneer `automations.yaml` wordt gewijzigd of hersteld, herlaadt SDM de automatiseringen. SDM herlaadt geen scripts en herstart Home Assistant niet.
- Dynamische YAML-verwijzingen kunnen afzonderlijk worden overgeslagen; de bijbehorende tekst blijft ongewijzigd. Algemene templatevelden worden niet inhoudelijk geëvalueerd of herschreven en verschijnen als waarschuwing. UI-gemaakte groephelpers worden uitsluitend via hun gecontroleerde config-entry-opties gemigreerd; dynamische YAML- of dashboardverwijzingen naar groepen blijven onder de bestaande scan- en blokkeerregels vallen.

## Beperkingen
- Dashboards, Jinja-sjablonen en externe systemen worden door **Waar gebruikt** niet als automatische YAML-migratiebronnen behandeld.
- Favoriete posities van rolluiken en dergelijke stel je per nieuwe entiteit zelf in.
- Alarmpanelen, camera's en mediaspelers worden niet ondersteund.
- SDM biedt geen bediening aan die de gekozen fysieke bron niet ondersteunt.

## Ontwikkeling
```
pip install -r requirements_test.txt
pytest
```

## Licentie
MIT, zie [LICENSE](https://github.com/daviddecrock/smart-device-manager-public/blob/main/LICENSE).

---

<a name="english"></a>
# Smart Device Manager (English)

 > **Development version 0.13.0 — not a production release.** The automated test matrix covers Home Assistant 2026.9.2 and 2026.11.1. The synthetic scale campaign and automated migration and rollback regressions are included in the test suite. This does not claim that every Home Assistant integration or device combination has been validated live.

Smart Device Manager (SDM) is a Home Assistant integration that creates **logical devices**: a stable entity that your automations and dashboards refer to, linked to a physical device (the source). If you replace the physical device you only change the link, and your automations keep working. Commands sent to the SDM entity are forwarded to the currently linked physical entity. The physical entity remains visible in Home Assistant and may appear in traces or logs as the target of that forwarded command; this is expected. Automations, scripts and dashboard cards should address the SDM entity, not the physical source.

## Features
- Logical types: switch, light (brightness, colour, effects), cover (position, tilt), climate, fan, lock, binary sensor, generic sensor, temperature, humidity, power, energy and button (Zigbee2MQTT actions with optional action-name translation).
- Ordinary logical devices use one explicitly selected physical source. If it becomes unavailable, the SDM entity becomes unavailable; there is no automatic failover. A logical button may use an additional independent physical button source, with events from both handled separately.
- Zigbee2MQTT inventory that classifies your Zigbee devices by kind and capability.
- **Migration exclusions.** Exclude a complete physical Home Assistant device (all its entities) from migration. The choice is persistent and can be undone at any time.
- A `smart_device_manager.where_used` action that shows which automations, scripts, scenes and groups use an entity.

## Management panel

After installation **Smart Device Manager** appears in the Home Assistant sidebar (administrators only). It shows an overview, logical devices and their sources, Zigbee devices by kind and capability, and a per-device migration review covering supported YAML, Lovelace dashboard references and compatible UI-created Home Assistant groups. Compatible groups containing an active physical source are included by default; per-group exclusions are persistent and reversible. All eligible references for a logical device are handled together. Dynamic YAML references may be explicitly skipped and remain unchanged; unsafe or ambiguous references block migration. Jinja templates are never executed. After migration, the logical-device card provides the appropriate rollback action, including retry for pending recovery and an explanation when a newer transaction must be rolled back first.

When replacing a physical device with fewer capabilities, SDM presents all missing capabilities in one grouped decision. **Keep** preserves the SDM entities and their entity IDs, marks them unavailable, and stores source metadata so they can be reconnected when a later replacement offers more capabilities. **Delete** removes the missing entities and source mappings. Cancel leaves the configuration unchanged.

## Installation
**HACS:** add `https://github.com/daviddecrock/smart-device-manager-public` as a custom repository (category Integration), install, restart.
**Manual:** copy `custom_components/smart_device_manager` to `/config/custom_components/` and restart.
Then add the integration under **Settings → Devices & services**.

## Usage
Open the integration, choose **Add logical device**, pick a name and type, then link one physical source. For a logical button, you may add a second independent button source. Use **Change source** after replacing a device.

The Zigbee2MQTT adapter uses Home Assistant's existing MQTT integration. Its base topic is `zigbee2mqtt` by default and can be changed in the integration options. The base topic must be a literal MQTT topic path; `+`, `#`, and null characters are rejected to prevent unintended wildcard subscriptions. Button subscriptions also require a single-level Zigbee2MQTT device name; names containing `/`, `+`, `#`, or null characters are excluded as button sources. Its MQTT status reflects the **actual broker connection**, not merely whether the Home Assistant integration is loaded. Zigbee functions are marked unavailable while the broker is disconnected or the Zigbee2MQTT bridge explicitly reports offline, and stale bridge/device states are cleared. They only reappear after fresh messages arrive. Before the first device inventory arrives, presence remains unknown. Afterwards, a logical button is available only while at least one configured button source appears in the current device inventory and is not explicitly offline. Actions from a missing or explicitly offline button source are ignored; another configured button source continues independently. After an MQTT reconnect, SDM waits for a fresh device inventory again. Until it arrives, the management panel hides stale Zigbee devices and replacement suggestions are paused. Late button messages are ignored during this interval as well. After an MQTT reconnect, SDM accepts the retained device list as the current snapshot as long as the bridge has not explicitly reported offline. If the bridge itself reports offline, device lists are ignored during that offline state; after recovery, SDM accepts the republished list. When MQTT reconnects, an adapter that has not started yet starts immediately; Home Assistant restores existing subscriptions, and buttons added during the outage are subscribed afterwards without duplicates.

## YAML migration and recovery
- Migration is transactional per logical device. Eligible static references in supported YAML, Lovelace dashboards and compatible UI-created Home Assistant groups are processed together; incomplete scans, unsafe references, changed group membership and ambiguous targets block execution.
- UI-created groups containing an active physical source are listed with their name, entity ID, type and members. Compatible groups are included by default; per-group exclusions persist and can be reversed.
- Supported Lovelace YAML and storage dashboards are included in the migration transaction. Dynamic dashboard references and incomplete dashboard scans block execution.
- SDM verifies backups of all affected YAML and dashboard files and the original options of every affected UI group before writing. It verifies the resulting content and reloads dashboard configuration. Rollback checks file hashes and group options and refuses to overwrite later manual edits. Transactions with overlapping entity references or the same UI group must be rolled back newest first. Independent device migrations in the same YAML file can be rolled back in either order; older transactions without mapping metadata remain conservatively protected.
- `verified` confirms expected file content, dashboard reload and the applied UI-group options, not that automations work. When `automations.yaml` is changed or restored, SDM reloads automations; it does not reload scripts or restart Home Assistant.
- Dynamic YAML references can be skipped individually and remain unchanged. General template fields are not evaluated or rewritten and are shown as warnings. UI-created group helpers are migrated only through their checked config-entry options; dynamic YAML or dashboard references to groups remain subject to the existing scan and blocking rules.
- Legacy YAML `device_id` references are reported separately and are never converted automatically. SDM also reports automations that use both a physical source and its SDM entity. Review these manually or consciously leave them unchanged; a 100% entity-migration score does not mean these legacy references are resolved. A physical entity appearing in a trace because SDM forwarded a command is not an unmigrated automation reference; migration checks configuration references, not the expected runtime forwarding.

## Limitations
Alarm panels, cameras and media players are not supported. Favourite cover positions must be set per new entity.

## License
MIT, see [LICENSE](https://github.com/daviddecrock/smart-device-manager-public/blob/main/LICENSE).
