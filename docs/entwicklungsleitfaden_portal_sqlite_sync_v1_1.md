# Entwicklungsleitfaden: EU Funding & Tenders Portal → SQLite → Excel / Microsoft Lists

Version 1.1 – mit konkreten URL-Schemata, Export-Endpunkten und Erkenntnissen zur Authentifizierung.

Klarstellungen aus der Offline-MVP-Implementierung: versionierte Alembic-Migrationen,
all-or-nothing-Batchvalidierung und profilbezogene Excel-Delta-Baselines.

## 1. Ziel und Datenschutzabgrenzung

Eine Python-Anwendung soll organisationsweite Proposals und Projekte teilautomatisiert abrufen, in getrennten Tabellen einer gemeinsamen SQLite-Datenbank speichern und mit bestehenden Datensätzen abgleichen. Nur fachliche Änderungen führen zu neuen Fachversionen. Excel-Ausgaben und spätere Microsoft-Lists-Synchronisierungen werden über eigenständige Adapter angebunden.

Dieser Leitfaden übernimmt technische Erkenntnisse aus der bereits besprochenen Browseranalyse. Die HAR-Datei wird hierfür nicht erneut ausgewertet. Nicht übernommen werden konkrete Organisationskennungen, Tokens, Assertions, Cookies, Kontaktdaten oder fachliche Datensätze.

### Verwendbare technische Erkenntnisse

- API-Host und Basispfad.
- URL-Schemata der organisationsweiten Listen und Exporte.
- HTTP-Methode und beobachtetes Antwortformat.
- JSON-Hüllstrukturen und bekannte Feldnamen.
- Namen der Authentifizierungsheader, Token-Endpunkt und beobachtete Token-Metadaten.

### Nicht als gesichert anzunehmen

- Eine offizielle Zusicherung der Schnittstellenstabilität.
- Ein dauerhaft unbeaufsichtigter EU-Login-Zugriff.
- Die Wiederverwendbarkeit eines Tokens oder Headers außerhalb seines ursprünglichen Kontexts.
- Dass die exportierten Listen ausschließlich laufende Vorgänge enthalten.
- Dass alle Datenfelder in jedem Vorgang vorhanden oder befüllt sind.

## 2. Technische Schnittstellenspezifikation

### 2.1 Portal-Einstieg

```text
https://ec.europa.eu/info/funding-tenders/opportunities/portal/screen/myarea/organisations
```

Dieser Einstieg gehört zur Weboberfläche. Er liefert nicht selbst den hier benötigten organisationsweiten JSON-Export. Die Anwendung muss die konfigurierte Organisation auswählen und mit den organisationsweiten Ansichten arbeiten, nicht versehentlich mit den persönlichen Proposal-/Projektlisten des angemeldeten Nutzers.

### 2.2 API-Basis und Platzhalter

```text
API_ORIGIN = https://api.tech.ec.europa.eu
API_BASE   = https://api.tech.ec.europa.eu/sediaods/production/api/V1
```

`{organisation_id}` ist durch die berechtigte Organisationskennung/PIC zu ersetzen. Der konkrete Wert wird lokal konfiguriert und nicht im Quellcode, in Beispieldateien oder im öffentlichen Repository hinterlegt.

Die Groß-/Kleinschreibung von `V1` sowie die beobachteten Pfade zunächst unverändert übernehmen.

### 2.3 Listen- und Export-Endpunkte

| Zweck | Methode | URL-Schema |
|---|---|---|
| Proposal-Liste | GET | `{API_BASE}/organisations/{organisation_id}/proposals` |
| Proposal-Export | GET | `{API_BASE}/organisations/{organisation_id}/proposals/export` |
| Projektliste | GET | `{API_BASE}/organisations/{organisation_id}/projects` |
| Projekt-Export | GET | `{API_BASE}/organisations/{organisation_id}/projects/export/` |

Vollständige Export-URL-Vorlagen:

```text
https://api.tech.ec.europa.eu/sediaods/production/api/V1/organisations/{organisation_id}/proposals/export
https://api.tech.ec.europa.eu/sediaods/production/api/V1/organisations/{organisation_id}/projects/export/
```

Der abschließende Schrägstrich beim Projekt-Export entspricht dem beobachteten Aufruf. Nicht ungeprüft entfernen oder auf alle anderen Endpunkte übertragen.

### 2.4 Beobachtetes Antwortverhalten

- Die besprochenen erfolgreichen Datenabrufe verwendeten HTTP `GET` und antworteten mit HTTP `200` und JSON.
- Bei den Export-Requests wurden keine Query-Parameter zur Seitennummer oder Seitengröße beobachtet.
- Die Antworten enthielten bereits die vollständigen Datensätze der jeweils aufgezeichneten Liste. Das ist keine Garantie für alle anderen Berechtigungskontexte oder künftige API-Versionen.
- Die Exportantworten waren umfangreicher als die normalen Listenantworten. Für den Import sind daher ausdrücklich die `/export`-Endpunkte zu verwenden.
- Ein separater XLSX-Serverabruf wurde in der bereits besprochenen Analyse nicht nachgewiesen. Die lokale Erzeugung von Excel aus JSON bleibt der geplante Weg.

### 2.5 JSON-Strukturen

Proposals:

```json
{
  "proposalList": {
    "odsOrganisationProposal": []
  }
}
```

Projects:

```json
{
  "projectList": {
    "odsUserProject": []
  }
}
```

Extraktion:

```python
proposals = payload["proposalList"]["odsOrganisationProposal"]
projects = payload["projectList"]["odsUserProject"]
```

Fehlende Hüllstrukturen dürfen nicht durch einen pauschalen Fallback auf `[]` verborgen werden. Ein Schemafehler ist kein erfolgreicher Leerbestand. Prüfen, dass der extrahierte Wert tatsächlich eine Liste von Objekten ist.

### 2.6 Bekannte Feldnamen als Ausgangspunkt

Gemeinsame bzw. wiederkehrende Felder umfassen beispielsweise:

```text
internalId, number, businessIdentifier, acronym, title,
status, phase, program, fundingScheme, call, topic,
requestedEcContribution, totalCost
```

Für Proposal-Exporte wurden außerdem unter anderem beobachtet:

```text
submissionDate, callClosureDate, duration,
numberOfPartners, proposalPartnerList
```

Für Projekt-Exporte wurden außerdem unter anderem beobachtet:

```text
startDate, endDate, effectiveClosureDate, duration,
partners, summary, keywords, freeKeywords,
activityCodes, projectTags
```

Dies ist keine vollständige oder garantierte API-Schemadefinition. Felder müssen optional und strukturell validiert werden. Insbesondere Partnerstrukturen und die Bedeutung konsortialer gegenüber organisationsbezogenen Finanzwerten vor produktiver Zuordnung klären.

## 3. Authentifizierung: Erkenntnisse und Grenzen

### 3.1 Datenrequests

In den besprochenen Requests wurde folgender Header verwendet:

```http
Authorization-Propagation: <sensitive-runtime-value>
```

Kein `Bearer`-Präfix ergänzen, nur weil es bei anderen APIs üblich ist. Der Wert muss aus dem aktuellen, regulär autorisierten Portalablauf stammen. Ein manueller Replay außerhalb dieses Ablaufs ist noch nicht verifiziert.

Weitere beobachtete Request-Header waren unter anderem:

```http
Accept: application/json
Accept-Language: en
X-Requested-With: XMLHttpRequest
```

Die Beobachtung beweist nicht, dass jeder Header erforderlich ist oder diese Auswahl allein ausreicht. Browserheader wie `Host`, `Connection` oder `sec-ch-ua` nicht wahllos in einen Python-Client kopieren.

### 3.2 Token-Endpunkt

```http
POST https://ecas.ec.europa.eu/cas/oauth2/token
```

Beobachtete Parameternamen:

```text
grant_type
scope
assertion
audience
client_id
```

Beobachteter Grant-Typ:

```text
urn:ietf:params:oauth:grant-type:jwt-bearer
```

Beobachtete Token-Antwortfelder:

```text
access_token
issued_token_type
token_type
expires_in
```

Die bereits besprochenen Antworten enthielten `token_type = pop` und `expires_in = 300`. Diese fünf Minuten betreffen den ausgegebenen Token, nicht automatisch die gesamte Portalsitzung. Laufzeiten nie fest im Client voraussetzen, sondern aktuelle Antworten berücksichtigen.

Die Parameterwerte von `assertion`, `audience` und `client_id` werden hier bewusst nicht übernommen. Insbesondere für `assertion` ist kein eigenständiger Erzeugungsmechanismus verifiziert. Aus der beobachteten Tokenanfrage lässt sich deshalb noch keine funktionsfähige autonome Anmeldung ableiten.

### 3.3 Konsequenz für die Implementierung

MVP: Der Browser übernimmt reguläre Anmeldung und Tokenverarbeitung. Das Skript wartet auf die Exportantworten und verarbeitet deren JSON-Inhalt. Es muss dafür keine Tokens extrahieren, speichern oder nachbauen.

Optional später: direkter HTTP-Adapter mit aktuellem autorisiertem Sitzungskontext. Erst entwickeln, wenn Replay, mögliche Bindungen und Erneuerung praktisch verifiziert sind. Alte HAR-Token niemals als Konfiguration verwenden.

## 4. Konfiguration und Projektgerüst

### Beispielkonfiguration

```toml
[portal]
organisation_id = "<ORGANISATION_ID>"
portal_url = "https://ec.europa.eu/info/funding-tenders/opportunities/portal/screen/myarea/organisations"
api_base = "https://api.tech.ec.europa.eu/sediaods/production/api/V1"

[portal.paths]
proposal_list = "/organisations/{organisation_id}/proposals"
proposal_export = "/organisations/{organisation_id}/proposals/export"
project_list = "/organisations/{organisation_id}/projects"
project_export = "/organisations/{organisation_id}/projects/export/"

[response_roots]
proposals = ["proposalList", "odsOrganisationProposal"]
projects = ["projectList", "odsUserProject"]

[database]
path = "runtime/database/portal.sqlite3"

[acquisition]
mode = "browser"
browser_profile = "runtime/browser_profile"
timeout_seconds = 120

[import]
allow_physical_deletes = false
retain_raw_exports = false
```

Die Beispielkonfiguration wird versioniert; produktive Werte bleiben in lokaler Konfiguration. Authentifizierungsgeheimnisse gehören grundsätzlich nicht in diese Datei.

### Stack

- `playwright`: Browsersteuerung und Exportantworten.
- `pydantic`: Konfiguration und Validierung.
- `sqlalchemy` und `alembic`: Datenzugriff und Migrationen.
- `typer`: Kommandozeile.
- `openpyxl`: Excel; `pandas` optional.
- Später `httpx` und `msal` für HTTP-/Graph-Integration.
- `pytest` und `ruff`: Tests und Qualitätsprüfungen.

```text
src/portal_sync/
├── acquisition/       # browser, json_file, später direct_http
├── domain/            # Modelle, Identität, Normalisierung, Hashing
├── persistence/       # Tabellen, Repositories, Migrationen
├── services/          # Import, Delta, Export, Synchronisierung
├── adapters/          # Excel und Microsoft Lists
├── config.py
└── cli.py
```

Synthetische Fixtures in `tests/fixtures/`. Datenbank, Browserprofil, Rohdaten, Logs, Exporte und Backups unter einem geschützten, aus Git ausgeschlossenen Laufzeitverzeichnis.

## 5. Schritt 1 – SQLite-Datenmodell erstellen

Eine gemeinsame Datenbank mit getrennten Fachtabellen `proposals` und `projects` verwenden. Gemeinsame Hilfstabellen erleichtern konsistente Importe und spätere Synchronisierung.

### Kernfelder je Fachtabelle

```text
id                      stabile lokale UUID
organisation_key        Organisationskontext
source_key              validierte stabile Quellidentität
source_number           sichtbare Nummer als Text
acronym, title
status_code, program_code, call_identifier
start_date, end_date     soweit verfügbar
source_hash
normalizer_version
source_payload_json     optionaler aktueller fachlicher Payload
first_imported_at
source_changed_at       lokal erkannte fachliche Änderung
record_version
```

Eindeutiger Schlüssel: `(organisation_key, source_key)` je Entitätstyp. Die Felder `internalId`, `number` und `businessIdentifier` sind Kandidaten, keine ungeprüft garantierten Identitäten. Vor produktivem Import Stabilität, Eindeutigkeit und fachliche Bedeutung prüfen. Akronym, Titel oder E-Mail sind keine geeigneten Standardschlüssel.

### Zusatztabellen

- Getrennte Proposal-/Projektpartnertabellen.
- Getrennte Annotationstabellen für interne Ergänzungen.
- `proposal_project_links` für geprüfte Beziehungen zwischen Antrag und Projekt.
- `import_runs`, `import_batches`, `staging_records`.
- `export_runs` für erfolgreiche Ausgabeläufe und `excel_export_states` für die
  letzte bestätigte, profilspezifische Excel-Darstellung je Entität.
- `record_observations`, `record_presence` für Sichtbarkeit ohne neue Fachversion.
- `change_events` für nachvollziehbare Änderungen.
- `sync_targets`, `sync_links`, `sync_cursors`, `sync_outbox`, `sync_conflicts`.

Bei Beziehungen entweder typisierte Fremdschlüssel oder eine gemeinsame Entitätsregistrierung verwenden; keine ungesicherten polymorphen Referenzen.

IDs als Text, Zeitpunkte in UTC, Geldwerte als skalierte Ganzzahl oder Dezimaltext plus Währung. Nullbetrag, fehlendes Feld, `null` und Leerstring nicht pauschal gleichsetzen. Fremdschlüssel je Verbindung aktivieren. SQLite lokal betreiben; WAL nicht auf einem gemeinsam genutzten Netzwerkdateisystem einsetzen.

Abnahme: Alembic-Migrationen auf leerer und bestehender Testdatenbank, Eindeutigkeitsprüfung und getestete Wiederherstellung eines Backups. Das ursprüngliche `create_all`-Schema wird nur bei vollständiger Übereinstimmung mit dem bekannten Baseline-Schema auf die Basisrevision gestempelt und anschließend migriert. Unbekannte nichtleere Schemas werden nicht implizit gestempelt. `create_all` ist kein Ersatz für spätere Schema-Upgrades.

## 6. Schritt 2 – Offline-Import mit synthetischen Daten

```text
JSON lesen → Hüllstruktur prüfen → Identitäten prüfen
→ normalisieren → Staging → Plausibilität → Änderungsplan
→ Dry-run oder atomare Übernahme
```

Pflichtprüfungen:

1. Passende JSON-Wurzel gemäß Abschnitt 2.5.
2. Nichtleere, eindeutige Quellidentitäten. Eine fehlende oder doppelte Identität verwirft den gesamten Entitätsbatch vor dem Commit; auch andere valide Zeilen dieses Batches werden nicht übernommen.
3. Keine still verworfenen Datensätze.
4. Unerwartet leere oder stark verkürzte Exporte blockieren bzw. zur Prüfung zurückstellen.
5. Vergleichbare Abrufumfänge festhalten: Organisation, Entitätstyp, Filter und bekannte Berechtigungsbedingungen.
6. Unbekannte Felder im Laufbericht melden und bei aktivierter Payload-Speicherung erhalten; Pflichtstrukturänderungen blockieren. Partnerlisten müssen Listen von Objekten sein und werden gemeinsam mit ihrem Fachdatensatz atomar aktualisiert.

Abnahme: Offline-Import funktioniert ohne Portalzugriff. Dry-run verändert keine fachlichen Bestandsdaten und erzeugt keine ausgehenden Aufträge.

## 7. Schritt 3 – Delta-Engine implementieren

### Vollabruf ist nicht Vollüberschreibung

Bis eine serverseitige Änderungsabfrage verifiziert ist, wird der vollständige Export abgerufen. Lokal werden nur neue oder fachlich veränderte Datensätze geschrieben. Technische Beobachtungen dürfen separat fortgeschrieben werden.

### Normalisierung und Hash

- Festgelegte fachliche Felder vergleichen.
- Abrufzeit, UI-Aktionen und Sitzungselemente ausschließen. In Live-Exporten beobachtet: das Top-Level-Feld `actions` (UI-Zustand) wird ab `canonical-v2` nicht gehasht. Weitere unbekannte Felder werden gehasht, bis ihre Flüchtigkeit anhand realer Wiederholungsläufe belegt ist.
- Objekt-Schlüssel deterministisch sortieren.
- Listen nur dann sortieren, wenn sie fachlich ungeordnet sind; stabile Partnerschlüssel verwenden.
- Datum und Dezimaldarstellung vereinheitlichen.
- Freitext nicht aggressiv umschreiben.
- Kanonisches JSON mit SHA-256 hashen.
- Normalisiererversion speichern; Regeländerungen kontrolliert migrieren.

| Vergleich | Aktion |
|---|---|
| Neue Identität | Einfügen, Version 1, Änderungsereignis |
| Identischer Quellhash | Keine neue Fachversion, kein fachliches UPDATE |
| Veränderter Quellhash | Betroffene Daten aktualisieren, Version erhöhen |
| Nicht mehr vorhanden | Nicht löschen; Sichtbarkeit gesondert bewerten |
| Doppelte/unklare Identität | Blockieren und klären |

Bedingtes UPSERT verwenden, nicht pauschal `INSERT OR REPLACE`. Pro Entitätstyp Fachänderungen, Partnerdaten, Ereignisse und Outbox-Aufträge in einer gemeinsamen Transaktion übernehmen.

Ein erfolgreicher Proposal-Import und fehlgeschlagener Projektimport ergeben `partial_success`; kein halber Projektimport. Fehlende Datensätze können auf Rechte, Filter oder unvollständige Quellen zurückgehen. Keine automatische Löschweitergabe im MVP.

Abnahme: Identischer zweiter Import erzeugt null fachliche Updates, neue Fachversionen oder ausgehende Aufträge. Interne Ergänzungen bleiben unverändert.

## 8. Schritt 4 – Browserabruf mit konkreten Endpunkt-Matches

### Ablauf

1. Geschütztes Browserprofil öffnen.
2. Reguläre EU-Anmeldung durchführen lassen, falls erforderlich.
3. Organisationsansicht öffnen und konfigurierte Organisation sicher auswählen.
4. Exportantwort-Listener vor der Exportaktion registrieren.
5. Für Proposals exakt den Proposal-Export matchen, nicht die normale Liste.
6. Status und JSON prüfen und an die Offline-Importpipeline übergeben.
7. Projekt-Export separat behandeln.
8. Bereinigten Laufbericht ausgeben.

### Schematisches Playwright-Muster

```python
from urllib.parse import urlsplit


def matches_export(response, expected_url):
    actual = urlsplit(response.url)
    expected = urlsplit(expected_url)
    return (
        response.request.method == "GET"
        and actual.scheme == expected.scheme
        and actual.netloc == expected.netloc
        and actual.path == expected.path
        and actual.query == expected.query
    )


async def capture_export(page, expected_url, trigger_export):
    async with page.expect_response(
        lambda response: matches_export(response, expected_url),
        timeout=120_000,
    ) as pending:
        await trigger_export()

    response = await pending.value
    if response.status != 200:
        raise RuntimeError(f"Export failed: HTTP {response.status}")

    content_type = response.headers.get("content-type", "").lower()
    if "application/json" not in content_type:
        raise RuntimeError("Unexpected export response type")

    return await response.json()
```

Dieses Muster ist keine vollständige Portalautomatisierung. `trigger_export` enthält die noch zu implementierende und zu testende UI-Navigation. Der Browser erledigt Authentifizierung und Tokenbeschaffung. Erforderlichenfalls Sitzungsfehler außerhalb dieser Funktion in aussagekräftige Fehlerklassen übersetzen. Falls erfolgreiche Antworten künftig ein anderes JSON-Medienformat verwenden, die Regel explizit testen und anpassen, nicht still umgehen.

### Fehlerklassen

- `AUTH_REQUIRED`: keine gültige Sitzung; interaktive Anmeldung.
- `ACCESS_DENIED`: fehlende Rechte; kein endloses Retry.
- `SOURCE_SCHEMA_CHANGED`: unerwartete Struktur.
- `SOURCE_INCOMPLETE`: Plausibilität unklar.
- `SOURCE_UNAVAILABLE`: begrenzte Wiederholungen mit Backoff.

Keine Secrets in Logs, Screenshots oder automatische Browsertraces schreiben. Der persistierte Browserzustand ist selbst schützenswert.

Abnahme: Beide Exportantworten lassen sich nach regulärer Anmeldung ohne manuelle Dateiablage übernehmen. Eine Loginseite oder ein fehlgeschlagener Export verändert keinen Bestand.

## 9. Schritt 5 – Bestehende Datensätze anbinden

1. Bestehende Datenbank sichern und per Migration weiterführen, sofern kompatibel.
2. Für Excel-/Listenaltbestände einen separaten Bootstrap-Importer verwenden.
3. Feldmapping, Herkunft und Feldhoheit dokumentieren.
4. Exakte verlässliche IDs abgleichen; keine automatische unscharfe Zuordnung nach Titel.
5. Dubletten und Mehrdeutigkeiten in einen Reviewbericht schreiben.
6. Interne Werte in Annotationen übernehmen.
7. Vorhandene externe Item-IDs in Zielzuordnungen hinterlegen.
8. Erste Portal-Baseline kontrolliert freigeben.

Ein unvollständiger Altbestand ist kein Löschbeleg. Wiederholter Bootstrap darf keine Dubletten erzeugen.

## 10. Schritt 6 – Excel-Adapter

Zunächst einseitige Ausgabe implementieren:

- Vollständige Snapshots und Delta-Exporte.
- Getrennte Dateien oder Blätter für Proposals und Projekte.
- Konfigurierbare Spalten, Mapping, Filter und Datenformate.
- Stabile lokale ID und optionale Basisversion für spätere Rückimporte.
- Regeln für „laufend“ ausdrücklich definieren, nicht aus Exportanzahl oder UI-Ansicht ableiten.
- Temporär schreiben, Datei schließen/prüfen und anschließend am Ziel ersetzen.
- IDs als Text und potenziell als Formeln interpretierbare Nutzwerte ausdrücklich als Text ausgeben.
- Gesperrte Dateien kontrolliert behandeln.

Zielhash je Exportprofil nur über die dort tatsächlich exportierten Felder (einschließlich der ausgegebenen Datensatzversion) bilden. Für Delta-Ausgaben ist zunächst ein erfolgreicher Snapshot desselben Profils und Organisationskontexts erforderlich. `excel_export_states` speichert Zielhash und bestätigte Version je Entität. Delta-Ausgabe enthält den jüngsten Zustand jeder seit dem letzten erfolgreichen Export abweichenden Entität, nicht zwingend jedes Zwischenereignis. Ein `Changes`-Blatt listet die Versionsereignisse der tatsächlich ausgegebenen Entitäten seit ihrer letzten bestätigten Version.

Die Zieldatei wird atomar ersetzt, bevor Exportlauf und Entitätszustände in SQLite bestätigt werden. Datei und Datenbank können keine gemeinsame Transaktion bilden: Bei einem Abbruch dazwischen wiederholt der nächste Lauf die Ausgabe kontrolliert, statt eine Änderung zu überspringen. Unbekannte Exportprofile sind ein Konfigurationsfehler und fallen nicht still auf ein Standardmapping zurück.

Späterer Rückimport: ausschließlich freigegebene interne Felder, stabile ID und Basisversion. Konflikte melden. Entfernte Excel-Zeilen bedeuten keine Löschung; Portalwerte werden nicht aus Excel überschrieben.

## 11. Schritt 7 – Microsoft Lists vorbereiten

### Voraussetzungen

Mit IT klären: App-Registrierung, Anmeldemodus, erforderliche minimale Graph-Rechte und zulässiger Betriebsort. Delegierten interaktiven Zugriff und späteren App-Zugriff getrennt bewerten. Site-ID, List-ID, interne Spaltennamen und Feldtypen konfigurieren.

### Feldhoheit

| Feldgruppe | Standardfluss |
|---|---|
| Portalstammdaten | Portal → SQLite → Lists |
| Interne Notizen/Zuständigkeiten | Lists → lokale Annotationen, sofern freigegeben |
| Berechnete Felder | lokal berechnen |
| Unklare gemeinsame Felder | zunächst schreibgeschützt oder Konfliktprüfung |

### Outbox und Wiederholbarkeit

1. Fachänderung und ausgehenden Auftrag zusammen committen.
2. Separater Worker bildet aktuellen Zielpayload.
3. Zielhash mit zuletzt bestätigtem Stand vergleichen.
4. Nur verwaltete Felder schreiben.
5. Externe Item-ID, bestätigte Version, Zielhash und gegebenenfalls ETag speichern.
6. Erst danach Auftrag abschließen.
7. Fehler begrenzt mit Backoff wiederholen.

Graph-Schreibvorgang und SQLite-Commit sind keine gemeinsame Transaktion. Nach einem Timeout kann eine entfernte Anlage schon erfolgreich sein. Vor erneutem Anlegen anhand einer stabilen lokalen ID auf Existenz prüfen; lokale Eindeutigkeit allein verhindert keine entfernten Dubletten.

### Rückkanal

Für spätere eingehende Liständerungen Graph-Delta-Abfragen vorsehen. Alle `nextLink`-Seiten verarbeiten und den neuen `deltaLink` erst nach dauerhaft erfolgreicher Verarbeitung sichern. Der Delta-Feed ist kein vollständiges Änderungsjournal; wiederholte Einträge anhand ihres letzten Auftretens verarbeiten.

Gemeinsame Felder benötigen einen Drei-Wege-Vergleich aus letztem Basiswert, lokalem Stand und Zielstand. Bedingte Updates/ETags soweit von der konkreten Schreiboperation unterstützt nutzen und testen. Konflikte speichern, nicht per pauschalem „letzter Schreibzugriff gewinnt“ überschreiben. Keine automatische Löschweitergabe im MVP.

## 12. Schritt 8 – Betrieb und CLI

Geplante Befehle:

```bash
portal-sync doctor
portal-sync db upgrade
portal-sync auth login
portal-sync fetch --entity all --dry-run
portal-sync fetch --entity all
portal-sync import-json --entity proposals --file synthetic.json --dry-run
portal-sync changes --run <run-id>
portal-sync export excel --profile standard
portal-sync sync lists --target research --dry-run
portal-sync sync lists --target research --apply
portal-sync backup
```

`--dry-run`: keine fachlichen Änderungen, keine externen Schreibzugriffe und kein Fortschreiben produktiver Sync-Cursor. Geschützte temporäre Dateien und ausdrücklich gekennzeichnete technische Berichte sind zulässig.

Pro Laufteil erfassen: empfangen, valide, neu, verändert, unverändert, nicht gesehen, blockiert, fehlerhaft. Dazu Laufzeit und Schema-/Normalisiererversion.

Nur ein schreibender Importprozess je Datenbank. Datenbank lokal betreiben, konsistente Backups erstellen und Wiederherstellung testen. Eine geöffnete SQLite-Datei nicht per OneDrive-/SharePoint-Dateisync als gemeinsame Live-Datenbank verwenden.

Zunächst manuell gestartete Läufe; später zeitgesteuerte Versuche mit aktueller Sitzung. Bei fehlender Anmeldung stoppen und benachrichtigen. Aufbewahrung und Zugriff für Rohdaten, Datenbank, Historie, Kontaktdaten, Exporte und Backups festlegen. Rohdatenarchivierung standardmäßig abschaltbar halten.

## 13. Testmatrix

| Test | Erwartung |
|---|---|
| Identische Datei zweimal | Keine zweite Fachänderung |
| Andere JSON-Schlüsselreihenfolge | Keine Änderung |
| Fachlich ungeordnete Partner umsortiert | Keine Änderung |
| Ein Fachfeld verändert | Genau eine neue Entitätsversion |
| Interne Annotation vorhanden | Bleibt erhalten |
| Fehlende Wurzelstruktur | Schemafehler statt Leerimport |
| Doppelte/fehlende Identität | Kein fehlerhafter Commit |
| Leerer/stark verkürzter Export | Quarantäne statt Massenlöschung |
| Reguläre Liste statt Export empfangen | Nicht als Export akzeptieren |
| Falsche Organisation/ähnlicher Pfad | Response-Matcher lehnt ab |
| Loginseite/HTTP-Fehler | Keine Bestandsänderung |
| Abbruch vor Commit | Keine halbe Übernahme |
| Abbruch nach Commit | Outbox bleibt erhalten |
| Nur ein Datentyp erfolgreich | Nachvollziehbarer partieller Status |
| Zielanlage erfolgreich, Antwort verloren | Keine Dublette beim Retry |
| Manuelle Zieländerung | Feldhoheit/Konfliktprüfung greift |
| Normalisiererversion geändert | Kontrollierte Migration |
| Backup wiederhergestellt | Integrität und relevante Zähler korrekt |

Automatisierte Tests verwenden synthetische Fixtures, keine HAR-Dateien oder echten Tokens. Live-Tests gesondert freigeben.

## 14. Implementierungsreihenfolge und Definition of Done

1. Konfiguration einschließlich der URL-Vorlagen aus Abschnitt 2.
2. Datenmodell, Alembic-Migrationen, Backup und Restore.
3. Synthetische JSON-Fixtures mit den dokumentierten Hüllstrukturen.
4. Offline-Importer und Delta-Engine mit strenger Batchvalidierung.
5. Excel-Snapshot, profilbezogener Delta-Export und Änderungsbericht.
6. Browserabruf mit exaktem Matching der Export-Endpunkte und live geprüfter UI-Navigation.
7. Sicheres Mapping vorhandener Datensätze.
8. Wiederanlauf, Zeitsteuerung und Fehlerbenachrichtigung.
9. Microsoft Lists: lesend → Dry-run → einseitig schreibend.
10. Optional bidirektionale interne Felder und direkter HTTP-Quelladapter.

MVP ist abgeschlossen, wenn beide Datentypen regulär abrufbar, getrennt speicherbar und idempotent aktualisierbar sind. Identischer Wiederholungsabruf erzeugt keine neue Fachversion. Interne Ergänzungen bleiben erhalten. Fehlerhafte/fehlende Antworten beschädigen keinen Bestand. Excel-Ausgabe, Änderungsbericht und Wiederherstellung sind getestet. Produktive Lists-Schreibzugriffe sind ein späterer Meilenstein.

## 15. Vor Produktivbetrieb zu entscheiden

- Stabile Quellidentität je Entitätstyp.
- Status-/Datumsregeln für „laufend“.
- Fachliche Finanz- und Partnerzuordnungen.
- Herkunft und Feldhoheit bestehender Bestände.
- Konkrete Lists und Excel-Mappings.
- Betriebsort, Anmeldeverantwortung und Zugriffsrechte.
- Aufbewahrungs-, Lösch- und Konfliktregeln.

## Weiterführende technische Dokumentation

- SQLite UPSERT: https://sqlite.org/lang_upsert.html
- SQLite Foreign Keys: https://sqlite.org/foreignkeys.html
- SQLite WAL: https://sqlite.org/wal.html
- Playwright Authentication: https://playwright.dev/python/docs/auth
- Playwright Network: https://playwright.dev/python/docs/network
- Microsoft Graph listItem delta: https://learn.microsoft.com/en-us/graph/api/listitem-delta
