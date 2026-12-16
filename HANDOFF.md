# Handoff — RasenbüroSport Leipzig Capture

Kurzer Stand zum Weitermachen in einer neuen Sitzung.
Tiefe Details: `FC26_VISION_POC_STAND.md`. Office-Rechner-Setup: `SETUP_MINIPC.md`.
API-Contract des Agents: oben im Docstring von `office_agent.py`.

## Was das ist
Computer-Vision-Pipeline für EA-FC-Spiele: liest aus der Aufnahme die
Bildschirm-Overlays (Skin, Spielstand, Minute), erkennt Tore, schneidet
Highlight-Clips mit gestyltem Banner und baut ein Reel pro Spiel. Dazu ein
Aufnahme-Agent für den Office-Rechner und ein Gerüst für KI-gestützte
Schützenerkennung.

## Repo-Landschaft
- DIESES Repo (`rasenbuerosport-leipzig-capture`) = die Office-/Aufnahme-Seite
  (Pipeline + Agent). Eigenständig, NICHT Teil der App. Jetzt git-versioniert.
- `rasenbuerosport-leipzig-app` (SvelteKit) + `rasenbuerosport-leipzig-api`
  (Fastify) = separate Repos. Daten in Postgres, Firebase = Auth + statisches
  Hosting. Highlights werden als Datei je Spiel-ID abgelegt und verlinkt.
- Der alte Ordner `~/Projects/fc26-vision-poc` existiert noch (Fallback + hat
  das eingerichtete venv). Kann weg, sobald dieses Repo bestätigt läuft.

## Stand: funktioniert
- Automatische Skin-Erkennung (Bundesliga / Cross-Nation / Premier) per
  HUD-Abgleich + Mehrheitsentscheid — kein manuelles Wählen, keine Dateinamen.
- Spielstand per Template-Matching (alle Skins; OCR war zu unzuverlässig).
- Minute per Ziffern-/Linien-Modus.
- Elfmeterschießen: Bundesliga (HUD-Lücke) + Cross-Nation (ELFMETER-Label).
- Replay-bewusster Schnitt (Tor-Moment als Anker), gestyltes Banner mit
  Schütze + Vorlage rechts daneben (baseline-bündig).
- Merge der App-Tore (Schütze/Vorlage) mit den Vision-Toren über die
  Spielstand-Reihenfolge (`merge_scorers.py`) — keine Uhrzeit-Synchronisierung.

## Stand: Gerüst (noch nicht scharf)
- `office_agent.py` — Aufnahme-Agent. Poll-Loop, ffmpeg-Aufnahme
  `game_<id>.mov`, Upload-Stub, Status-Rückmeldung. END-TO-END LOKAL VERIFIZIERT
  (2026-06-11): echte Capture-Card am Mac, App-Anpfiff → Aufnahme → Speichern →
  Stop; die games-Zeile trägt danach `recording_id` (= Dateiname) + `video_status`.
  API-Endpoints GEBAUT (Contract im Docstring). Health-Check drin: stirbt ffmpeg
  sofort (falsche Config / gesperrtes Gerät), wird das erkannt und zurückgesetzt,
  statt fälschlich „recording" zu melden. Abbruch + Fehler-Rückkanal gebaut:
  `abort` stoppt UND löscht die Datei; der Agent meldet recording/failed/stopped/
  aborted über `POST /recording/report`, damit die App einen Fehlstart erkennt
  (Migration 024). Nach dem Stop startet der Agent die Highlight-Pipeline
  (`process_highlights.py`, eigener Prozess): make_highlights → Reel → gsutil-
  Upload (public) → PATCH `video_status` (processing → ready + `highlight_url`,
  sonst failed). Vision-only MVP — Schütze-Banner ist Stufe 2 (Nächste Schritte 5).
- `detect_scorer.py` — KI-Schützenerkennung für 2v2 (vier Marker-Farben,
  Claude Sonnet 5.5, 3 Stimmen je Tor, Schütze nur einstimmig übernommen,
  Vorlage nur bei Mehrheit für eine Farbe, Frames ab
  `netTime` aus `goal_parser.py`). eval-Modus misst
  die Trefferquote gegen Wahrheits-Labels (`fixtures/scorer_labels_*.json`).
  `--players` (Aufstellung aus `/recording/timeline`) ersetzt `--owner` und
  ordnet Tore über `controller_owners.py` Personen zu (Farbe aus der App-Lobby).
  Stand in `docs/GOALS_SPIKE.md` Abschnitt 5. Seit 2026-12-16 in der Pipeline:
  `scorer_attribution.py` trägt bei 2v1/2v2 ohne Taps Schütze und Vorlage als
  Spieler-ID in die Tafel-Timeline ein (nur Skin cross_nation, ~0,09 $ je Tor,
  `SCORER_VISION=0` schaltet ab).

## Pipeline starten (Beispiel)
```bash
# venv im neuen Repo zuerst anlegen (siehe Nächste Schritte 1):
venv/bin/python src/make_highlights.py videos/<spiel>.mov   # genaue Flags: docs/FC26_VISION_POC_STAND.md
# optional mit App-Toren (Schütze/Vorlage): app_<spiel>.json daneben legen

# Agent-Test auf dem Mac (ohne API/Box, Testbild):
echo '{"action":"start","game_id":"test1"}' > command.json
LOCAL_COMMAND_FILE=command.json venv/bin/python src/office_agent.py
# in einem zweiten Terminal: action auf "stop" setzen
```

## Nächste Schritte
1. venv im neuen Repo neu anlegen (das alte venv ist pfadgebunden, zieht nicht um):
   `python3.12 -m venv venv && venv/bin/pip install -r requirements.txt`
   (Python >= 3.12 — am Mac ist das nackte `python3` der Command Line Tools
   3.9 und damit EOL; System zusätzlich: ffmpeg, tesseract-ocr + -deu).
   Mini-PC-Upgrade einer bestehenden venv: SETUP_MINIPC.md → „Upgrade: venv neu bauen".
2. WEITGEHEND OBSOLET durch den Anker-Modus (`build_anchor_timeline.py`,
   TRAINING.md Abschnitt 8): Tafeln werden nur noch ERKANNT (selbstkalibrierter
   Team-Box-Anker ab der 0:0-Anstoßtafel), die Torliste kommt aus der App, die
   Zuordnung läuft über die Tafel-Minute (OCR der Schützenzeile). Am 11:10
   validiert: 21/21 Tore verankert, inkl. zweistelliger Stände — da hat die
   Ziffern-Lesung eine strukturelle Decke (zwei Ziffern, Ein-Ziffer-Region).
   Ziffern-Templates braucht es nur noch für die „0" (Selbstkalibrierung).
   ALLE DREI SKINS validiert: bundesliga 21/21, premier 6/6, cross 4/4
   (TRAINING.md Abschnitt 8 — inkl. der Skin-Eigenheiten: Premier animiert,
   Cross blendet das Schützenfoto früh aus, Tap-Minuten weichen bis ~9 min ab).
   VERDRAHTET in den Office-Flow: process_highlights holt die Torliste von der
   API (GET /recording/timeline, X-Agent-Secret) und legt sie als
   app_<base>.json ab; make_highlights nutzt dann automatisch den Anker-Modus
   (ANCHOR_MODE=off erzwingt Klassik; bei Anker-Fehlern automatischer Fallback
   auf die Ziffern-Erkennung + merge_scorers).
   OFFEN: goalMoment team-unabhängig machen (Replay-bewusster Schnitt),
   Elfmeterschießen-Clip im Anker-Modus (Pipeline warnt bei result_type
   penalty), echter gsutil-Upload mit privatem gcloud-Login verifizieren.
3. Scorer-Eval auf Sohn-vs-CPU-Material mit Wahrheits-Labels laufen lassen
   (~10 Spiele / 30-50 Tore) → Hybrid-Trefferquote messen, dann entscheiden.
   Idee: Parallelbetrieb — die manuellen App-Taps SIND die Wahrheit, der
   Eval-Satz fällt im Normalbetrieb gratis ab; danach Hi-Konfidenz automatisieren.
4. ERLEDIGT (2026-06-11): Browser-Flow lokal verifiziert. Aufbau, drei Terminals
   + Capture-Card am Mac:
   - API: `npm run db:local`, Migration 023 anwenden, `AGENT_SECRET=<secret>` in
     .env, `npm run dev` (Port 3001). Achtung: `node --watch` lädt `.env`-
     Änderungen NICHT neu — nach einem Edit den API-Prozess neu starten.
   - App: `npm run dev`, Browser `localhost:5173`
   - Agent: `AGENT_SECRET=<secret> CAPTURE_INPUT='-f avfoundation -framerate 30
     -video_size 1920x1080 -pixel_format uyvy422 -i "USB3.0 Video:USB3.0 Audio"'
     python3 src/office_agent.py`  # oder einfach ./start_agent.sh
     (Gerätenamen via `ffmpeg -f avfoundation -list_devices true -i ""` —
     NAMEN nutzen, nicht Indizes: nicht stabil. `-pixel_format uyvy422` nötig,
     die Karte kann kein yuv420p; sonst `nv12`. OBS/QuickTime/Teams VORHER
     schließen — sie sperren die Karte. API_BASE-Default zeigt auf 3001.)
   - In der App: Spiel anlegen → Anpfiff (= start) → speichern (= stop).
4b. ZERO-TRACKING gebaut (extract_postmatch.py + process_highlights): Die
   Spieler blättern nach Abpfiff durchs Stats-Menü (machen sie eh) — die
   Pipeline scannt das Video-Ende, erkennt die Menü-Tabs (ein Template je
   Tab-Label in templates/menu/labels/, skin-/team-unabhängig, validiert an
   FC26 und FC27), zieht je Stats-Tab den schärfsten Frame (-> Bucket ->
   POST /recording/stats, ersetzt den Foto-Upload) und liest OHNE Taps die
   Torliste aus dem Events-Tab per Claude Vision (-> Anker-Modus + POST
   /recording/finalize bei pending-Spielen: Ergebnis + nachgelagerte ELO).
   1v1: Seite == einziger Spieler der Seite (Username); 2v2: In-Game-Name
   bleibt im Banner. Der Events-Tab ist seit 2026-12-16 nur noch Fallback,
   siehe unten (Tafel-Modus für jede Aufstellung).
   VORAUSSETZUNG auf dem Pipeline-Host: ANTHROPIC_API_KEY im Agent-Env.
   OFFEN: erster Live-Lauf des Vision-Calls (alles andere an echtem Material
   beider Spiele validiert). Verlängerung >90' am 2026-12-16 an fc27_2 geprüft
   (98', 105', 115' richtig).
   BEFUND 2026-12-16 (vier App-Aufnahmen 8f4eec34, 73cc5e91, 19313e64,
   a113920f): Der Endstand aus der Kopfzeile stimmte überall, die Torliste
   nicht (3/7, 3/5, 4/17, 3/5). Ursache ist nicht das Modell: Die Aufnahme
   endet, solange der Events-Tab noch auf der ersten Seite steht (~4 Einträge),
   niemand scrollt. Was sichtbar war, war richtig. reconcile_to_final_score
   füllt die fehlenden Tore ohne Minute auf; bei 1v1 ist der Schütze damit
   trotzdem richtig. Für vollständige Minuten: vor dem Stoppen durch die
   Events-Liste scrollen, oder die Minuten aus den Anstoß-Tafeln nehmen.
   Premier-Tafel-Templates 2026-12-16 aus 19313e64 (8:9) neu gebaut, 0-9 auf
   beiden Seiten (vorher Heim 0-4 / Gast 0-2, 8 wurde als 0 gelesen). Damit
   liegen alle Anstoß-Tafeln dieses Spiels lesbar vor. cross_nation bleibt
   bei 0-7, bis eine cross-Aufnahme 8 oder 9 zeigt.
   1v1-Tafel-Modus (build_hud_timeline, Option B) 2026-12-16 an allen sechs
   Aufnahmen gegen die Wahrheit geprüft (fixtures/truth_goals_*.json):
   44/44 Tore richtig. Drei Fixes dafür: (1) Start ohne 0:0-Tafel (8f4eec34
   und 19313e64 beginnen nach dem Anstoß -> vorher Abbruch und Rückfall auf
   den unvollständigen Events-Tab), (2) gelesener Stand vor Diff (Premier-
   Zusammenfassungen ergaben 3 Phantomtore, 10:10 statt 8:9), (3) cross-
   Minuten mit psm 8 und 7 gegengelesen (11' wurde als 1' gelesen, 21'/61'/
   71' gar nicht). Premier-Minuten: 14/17, keine falsch (gleiche Minute 120' für 8:8 und 8:9 erlaubt, braucht API fix/timeline-same-minute). OFFEN:
   build_anchor_timeline (Highlights-Anker) verlangt ebenfalls eine 0:0-Tafel.
   2v1/2v2 seit 2026-12-16 ebenfalls im Tafel-Modus (vorher nur 1v1, 2v2 las
   den unvollständigen Events-Tab). Für Seiten mit mehreren Menschen schreibt
   build_hud_timeline zusätzlich goalMoment (letzter HUD-Frame vor der Tafel);
   scorer_attribution.py bestimmt daraus und aus dem Spielstand-Bug den
   Torzeitpunkt, ruft detect_scorer (3 Stimmen) und schreibt scored_by /
   assist_by als Spieler-ID (Farbe -> Person aus der App-Lobby). Trockenlauf
   ohne API an 8f4eec34 und 73cc5e91: alle 12 Tore, Torzeitpunkte identisch
   mit dem Eval (10x Bug, 2x Tafel-Ersatz), das dort 12/12 Schützen und 8/12
   Vorlagen traf. OFFEN: erster bezahlter Lauf durch die Pipeline; Skins
   bundesliga/premier haben keine vermessene Bug-Position, dort bleibt der
   Schütze offen (goalMoment liegt bei gezeigtem Jubel ~10 s hinter dem Tor).
5. ERLEDIGT (MVP, Vision-only): Highlights verdrahtet. Nach dem Stop startet der
   Agent `process_highlights.py` (eigener Prozess): `make_highlights` → Reel →
   `gsutil cp -a public-read` nach `gs://$GCS_BUCKET/$HIGHLIGHTS_PREFIX/<gameId>.mp4`
   → PATCH (processing → ready + `highlight_url`, sonst failed). Voraussetzungen:
   venv mit cv2 (Agent daher mit `venv/bin/python src/office_agent.py` starten, weil
   die Pipeline cv2 braucht), `gcloud`-Login für gsutil, und die env-Variablen
   `GCS_BUCKET=<FIREBASE_STORAGE_BUCKET>` + `HIGHLIGHTS_PREFIX` (Prod: `highlights`,
   lokal: `highlights-dev`). Test am Mac braucht ein echtes Spielvideo (Testbild
   hat kein HUD → keine Tore → `failed`).
   OFFEN (Stufe 2): Schütze/Vorlage-Banner aus den App-Toren (`merge_scorers`) —
   dafür müsste der Agent die Timeline + Usernames von der API holen und ein
   `app_<base>.json` bauen; aktuell läuft die Pipeline rein über die Vision-Tore.
6. Auf dem geliehenen i7 deployen (Ubuntu Server, headless) — nur die
   Capture-Zeile (v4l2/`/dev/video0`) + Encoder (`ENCODE_ARGS=-c:v h264_qsv …`).
   Unter systemd `PYTHONUNBUFFERED=1` setzen, sonst verschluckt der
   stdout-Buffer die Agent-Logs (auf dem Mac schon beobachtet).

## Gotchas
- pytesseract läuft NICHT in Claudes Sandbox (kann TMPDIR nicht lesen) — OCR-
  Skripte führt Marco selbst aus. cv2/Template-Matching geht in der Sandbox.
- Aufnahme per ffmpeg DIREKT, nicht OBS (leichter, headless-tauglich).
- macOS-Capture (Dev): Geräte per NAME ansprechen (`CAPTURE_INPUT` mit shlex-
  Quoting), avfoundation-Indizes sind zwischen Aufrufen instabil. Die USB3.0-
  Karte braucht `-pixel_format uyvy422` (sonst `nv12`), kann kein yuv420p.
  ffmpeg `Could not lock device for configuration` = Karte von OBS/QuickTime/
  Teams belegt → App schließen.
- Status-Semantik (noch unfertig): `uploaded` ist aktuell optimistisch (Upload
  ist Stub, Datei bleibt lokal); `recording` wird beim Start nie persistiert
  (Spiel existiert noch nicht → 404). Erst mit echtem Upload + `ready` wird die
  Statusspalte aussagekräftig (Nächste Schritte 5).
- Maschinen-Auth = Shared Secret im Header (`X-Agent-Secret`), wie das
  Scheduler-Muster der API — KEIN Firebase-User-Token für den Agent. Wert in
  der API-`.env` (`AGENT_SECRET`) und im Agent-Env muss identisch sein, sonst 401.
- Aufräumen ist Teil der Pipeline, nicht Kosmetik: `extract_postmatch` legt pro
  Lauf ~2 GB Frames unter `/tmp/postmatch_*` ab. Die wurden bis 08/2026 nie
  gelöscht → 75 Verzeichnisse / 134 GB → Platte voll. Reihenfolge des Verfalls:
  erst scheitert das Reel (teuerster Schritt), dann die Stats, dann bleiben
  Spiele in `processing` hängen — also kein Highlight UND kein Spielbericht,
  denn den triggert erst der finale Status-PATCH. Kostete eine Woche Ausfall.
  Seitdem: `atexit`-Cleanup in `extract_postmatch`, Verwaist-Sweep für
  `/tmp/postmatch_*` und für Reels/Clips gescheiterter Läufe, und
  `cleanup_run_artifacts` läuft auch im Fehlerfall. Knöpfe: SETUP_MINIPC.md →
  „Speicherplatz & Aufräumen".
- OFFENE LÜCKE (nicht im Capture-Repo lösbar): stirbt ffmpeg SOFORT beim Start
  (z.B. `No space left on device`), meldet der Agent `failed` nur auf den
  provisorischen Aufnahme-Kanal (`report_recording_status` → `recording_status`).
  Die echte `game_id` kennt er da noch nicht — das Spiel existiert erst später —,
  also bleibt `games.video_status` auf `NULL`. Die App blockiert daraufhin den
  Spielbericht dauerhaft: ihr `reportBlocked` ist wahr, sobald eine
  `recording_id` gesetzt ist und der Status weder `ready` noch `failed` ist —
  Ergebnis ist ein Spinner „Bericht wird vorbereitet", der nie endet (08/2026 an
  6 Spielen aufgetreten, per Hand auf `failed` gesetzt). Fix gehört in die API
  (bei `reportRecordingStatus(…, "failed")` die passende Spielzeile mitziehen,
  bzw. beim Anlegen des Spiels den gemeldeten Fehlerstatus übernehmen) und/oder
  in die App (Blockade zeitlich begrenzen).
- Ein erkanntes Elfmeterschießen MUSS mit dem `/recording/finalize` raus, nicht
  erst mit dem Status-PATCH: die API berechnet die ELO im Finalize und bewertet
  ein Elfmeterschießen als Sieg statt als Remis (bei uns gibt es keine
  Unentschieden). Kommt die Information danach, ist die ELO schon gelaufen und
  der Sieg zählt null — genau das war App-Issue #83. Der PATCH schickt die
  Felder weiterhin mit (COALESCE, idempotent), das deckt nicht-pending Spiele ab.
  Test: `venv/bin/python tests/test_finalize_penalty.py`.
- Neue FC-Version → Stats-Erkennung prüfen. `extract_postmatch` erkennt das
  Stats-Menü an den sechs Tab-Labels, jedes einzeln gesucht (Templates in
  `templates/menu/labels/`, ±10 px Spielraum). Früher war es EIN Template der
  ganzen Tab-Zeile — mit FC27 rückten die Labels um 1–3 px gegeneinander, das
  Template fiel unter seine Schwelle, und ab der Umstellung (22.09.2026) kamen
  keine Stats mehr an. Still, denn ohne Frames meldet `submit_stats` nichts;
  Highlights liefen normal weiter. Schnellcheck auf der Box:
  `journalctl --user -u eafc-agent | grep "postmatch\]"` — `Keine Stats-Tabs …
  gefunden` heißt: Erkennung greift nicht. Ändern sich Schrift oder Tab-Namen,
  die sechs Labels neu aus einem Menü-Frame ausschneiden (jedes, während es
  NICHT aktiv ist — das aktive ist fett) und `LABELS` auf die neuen Positionen
  setzen. Test: `venv/bin/python tests/test_menu_detection.py`.
- In dieser Umgebung nur `python3` (nicht `python`); cv2 über `venv/bin/python`.
  Die venv braucht Python >= 3.12 (`requirements.txt`, Kopf): eine 3.9-venv
  installiert die gepatchten Pillow-Versionen nicht.
- Git künftig: Feature-Branch + PR. Der Initial-Commit auf `main` ist die
  Bootstrap-Ausnahme.

## Projektstruktur
Aller Code liegt in `src/`, gestartet wird über `./start_agent.sh` (Root).
Pfade sind CWD-unabhängig über `src/paths.py` verankert.
- `src/office_agent.py` — Aufnahme-Agent (Poll-Loop, ffmpeg). Startet die
  Pipeline `src/process_highlights.py` als eigenen Prozess.
- `src/make_highlights.py` — Orchestrator (Frames → Skin → Timeline → optional
  Merge → Schnitt → Reel).
- `src/extract_postmatch.py` — Nachspiel: Stats-Screens + Events-Torliste.
- `src/build_anchor_timeline.py` / `build_score_timeline.py` / `merge_scorers.py`
  — Tor-Erkennung (Anker-Modus / klassisch / App-Merge).
- `src/cut_highlights.py` — Schnitt + Banner. `src/detect_skin.py` /
  `src/hud_profiles.py` — Skin-Erkennung + Profile. `src/detect_scorer.py` —
  2v2-Schützen per Vision (Stufe 2, Eval offen).
- `src/tools/build_templates*.py` — Dev-Tools, erzeugen Ziffern-Templates aus
  `samples/`.
- `templates/` CV-Templates · `assets/` Branding (intro/outro/overlay) ·
  `fixtures/` Ground-Truth-Timelines + Tab-Zeilen für den Menü-Test
  (`fixtures/menu/`) · `docs/` Historie.
