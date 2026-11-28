# ShiftLogic v0.6 — Urlaubsplanung und qualifikationsbasiertes Matching

## Oberflächen
- **Urlaub** ist ein eigenständiger Navigationspunkt neben der Einsatzplanung.
- Jahresübersicht: alle aktiven Personen, 12 Monatsmarken, farbige genehmigte / offene / abgelehnte Urlaubsperioden und tatsächliche genehmigte *Kalendertage*. Kein fiktiver Resturlaubsanspruch.
- Monatsansicht: Tagesraster, wählbarer Monat, direkte Detailauswahl. Auf schmalen Bildschirmen horizontal scrollbar.
- Weitere Angaben: gleichzeitige Anträge/Abwesenheiten und ein konkreter Abgleich genehmigter Urlaubstage mit bestehenden Zuordnungen.

## API
- `GET /api/leave/overview?year=2027` — Einträge, Überschneidungen und monatsbezogene Fakten; archivierte Personen werden nicht angezeigt.
- `POST /api/leave/requests` — `worker_id`, `start`, `end`, `category`, `note`. Initialstatus: `pending`. Max. 93 Kalendertage pro Eintrag.
- `PATCH /api/leave/requests/{id}` — Status `approved`, `pending`, `rejected` oder `cancelled`. Bereits stornierte / abgelehnte Einträge können nicht direkt nachträglich genehmigt werden.
- `POST /api/leave/demo-2027` — ausdrücklich vom Nutzer ausgelöste Beispielanlage, nur wenn noch kein Antrag 2027 existiert.
- `GET /api/shifts/{id}/candidates` — Standard: qualifizierte Personen; vorhandene manuelle Ausnahmen bleiben unter `assigned` sichtbar.
- `GET /api/shifts/{id}/candidates?include_unqualified=true` — alle aktiven Personen inklusive ggf. fehlender Qualifikation.
- `POST /api/shifts/{id}/assignments` — Zusatzfelder `override_qualification: true` und `confirmation: "QUALIFIKATION_BEWUSST_UMGEHEN"` für eine bewusste Einzel-Ausnahme.

## Datenintegration & Sicherheit
Die neue Tabelle `leave_requests` bewahrt Einträge samt Art und Status getrennt von `Worker.unavailable_dates` auf. Nur **approved** wird für den Solver und das Matching lesend mit bestehenden Abwesenheiten vereinigt. Keine automatische Mutation dieser Legacy-JSON-Liste. Auf eine Genehmigung, Stornierung eines genehmigten Eintrags oder explizites Demo-Seeding folgt eine Revision, die den aktiven Plan als *veraltet* markiert.

Eine zweite neue Tabelle `qualification_overrides` zeichnet Ausnahmen je Planversion auf. Die übrigen Regeln sind weiterhin verbindlich: Verfügbarkeit (inklusive genehmigter Urlaube, auch bei Nachtschichten über Mitternacht), Überschneidungen, 11-Stunden-Ruhezeit und Stundenlimits. OR-Tools selbst erzeugt **keine** solchen Ausnahmen.

Bei endgültigem Mitarbeiter-Löschen werden auch deren Urlaubsanträge und Qualifikations-Ausnahmemarker entfernt; die Löschvorschau nennt zusätzlich die Anzahl der Urlaubseinträge. Das ist irreversibel. Archivieren bleibt als reversible Alternative erhalten.

## Einschränkungen
Dieser Prototyp kennt keine mehrmandantenfähige Mitarbeiterverwaltung, echten Teams, Authentifizierung, personenbezogene Genehmigungsrechte, gesetzlichen Urlaubsanspruch, geregelte Feiertage oder zertifizierte Compliance-Prüfungen. Genehmigung von Abwesenheiten ist nur ein technischer Demo-Workflow. Urlaubsüberschneidungen verschiedener Personen sind nicht automatisch Personalengpässe. Keine echten HR-Daten in dieser Demo speichern.

Backend-Tests laufen gegen isolierte SQLite. Docker bindet API und Frontend an 127.0.0.1. Niemals `docker compose down -v` für Updates verwenden.
