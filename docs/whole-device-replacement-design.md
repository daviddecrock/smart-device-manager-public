# Whole-device replacement — ontwerp en acceptatiecriteria

Status: implementatie en gerichte regressietests aanwezig op `feature/whole-device-replacement`; de laatste CI-run valideert de aanvullingen voor runtime device-referenties en extra fysieke entiteiten. Er is nog geen toestemming voor een praktijktest op de live Home Assistant-installatie.

## Doel

Een volledig fysiek apparaat vervangen door een ander apparaat zonder de stabiele SDM-identiteit of bestaande configuratie van de gebruiker onbedoeld te wijzigen. De bestaande SDM-entity_id's, unique_id's, namen en logische apparaatstructuur blijven behouden. Alleen expliciet goedgekeurde fysieke bronkoppelingen veranderen.

## Vastgelegde gebruikersbeslissingen

1. De bestaande SDM-entity_id en unique_id blijven exact behouden.
2. Alleen bestaande SDM-functies worden gekoppeld. Extra functies van het nieuwe fysieke apparaat worden gemeld, maar niet automatisch aangemaakt.
3. Het oude fysieke apparaat wordt nooit door SDM verwijderd. De gebruiker beheert de verwijdering in Home Assistant of de apparaat-integratie.
4. Verwijderen van een SDM-functie die elders gebruikt wordt vereist een duidelijke waarschuwing en een expliciete bevestiging dat automatiseringen, scripts en dashboards kunnen breken. Een herstelmogelijkheid wordt aangeboden wanneer de volledige herstelbaarheid vooraf bewezen is.
5. Bij verwijderen van een volledig logisch apparaat geldt standaard blokkeren zodra bekende verwijzingen worden gevonden. De gebruiker mag daarnaast expliciet kiezen voor geforceerd verwijderen ondanks die verwijzingen, na een afzonderlijke waarschuwing en bevestiging. Geforceerd verwijderen herschrijft verwijzingen nooit automatisch. Onvolledige scans worden altijd als onvolledig gemeld; onbekende opslaglocaties mogen nooit als ongebruikt worden voorgesteld. Als volledige herstelbaarheid van subentries én entity-registry-metadata niet aantoonbaar bewezen is, wordt verwijderen expliciet als onomkeerbaar gepresenteerd.

## Functionele workflow

### A. Selectie en inventarisatie

- Start vanuit één logisch SDM-apparaat.
- Toon de huidige fysieke bron(nen) en alle actieve SDM-functies die bij hetzelfde logische apparaat horen.
- Laat de gebruiker een nieuw fysiek apparaat kiezen.
- Maak een momentopname van de entity registry, device registry, actuele states en SDM-subentries. Dit is uitsluitend een preview; er worden nog geen wijzigingen uitgevoerd.
- Detecteer kandidaten op basis van apparaatidentiteit, entity domain, device_class, eenheid en beschikbare functionaliteit. Naamovereenkomst alleen is nooit voldoende.

### B. Functietoewijzing

- Toon per bestaande SDM-functie een voorgestelde nieuwe fysieke entity.
- Automatische voorstellen blijven suggesties; de gebruiker kan per functie handmatig een andere kandidaat selecteren.
- Een fysieke entity mag maximaal aan één SDM-functie binnen dezelfde transactie worden toegewezen, tenzij een expliciete, geteste uitzondering bestaat.
- Controleer bij elke keuze opnieuw de actuele registry- en stategegevens vóór toepassen.
- Dezelfde fysieke entity mag niet stilzwijgend aan twee bestaande capabilities gekoppeld worden.
- Niet-toegewezen bestaande functies worden als ontbrekend getoond en vereisen een afzonderlijke beslissing.
- Extra functies op het nieuwe apparaat worden alleen informatief getoond als overige fysieke entiteiten; ze worden niet automatisch SDM-functies.

### C. Domein- en servicecompatibiliteit

Een SDM-entity behoudt zijn eigen HA-domein. De fysieke bron mag alleen verschillen wanneer SDM een expliciete, geteste service-adapter heeft voor de betreffende capability.

- Bestaande, expliciet toegelaten combinaties (bijvoorbeeld switch ↔ light) blijven toegestaan.
- Een cover-entity mag niet automatisch naar een screen-entity worden gekoppeld zolang er geen bewezen adapter bestaat die alle benodigde opdrachten, attributen, positie/tilt en beschikbaarheid correct vertaalt.
- Onbekende of niet-geteste domeincombinaties worden geblokkeerd, ook bij handmatige selectie. Handmatige selectie mag veiligheidscontroles niet omzeilen.
- Een adapter moet per capability expliciet aangeven welke opdrachten en attributen ondersteund worden. Ontbrekende opdrachten mogen nooit stilzwijgend genegeerd worden.

### D. Ontbrekende functies en overslaan

Per bestaande SDM-functie die geen vervanger heeft:

- **Behouden / overslaan:** SDM-entity_id blijft bestaan, de functie wordt opgeschort en SDM stuurt geen opdrachten meer naar de oude fysieke bron. De oorspronkelijke bronconfiguratie en signature blijven beschikbaar voor later herstel of handmatige herkoppeling.
- **Verwijderen:** alleen na een gebruikscontrole, waarschuwing en expliciete bevestiging. De UI moet aangeven welke verwijzingen gevonden zijn en welke configuratiebronnen niet volledig gecontroleerd konden worden.
- Overslaan van één functie mag de rest van de apparaatvervanging niet blokkeren.
- De gebruiker moet de volledige vervanging kunnen afronden met een of meer overgeslagen functies.
- Als een functie wordt overgeslagen, wordt nooit automatisch een reservebron geactiveerd.

### E. Verwijderen en gebruikscontrole

- Scan bekende automatiseringen, scripts, scènes, groepen, runtime device-triggers/device-actions, dashboards en andere door SDM ondersteunde configuratiebronnen.
- Rapporteer per gevonden verwijzing het bestand, de locatie/regel of dashboard, en de betreffende SDM-entity_id of SDM-device_id.
- Rapporteer expliciet scanstatus, fouten, dynamische/onoplosbare verwijzingen en niet-ondersteunde opslaglocaties.
- Een onvolledige scan wordt nooit als "niet in gebruik" gepresenteerd.
- Toon een expliciete bevestiging met de strekking: "Ik begrijp dat het verwijderen van deze SDM-entiteit automatiseringen, scripts of dashboards kan breken."
- Zonder deze expliciete bevestiging wordt niets verwijderd.
- De oude fysieke entity en het fysieke apparaat worden niet verwijderd of aangepast.

### F. Transactie en rollback

- Eén volledige apparaatvervanging is één transactie met één transaction_id.
- Preview en apply gebruiken dezelfde migration_lock zodat migratie, negeren/herstellen en een tweede vervanging niet gelijktijdig dezelfde configuratie kunnen wijzigen.
- Apply herhaalt alle controles onder de lock; verouderde voorstellen worden afgewezen.
- Leg vóór wijzigingen de volledige relevante SDM-subentrydata, entity-registrygegevens, entity_id, unique_id, device-koppeling, gebruikersmetadata en verwijzingsbestanden vast.
- Schrijf pas een geslaagde transactiegeschiedenis nadat alle onderdelen zijn bijgewerkt.
- Bij een fout tijdens apply worden alle al uitgevoerde wijzigingen in omgekeerde volgorde teruggedraaid. Als herstel faalt, rapporteert SDM een kritieke fout en bewaart het herstelmateriaal.
- Rollback herstelt de volledige transactie, niet slechts één capability. Controleer transaction completeness, volgordeconflicten, gewijzigde configuratie na de transactie en beschikbaarheid van de oude bron vóór de eerste wijziging.
- Rollback mag nooit stilzwijgend een ontbrekende of onbeschikbare oude bron activeren.
- Verwijderde entity-registry-items kunnen alleen als "rollback ondersteund" worden aangeboden als de gebruikte Home Assistant registry-API aantoonbaar alle relevante metadata kan herstellen. Anders blijft de functie behouden/gesuspendeerd de veilige keuze en wordt verwijderen als niet-reversibel gemarkeerd.
- Bewaar herstelgegevens ook wanneer rollback niet automatisch kan worden uitgevoerd.

## Implementatie-aandachtspunten

- De volledige vervangingspreview krijgt een SHA-256-token dat de huidige parent, oude fysieke apparaatidentiteit, capability-bronnen, suspensiestatussen, signatures en kandidaatset bindt. Apply moet dit token opnieuw valideren zodat een verouderde wizard nooit stilzwijgend op een gewijzigde broninventaris toepast.
- Blueprint-scans moeten naast de scanstatus ook parse-/leesfouten en dynamische of templatevelden als dekkingsgaten rapporteren. Een gevonden blueprintbestand is niet hetzelfde als een actieve blueprint-instantie.
- Wanneer capabilities worden overgeslagen, vraagt de wizard afzonderlijk of de bestaande SDM-entiteiten behouden en opgeschort moeten worden. Zonder die expliciete keuze wordt de vervanging niet uitgevoerd; verwijderen blijft geblokkeerd zolang herstel niet bewezen is.
- De verwijderingsworkflow blijft expliciet onomkeerbaar. De opgeslagen snapshot is herstelmateriaal voor handmatige interventie, geen automatisch herstelmechanisme.

## Niet-doelen / veiligheidsgrenzen

- SDM verwijdert geen fysieke apparaten of fysieke entities.
- SDM activeert nooit automatisch een tweede bron als fallback.
- Geen automatische toevoeging van extra capabilities.
- Geen cross-domain servicevertaling op basis van alleen gelijkende namen of attributen.
- Volledige apparaatvervanging van logische Zigbee-knop/event-capabilities wordt geblokkeerd zolang er geen expliciete, geteste device-identity- en event-action-mapping bestaat. Gebruik hiervoor voorlopig de bestaande knopconfiguratie; SDM mag geen onzekere kandidaat kiezen.
- Geen automatische wijziging van YAML-automatiseringen of dashboards tijdens apparaatvervanging, tenzij dit later als afzonderlijke, vooraf getoonde en herstelbare migratiestap wordt ontworpen.
- Geen live Home Assistant-test zonder afzonderlijke, uitdrukkelijke toestemming.

## Implementatievolgorde

1. Inventarisatie en transactionele API voor volledige apparaatvervanging.
2. Handmatige functietoewijzing met strikte compatibiliteitsvalidatie.
3. Functies afzonderlijk overslaan/behouden/verwijderen.
4. Registry-snapshot en herstelbaarheid van verwijderde entiteiten aantonen.
5. Gebruiksscan en expliciete bevestigingsstap.
6. Frontend-wizard met duidelijke preview, ontbrekende functies, extra functies en eindoverzicht.
7. Rollback over alle capabilities en foutbestendige herstelpaden.
8. Geïsoleerde tests op ondersteunde HA-versies en regressietests voor bestaande vervanging, migratie en herstel.

## Acceptatie- en regressietestmatrix

| ID | Scenario | Verwacht resultaat |
|---|---|---|
| WR-001 | Vervanging met één capability | Bron wijzigt; SDM entity_id en unique_id blijven gelijk |
| WR-002 | Vervanging met meerdere capabilities | Alle gekozen functies worden in één transactie bijgewerkt |
| WR-003 | Handmatige toewijzing | Alleen geselecteerde, compatibele entity wordt gekoppeld |
| WR-004 | Dubbele toewijzing van één fysieke entity | Apply wordt geblokkeerd zonder wijzigingen |
| WR-005 | Onverenigbaar domain/device_class/unit | Kandidaat wordt geweigerd, ook handmatig |
| WR-006 | Extra functies op nieuwe hardware | Alleen informatief getoond; geen SDM-entiteiten aangemaakt |
| WR-007 | Eén ontbrekende functie behouden | Functie blijft bestaan en wordt gesuspendeerd |
| WR-008 | Meerdere ontbrekende functies gedeeltelijk overslaan | Overige toegewezen functies kunnen veilig vervangen worden |
| WR-009 | Ontbrekende functie verwijderen zonder bevestiging | Geen wijzigingen |
| WR-010 | Verwijderen met bekende YAML/dashboard-verwijzingen | Exacte verwijzingen en waarschuwing getoond |
| WR-011 | Gebruiksscan gedeeltelijk mislukt | Scan wordt als onvolledig gemarkeerd; geen "niet in gebruik"-claim |
| WR-012 | Oude fysieke bron | Blijft ongewijzigd in HA registry en integratie |
| WR-013 | Fout bij update van middelste capability | Alle eerder bijgewerkte capabilities worden hersteld |
| WR-014 | Volledige rollback na succesvolle vervanging | Alle capabilities keren gezamenlijk terug |
| WR-015 | Oude bron ontbreekt bij rollback | Rollback vooraf geweigerd; geen gedeeltelijke wijziging |
| WR-016 | Configuratie sinds vervanging gewijzigd | Rollback-conflict; niets overschrijven |
| WR-017 | Gelijktijdige migratie/vervanging | Lock serialiseert; stale preview wordt afgewezen |
| WR-018 | Reload/restart na vervanging | Transactiegeschiedenis blijft beschikbaar en consistent |
| WR-019 | Fout tijdens registry-herstel | Herstelmateriaal blijft behouden; kritieke fout zichtbaar |
| WR-020 | Bestaande source-replacement-regressies | Alle huidige tests blijven slagen |
| WR-021 | Bestaande device_id rollback-regressies | Geen regressie in herstel- en migratiefuncties |
| WR-022 | HA 2026.9.2 en 2026.11.1 | Python-tests en Hassfest slagen |
| WR-023 | Schaaltest | Geen onnodige full-registry scans per capability; performance blijft binnen afgesproken grenzen |
| WR-024 | Verwijderen logisch apparaat zonder gevonden verwijzingen | Preview meldt scanbeperkingen; expliciete onomkeerbare bevestiging vereist indien herstel niet bewezen is |
| WR-025 | Verwijderen logisch apparaat met gevonden verwijzingen, standaardkeuze | Verwijderen geblokkeerd; verwijzingen exact getoond |
| WR-026 | Geforceerd verwijderen ondanks gevonden verwijzingen | Alleen na expliciete waarschuwing en bevestiging; verwijzingen blijven ongewijzigd |
| WR-027 | Onvolledige gebruiksscan | Status blijft onvolledig; nooit als ongebruikt rapporteren |
| WR-028 | Verwijderen van multi-capability parent | Alle bijbehorende SDM-subentries en logical registry rows worden als één operatie behandeld; fysieke entiteiten blijven bestaan |
| WR-029 | Verwijderen mislukt tijdens uitvoering | Geen gedeeltelijke verwijdering; of herstelmateriaal en kritieke status worden bewaard als volledige rollback aantoonbaar niet mogelijk is |

## Testbeleid en vrijgave

- Alle tests draaien eerst geïsoleerd; geen wijziging aan live HA.
- Gebruik bestaande self-hosted runner waar mogelijk.
- Test op HA 2026.9.2 en 2026.11.1, inclusief Python-, JavaScript-, Hassfest- en relevante schaal/regressietests.
- Geen merge naar develop of main zonder expliciete goedkeuring.
- Praktijktest op de echte installatie is een aparte fase en vereist vooraf uitdrukkelijke toestemming.
