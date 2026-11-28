# ShiftLogic v0.4 – Stammdatenverwaltung

## Neues in dieser Version

Unter **Verwaltung** können lokale Benutzer der Demo vier Datentypen anlegen,
bearbeiten, archivieren und wiederherstellen:

1. **Mitarbeitende:** Name, Qualifikationen, Stundenlimit (0,5-h-Schritte, 0,5–80 h).
2. **Qualifikationen:** Neue Rollen einrichten und umbenennen. Umbenennen aktualisiert
   die zugehörigen Zeichenketten bei Mitarbeitenden und Schichten in einer Transaktion.
3. **Veranstaltungen:** Titel und Veranstaltungsort.
4. **Schichten:** Veranstaltung, Name, benötigte Qualifikation, Beginn/Ende und Personalbedarf.

Die **Einsatzplanung** hat einen Veranstaltungsfilter. Der Optimierer betrachtet
weiterhin **alle aktiven Events gemeinsam**; der Filter beeinflusst nur die Anzeige.

## Technische Einbindung

- `backend/app/management.py` bündelt die Filterung aktiver Stammdaten,
  Archivierungsmarker, den Änderungszeitpunkt der Stammdaten und den initialen
  Qualifikationskatalog.
- `backend/app/models.py` enthält drei **ergänzende Tabellen**:
  `skills`, `archived_entities`, `planning_revision`.
- Bestehende Tabellen `workers`, `events`, `shifts`, `plans`, `assignments`
  bleiben **unverändert**. `Base.metadata.create_all()` legt nur noch fehlende
  Tabellen an. **Kein `drop_all()`, kein `TRUNCATE`, keine Volume-Löschung.**
- Im `archived_entities`-Katalog werden archivierte IDs gespeichert.
  Archivierte Personen und Schichten werden für neue Optimierungen ausgeschlossen;
  ihre historischen Plan-Zuordnungen bleiben physisch erhalten.
- Für die aktive Anzeige werden archivierte Zuordnungen aus dem aktuellen
  Planstatus herausgefiltert. Die ursprüngliche Planversion in der Datenbank
  wird dabei **nicht verändert**.
- Ein Stammdaten-Update speichert den Änderungszeitpunkt in `planning_revision`.
  Solange der letzte Plan älter ist, blockiert das Backend weitere manuelle
  Zuordnungen und die Oberfläche fordert zum Neuoptimieren auf.

### API (unter `/api/manage`)

| Vorgang | Route |
|---|---|
| Person erstellen / bearbeiten | `POST /workers`, `PUT /workers/{id}` |
| Qualifikation erstellen / umbenennen | `POST /skills`, `PUT /skills/{id}` |
| Event erstellen / bearbeiten | `POST /events`, `PUT /events/{id}` |
| Schicht erstellen / bearbeiten | `POST /shifts`, `PUT /shifts/{id}` |
| Beliebigen der vier Datentypen archivieren | `POST /{kind}/{id}/archive` |
| Beliebigen der vier Datentypen wiederherstellen | `POST /{kind}/{id}/restore` |

`kind` ist `workers`, `events`, `shifts` oder `skills`.
Die aktive Datenbasis und die Verwaltungslisten (inkl. archivierter Datensätze)
kommen über `GET /api/workspace`.

### Validierungen

- Event und Qualifikation einer Schicht müssen aktiv sein.
- Eine Schicht muss zwischen 30 Minuten und 16 Stunden dauern; Ende nach Beginn.
- Benötigtes Personal zwischen 1 und 50.
- Jede Person benötigt mindestens eine im Katalog vorhandene aktive Qualifikation.
- Qualifikationen dürfen nicht archiviert werden, wenn aktive Personen oder Schichten sie verwenden.
- Wiederherstellen einer Schicht setzt aktives Event und aktive Qualifikation voraus.
- Datensätze werden bewusst **nicht hart gelöscht**, um Fremdschlüssel und
  Zuordnungen aus früheren Planversionen nicht zu zerstören.
- Formulare validieren, die API prüft unabhängig davon nochmals serverseitig.

## Demo-Szenario

1. Unter **Verwaltung → Qualifikationen** `Bühnenbau` anlegen.
2. Unter **Verwaltung → Mitarbeitende** eine fiktive Person mit `Bühnenbau` hinzufügen.
3. Unter **Verwaltung → Veranstaltungen** ein Event `Sommerfestival` anlegen.
4. Unter **Verwaltung → Schichten** eine Schicht für das Event hinzufügen,
   `Bühnenbau` wählen und Personalbedarf `2` setzen.
5. Zur Einsatzplanung wechseln, `Sommerfestival` filtern. Die neue Schicht
   ist im passenden Zeitraum sichtbar (notfalls Datum wechseln).
6. **Neu optimieren**: Ist nur eine qualifizierte Person verfügbar, bleibt
   mindestens eine Stelle sichtbar offen – keine erfundene Abdeckung.
7. Eine Person archivieren, den Hinweis „Plan veraltet“ kontrollieren,
   danach wiederherstellen und erneut optimieren.

## Bekannte Grenzen – wichtig für eine glaubwürdige Case Study

- **Keine Authentifizierung, Rechteverwaltung oder Mandantentrennung.**
  Nur localhost, ausschließlich fiktive Personen – nicht öffentlich hosten.
- Noch **keine vollständigen Datenmigrationen** für zukünftige Umstrukturierungen;
  diese Version führt lediglich neue Tabellen ein.
- **Keine Soft-Constraint-Regelkonfiguration** im UI; der Solver verwendet
  weiterhin das bestehende, demonstrative Regelmodell.
- Mitarbeitenden-Stundenlimit bezieht sich auf **alle geladenen aktiven Schichten**,
  nicht automatisch auf eine Kalenderwoche oder einen tarifvertraglichen Zeitraum.
- Die Uhrzeiten sind **lokale, zeitzonenlose Demo-Werte**; Zeitzonen und
  Sommerzeitbesonderheiten werden noch nicht modelliert.
- Historische Planversionen bewahren die Zuordnungs-IDs, **nicht** den vollständigen
  damaligen Stand aller Personennamen und Schichtattribute. Für echte Audit-Logs
  wären unveränderliche Stammdaten-Snapshots oder Event-Sourcing nötig.
- Mit mehreren gleichzeitig schreibenden Benutzern wären zusätzliche
  Transaktions-/Concurrency-Vorkehrungen notwendig.

## Testen

```powershell
docker compose run --rm backend python -m pytest -q
docker compose run --rm frontend npm run build
```

Pytest erzwingt **SQLite** in einer separaten Testumgebung.
Es gibt keine Tests, die PostgreSQL-Tabellen löschen. Docker-Build und CP-SAT
werden auf dem Rechner des Anwenders/über CI vollständig überprüft.
