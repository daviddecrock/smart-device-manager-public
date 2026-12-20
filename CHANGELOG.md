# Changelog

## 0.15.0
- Zigbee-knopacties en native Home Assistant-apparaattriggers kunnen via SDM worden gemigreerd. De logische knop behoudt de automatiseringstriggers bij vervanging van de fysieke knop; de vervanging en actiemapping verlopen expliciet.
- Fysieke bronentiteiten kunnen per logisch apparaat centraal verborgen of opnieuw zichtbaar gemaakt worden. Individuele broninstellingen blijven beschikbaar; SDM herstelt alleen de zichtbaarheid die het zelf heeft aangepast.
- Migratie en herstel zijn verder aangescherpt: veilige migratie zonder bestaande verwijzingen, behoud van reeds naar SDM omgezette verwijzingen, afhankelijkheidsbewuste rollback en detectie van gewijzigde entity-ID's.
- Migratie per apparaat is ook beschikbaar voor apparaten met één entiteit. Dashboardinventarisatie en verwijzingsdetectie zijn uitgebreid en efficiënter gemaakt.
- Beheerpaneelverbeteringen voor dynamische dashboardverwijzingen en bron-/apparaatbediening.

## 0.14.0
- Optionele cumulatieve energiesensor per energiemeter: bewaart een eigen cumulatieve teller over fysieke bronwissels, met persistente baseline en veiligheidsbevriezing bij onverwachte tellerreset. De bestaande reguliere energiesensor blijft ongewijzigd.
- Bestaande energiegeschiedenis kan later expliciet worden ingeschakeld vanuit de broninstellingen; ongeldige of verouderde selecties worden gevalideerd.
- Verbeteringen aan migratie- en rollbackafhandeling voor vervangende fysieke bronnen, met behoud van de stabiele SDM-identiteit en expliciete controle van compatibiliteit.
- Betrouwbaardere migratie van YAML- en dashboardverwijzingen, plus uitgebreidere regressietests voor dashboardmigratie, rollback en identiteitsbehoud.
- Beheerpaneelverbeteringen voor vertalingen, vernieuwen en herstel van de weergave na navigatie of hervatten.

## 0.13.0
- Eén stabiele logische ouder kan meerdere afzonderlijke capability-entiteiten beheren. Het vervangen van een fysiek apparaat koppelt alle passende functies van die ouder samen. Ontbrekende functies worden in één overzicht gebundeld: de gebruiker kan ze bewaren als onbeschikbare, later opnieuw koppelbare SDM-entiteiten met dezelfde entity-ID, of verwijderen. Dubbelzinnige koppelingen blokkeren de volledige wijziging.
- Capability discovery en reconciliation: SDM volgt de actuele mogelijkheden van fysieke bronnen en vraagt expliciete beoordeling bij toegevoegde of verdwenen functies. Tijdelijke onbeschikbaarheid of onvolledige metadata leidt niet tot automatische verwijdering.
- Volledige fysieke Home Assistant-apparaten kunnen blijvend en omkeerbaar van migratie worden uitgesloten. Alle bijbehorende entiteiten worden genegeerd en uitgesloten apparaten verschijnen niet als vervangingsvoorstel.
- Migratiecontrole en uitvoering bieden twee expliciete scopes: **per bron** migreert alleen de geselecteerde functie/capability; **per apparaat** migreert alle functies van dezelfde logische ouder samen. Ondersteunde statische verwijzingen in YAML-configuratie, Lovelace YAML- en opslagdashboards en compatibele UI-gemaakte groepen worden binnen de gekozen scope samen behandeld.
- UI-groepen worden zichtbaar opgesomd met naam, entity-ID, type en leden. Compatibele groepen worden standaard meegenomen; uitsluiting is per groep instelbaar en later ongedaan te maken.
- Migratie is transactioneel: onvolledige scans, onveilige of dubbelzinnige verwijzingen en niet-ondersteunde structuren blokkeren de uitvoering. Dynamische YAML-verwijzingen kunnen bewust worden overgeslagen en blijven dan ongewijzigd; Jinja wordt nooit uitgevoerd.
- Hersteltransacties bewaren en verifiëren back-ups van configuratie- en dashboardbestanden en de oorspronkelijke opties van UI-groepen. Rollback controleert integriteit en weigert latere handmatige wijzigingen te overschrijven.
- Het tabblad Logische apparaten toont na migratie de passende rollbackactie, inclusief opnieuw proberen bij een openstaande rollback en blokkering wanneer een nieuwere transactie eerst moet worden teruggedraaid.
- De beheerinterface toont bronnen en functies compact en inklapbaar, met aantallen en samenvattingen. Het bronzoekveld filtert correct, de navigatie blijft na aanmaken of hernoemen op de SDM-pagina en de migratieteller telt alleen echte entiteitsmigraties. Na migratie en rollback wordt de inventaris automatisch vernieuwd.
- Migratiepreview en -uitvoering zijn alleen beschikbaar voor beheerders. SDM herlaadt geen automatiseringen of scripts en herstart Home Assistant niet.
- Legacy YAML-verwijzingen met `device_id` worden afzonderlijk getoond en nooit automatisch omgezet. Niet aan SDM gekoppelde fysieke Zigbee-entiteiten en automatiseringen met zowel fysieke als SDM-verwijzingen krijgen aparte waarschuwingen; een volledige entiteitsmigratiescore verbergt deze aandachtspunten niet.
- Rollbackstatus blijft langer dan vijf minuten actief gecontroleerd zolang het paneel geopend blijft. Bij het verlaten van het paneel stopt alleen de browserpoller; de backendtransactie blijft veilig doorlopen.
- YAML- en dashboardinventarisatie gebruikt alleen request-lokale gegevens. Nieuwe YAML-wijzigingen worden bij een volgende overview-aanvraag opnieuw ingelezen; dashboardinventarisatie wordt binnen één aanvraag niet dubbel uitgevoerd.
- MQTT- en Zigbee2MQTT-beschikbaarheid volgen de werkelijke broker- en bridge-status. Na herstel wacht SDM op actuele apparaatmetadata, verbergt verouderde inventaris en voorkomt dubbele MQTT-abonnementen.
- CI-validatie omvat Home Assistant 2026.9.2 en 2026.11.1. De gecontroleerde praktijktest in een afzonderlijke Home Assistant-installatie moet nog worden uitgevoerd.

## 0.1.0
- Eerste versie: config flow, opslag, inventaris, diagnostische sensoren, diagnostiek.

## 0.2.0
- Zigbee2MQTT-adapter (alleen lezen) via de bestaande MQTT-integratie.
- Apparaten, fabrikant, model en capabilities worden ingelezen en genormaliseerd.
- Nieuwe sensoren: Zigbee-apparaten en Zigbee2MQTT status.
- Instelbare basistopic via de opties van de integratie.
- Diagnostiek bevat de Zigbee-apparaatlijst en Modbus-entiteiten.

## 0.3.0
- Capability Engine: eenduidige mogelijkheden en apparaatsoorten (lamp, schakelaar, rolluik, thermometer, ...).
- Zigbee-instellingen (power_on_behavior, child_lock, ...) worden niet meer als mogelijkheid geteld.
- Kleur (xy/hs) wordt als één mogelijkheid 'color' herkend; meerkanaals meters en schakelaars worden genormaliseerd.
- Home Assistant-adapter: classificeert bestaande entiteiten van andere integraties (alleen lezen).
- Diagnostiek bevat 'sources' per integratie in plaats van de Modbus-lijst.

## 0.4.0
- Logische apparaten (config subentries): schakelaar, temperatuur, luchtvochtigheid, vermogen, energie.
- Hoofdbron en optionele reservebron; automatisch overschakelen bij uitval.
- Koppeling wijzigen via 'Koppeling wijzigen' zonder dat entiteit of automatiseringen veranderen.
- Schakelaars sturen enkel de actieve bron aan.
- Energietellers hebben bewust geen reservebron (voorkomt sprongen in statistieken).

## 0.4.1
- Vertaling hersteld: hoekige haken in de beschrijving gaven 'UNCLOSED_TAG'.

## 0.5.0
- Logisch type 'Rolluik / cover': open, dicht, stop, positie en kanteling worden doorgegeven aan de actieve bron.
- Ondersteunde functies, positie en type (shutter, blind, ...) worden van de actieve bron overgenomen.

## 0.6.0
- Nieuwe actie 'Waar gebruikt' (smart_device_manager.where_used): toont in welke automatiseringen, scripts, scenes en groepen een bron of logische entiteit voorkomt, met links om ze te openen.
- Zonder entiteit toont ze een overzicht voor al je logische apparaten.

## 0.6.1
- Logo en integratie-icoon toegevoegd (brand/-map, ondersteund vanaf Home Assistant 2026.3).

## 0.6.2
- Logo vervangen door de versie met transparante achtergrond (werkt in licht en donker thema).

## 0.7.0
- Logisch type 'Lamp (helderheid en kleur)': aan/uit, helderheid, kleurtemperatuur en kleur (hs, xy, rgb), transition en flash.
- Kleurmodi, bereik van de kleurtemperatuur en ondersteunde functies worden van de actieve bron overgenomen.

## 0.7.1
- Lamp: effecten (lijst en actief effect), rgbw- en rgbww-kleuren worden ook overgenomen en doorgegeven. Alle lampfuncties zijn nu compleet.

## 0.8.0
- Nieuwe logische types: klimaat (thermostaat/airco), ventilator, slot, aan/uit-sensor (beweging, contact, rook, lek, ...) en sensor (willekeurig type).
- Alle eigenschappen en opdrachten van de bron worden overgenomen.
- Tellers (energie, gas, water) kunnen geen reservebron krijgen.

## 0.9.0
- Logisch type 'Knop': een event-entiteit die de acties van één of twee Zigbee-knoppen doorgeeft (enkel, dubbel, lang, ...).
- Optionele vertaling van actienamen (bron=logisch), zodat je een knop van een ander merk kunt gebruiken zonder je automatiseringen aan te passen.
- 'Waar gebruikt' toont voor knoppen ook automatiseringen met apparaat-triggers.

## 0.10.0
- Beheerpaneel in de zijbalk: overzicht, logische apparaten, Zigbee-apparaten en migratie, met live toestanden, zoeken en filteren, in het Nederlands en Engels.
- Nieuwe WebSocket-opdracht smart_device_manager/overview voor het paneel.

## 0.10.1
- Beheerpaneel: logische apparaten toevoegen, de koppeling wijzigen en verwijderen rechtstreeks vanuit het paneel, zonder eerst naar de instellingen te gaan.
- Bij verwijderen waarschuwt het paneel als het apparaat nog in automatiseringen, scripts of scènes gebruikt wordt.

## 0.11.0
- Migratie: ook dashboards worden doorzocht (opgeslagen en YAML), inclusief sjablonen en code in kaarten zoals custom:button-card. Per treffer zie je dashboard, weergave, kaart en of de entiteit in code staat, met een link om het dashboard te bewerken.
- Automatiseringen en scripts waarin een entiteit enkel in een sjabloon staat, worden nu ook gevonden en gemarkeerd.
- Schakelaar in het paneel om dashboards wel of niet mee te nemen; de keuze wordt onthouden.
