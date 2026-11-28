# ShiftLogic v0.7 – Konfliktanalyse & Vertretungsplanung

## Was ist neu?

Der Navigationspunkt **Konfliktanalyse** stellt den zuletzt gespeicherten Plan einer erneuten, rein lesenden Prüfung gegenüber. Das Backend verwendet dieselben Grundregeln wie der Optimierer (`app/solver.py`).

**GET `/api/conflicts/analysis`** liefert:

- Schichten mit gültigen, ungültigen und fehlenden Zuordnungen;
- konkrete Fehler an bestehenden Zuordnungen (fehlende Qualifikation ohne dokumentierte Ausnahme, genehmigte oder manuelle Abwesenheit, Stundenlimit, Überschneidung/11-Stunden-Ruhezeit);
- Hinweise auf **beantragten** Urlaub, die **keine** verbindliche Planungsblockade sind;
- direkt geeignete qualifizierte Personen, basierend auf der aktuellen Belegung und einer erneuten Validierung aller relevanten Zuordnungen;
- mögliche **Ein-Schritt-Tauschlösungen**: Eine bereits eingeplante Person wechselt zur betroffenen Schicht, eine andere übernimmt ihre bisherige Schicht;
- häufige Ausschlussgründe und eine auf *gültigen* Zuordnungen beruhende Abdeckungsquote.

### Bedienung

1. **Einsatzplanung** → **Risiken prüfen** oder links **Konfliktanalyse** öffnen.
2. Unter **Handlungsbedarf** eine betroffene Schicht anklicken.
3. Regelverletzungen und direkte Vorschläge ansehen.
4. Ist der gespeicherte Plan **aktuell und regelkonform**, kannst du bei einer offenen Position auf **Zuweisen** klicken. Das ist dieselbe serverseitig validierte manuelle Zuweisung wie im Matching-Panel und erzeugt eine neue Planversion.
5. Bei neuen genehmigten Urlauben oder nach Stammdatenänderungen erscheint **Plan veraltet**. Vor einer Zuweisung **Plan neu optimieren** verwenden.
6. **Tausch-Alternativen** sind derzeit nur eine berechnete, nicht verändernde Vorschau. Zur Umsetzung den Plan neu optimieren oder beteiligte Zuweisungen einzeln sicher bearbeiten.
7. Unter **Urlaub** führt der Link **Konflikte & Vertretungen prüfen** direkt zur neuen Ansicht.

### Wichtig: Was bedeuten die Vorschläge?

Die Berechnung ist **deterministisch**, aber kein globaler Optimierungs- oder Machbarkeitsbeweis. Wenn der gespeicherte Plan bereits ungültige Zuordnungen enthält, werden diese für die Vorschau *rechnerisch* entfernt. An der Datenbank wird dabei **nichts geändert**. Deshalb sind in diesem Fall direkte Buttons deaktiviert. Das Optimieren speichert dann einen neuen gültigen Plan, soweit der Solver ihn findet.

Ein direkter Vorschlag ist qualifiziert, berücksichtigt vorhandene genehmigte und manuelle Abwesenheiten (auch bei Schichten über Mitternacht), überschneidungsfreie Einsatzzeiten, Mindestruhezeit und Stundenlimit. Es werden keine unqualifizierten Personen für Ersatzvorschläge verwendet, auch wenn die separate manuelle Matching-Ausnahme in der Demo existiert.

Eine *Urlaubsüberschneidung* zwischen Mitarbeitenden bedeutet ohne Team-/Mindestbesetzungsmodell noch **keinen** bestätigten Personalkonflikt. Nur der Abgleich mit echten Schichten und Zuordnungen zeigt eine konkrete Auswirkung.

### Grenzen

- Eine Tausch-Alternative wird aktuell nur für einen einfachen Wechsel mit genau einer kollidierenden Ursprungsschicht gesucht, nicht für komplexe Ketten.
- Keine automatische Durchführung von Tauschketten und keine Reservierung vorgeschlagener Personen.
- Kein Anspruch auf optimale Ersatzlösung, keine rechtliche Zertifizierung; 11 Stunden Ruhezeit sind eine beispielhafte Regel.
- Keine Team-/Dienstort-Bindungen, Autorisierung oder Multiuser-Konfliktauflösung. **Nur lokale Demo**.
- Die effektive Abdeckungsquote ist eine konservative Bestandsaufnahme. Bei gegenseitigen Regelkonflikten gelten die beteiligten Zuordnungen bis zur Neuplanung als risikobehaftet.

## Technische Details

- `backend/app/conflicts.py`: reine Read-only Analyse und hypothetische Ersatz- bzw. Tauschvorschläge.
- `backend/app/main.py`: `/api/conflicts/analysis` (GET), unveränderte Zuweisungs-API für direkte Übernahme.
- `backend/tests/test_conflict_analysis_v07.py`: isolierte SQLite-Tests. Keine Postgres-Zugriffe, keine destruktiven Fixtures.
- `frontend/src/ConflictCenter.tsx` + `frontend/src/conflicts.css`: Oberfläche.
- `frontend/src/App.tsx`, `frontend/src/VacationPlanner.tsx`, `frontend/src/vacation.css`: Navigation/Verknüpfungen.

**Keine Datenbankmigrationen.** Die neue API liest nur vorhandene Tabellen. Updates niemals mit `docker compose down -v` durchführen.
