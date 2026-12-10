# Bewaarbeleid voor rollback-herstelbestanden

## Doel

Een gebruiker moet bij iedere rollback kunnen kiezen of de herstelbestanden van die
transactie na een volledig geslaagde rollback nog bewaard moeten blijven. De
standaardbewaartermijn voor bewaarde, afgeronde rollbacktransacties blijft 7 dagen.

De keuze betreft uitsluitend herstelartefacten die nodig zijn om de rollback
opnieuw uit te voeren. De auditregistratie van de migratie en rollback blijft
beschikbaar volgens het normale historiekbeleid.

## Gebruikerskeuze

De rollbackbevestiging toont expliciet:

- **Herstelbestanden 7 dagen bewaren** — behoud de herstelartefacten; de bestaande
  automatische opschoning na 7 dagen blijft van toepassing.
- **Herstelbestanden niet bewaren** — verwijder de herstelartefacten zodra alle
  rollbackonderdelen succesvol zijn hersteld en geverifieerd.

De keuze wordt per transactie opgeslagen en blijft gelden bij hervatten of
opnieuw proberen van een gedeeltelijke rollback. De UI mag niet stilzwijgend
een andere keuze toepassen.

## Veiligheidsregels

1. Verwijder herstelartefacten nooit vóórdat alle rollbackonderdelen succesvol
   zijn hersteld en de eindverificatie is geslaagd.
2. Bij `rollback_pending`, een mislukte component, een onderbroken rollback,
   of een onvolledige verificatie blijven alle nog benodigde herstelartefacten
   behouden, ook wanneer de gebruiker voor niet bewaren koos.
3. Bij hervatten wordt uitsluitend verder gewerkt met de eerder opgeslagen
   keuze; vraag niet opnieuw en verander de keuze niet impliciet.
4. Verwijder alleen artefacten die aantoonbaar exclusief bij de betreffende
   transactie horen. Deelbestanden of snapshots die door andere transacties
   worden gebruikt mogen niet worden verwijderd.
5. Als opschonen faalt na een succesvolle rollback, blijft de rollback zelf
   succesvol, maar krijgt de opruimactie een afzonderlijke zichtbare status en
   foutmelding. Een mislukte opruiming mag niet leiden tot een onjuiste
   rollbackstatus.
6. Bewaar voldoende niet-herstelbare auditmetadata om achteraf te kunnen zien
   wanneer de migratie en rollback plaatsvonden, welke onderdelen hersteld
   werden, en of herstelbestanden werden bewaard of verwijderd.
7. Oude transacties zonder opgeslagen keuze blijven compatibel en volgen het
   veilige bestaande gedrag: herstelbestanden bewaren volgens de 7-dagenregel.

## Historiek en opschoning

- De 7-dagenregel geldt voor herstelbestanden die de gebruiker wil bewaren.
- Herstelbare of onvoltooide transacties worden nooit alleen op basis van hun
  leeftijd verwijderd.
- De opschoning van herstelbestanden staat los van de opschoning van
  auditmetadata.
- De volledige auditregistratie blijft behouden totdat een beheerder een
  volledig geverifieerde rollbackgeschiedenis expliciet verwijdert. De UI toont
  transacties in batches van 100; oudere transacties blijven opvraagbaar.
- Automatische retentie verwijdert uitsluitend herstelback-ups van oude,
  volledig geverifieerde rollbacks. De transactieregel en rollbackresultaten
  blijven bestaan.
- Handmatig verwijderen is alleen toegestaan voor een volledig geverifieerde
  rollback (`rolled_back` met `rollback_verification.success=true`). Een
  migratie die nog kan worden teruggedraaid, of een gedeeltelijke/mislukte
  transactie, mag niet worden verwijderd.
- De opslaginspectie moet bepalen of hersteldata als afzonderlijke bestanden,
  in het transactierecord of op meerdere plaatsen wordt bewaard. Implementatie
  mag pas bestanden verwijderen nadat alle verwijzingen en gedeelde
  afhankelijkheden zijn gecontroleerd.

## Vereiste regressietests

1. Rollback met bewaren: herstelbestanden blijven beschikbaar en worden na
   7 dagen volgens de bestaande cleanup-regel verwijderd.
2. Rollback zonder bewaren: herstelbestanden worden na volledige succesvolle
   rollback verwijderd; auditmetadata blijft aanwezig.
3. Gedeeltelijke rollback zonder bewaren: benodigde herstelbestanden blijven
   behouden en een retry kan de resterende onderdelen herstellen.
4. Onderbroken rollback zonder bewaren: na herstart zijn herstelbestanden en
   opgeslagen keuze aanwezig; hervatten blijft veilig.
5. Cleanup-fout na geslaagde rollback: rollback blijft als geslaagd gemarkeerd,
   cleanup krijgt een afzonderlijke foutstatus en kan opnieuw worden geprobeerd.
6. Twee transacties die gedeelde artefacten of verwijzingen hebben: opruimen
   van de ene transactie beschadigt de andere niet.
7. Oude transacties zonder keuze: standaard bewaren, zonder migratie- of
   rollbackregressie.
8. Veel transacties: historiek blijft bruikbaar en cleanup blijft begrensd in
   tijd en geheugengebruik.

## Implementatievolgorde

1. Traceer alle herstelartefacten, verwijzingen en huidige 7-dagenopruiming.
2. Voeg de per-transactie keuze toe aan rollback preflight, opslag en retry.
3. Voeg veilige cleanup na succesvolle eindverificatie toe.
4. Voeg afzonderlijke cleanup-status en retry toe.
5. Voeg regressietests toe voor alle bovenstaande scenario's.
6. Test de historiek met grote aantallen transacties.
7. Voer pas na groene CI de benodigde praktische Home Assistant-test uit.

Er wordt niets naar `develop` of `main` gemerged en er worden geen live
Home Assistant-wijzigingen uitgevoerd zonder afzonderlijke toestemming.


## SDM-logboek: overzicht en handmatig wissen

Het SDM-logboek is een aparte gebeurtenissenlijst en mag niet worden verward met
de hersteltransacties of de herstelbestanden.

- Automatische begrenzing blijft actief: maximaal 500 recente gebeurtenissen.
- De vaste limiet van 500 recente gebeurtenissen is de automatische
  retentieregel; oudere gebeurtenissen worden bij nieuwe registraties afgevoerd.
  Er is geen afzonderlijke tijdsgebaseerde bewaartermijn.
- De beheerinterface biedt filters op type, ernst, apparaat en datum en toont
  gebeurtenissen in oplopende batches.
- Een beheerder kan met een expliciete bevestiging alle SDM-logboekgebeurtenissen
  wissen, onafhankelijk van de actieve filters.
- Handmatig wissen verwijdert uitsluitend `logbook.events`. Het behoudt
  `active_issues`, migratie- en rollbacktransacties, back-ups, bronvervangings-
  geschiedenis en alle herstelstatussen.
- Na wissen moet de actie na herladen van de integratie en Home Assistant
  persistent blijven.
- Foutmeldingen over een mislukte wisactie mogen niet verdwijnen voordat de
  opslagmutatie bevestigd is.

### Logboekregressies

1. Handmatig wissen verwijdert gebeurtenissen maar behoudt actieve diagnoses.
2. Handmatig wissen laat alle migratie- en rollbacktransacties en back-ups intact.
3. De wisactie vereist expliciete bevestiging en kan niet via een ontbrekende
   of valse bevestigingsparameter worden uitgevoerd.
4. De lijst blijft begrensd tot maximaal 500 recente gebeurtenissen.
5. Filters, datumbereik en laden in batches blijven werken na wissen en na
   herladen van de integratie.
6. Een mislukte opslagactie meldt een fout en laat de bestaande gebeurtenissen
   intact.
