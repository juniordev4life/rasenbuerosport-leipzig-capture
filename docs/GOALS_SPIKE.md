# Spike: Tore pro Mensch über die Controller-Marker

Stand 2026-12-15 · Branch `spike/controller-markers` · Code:
`src/goal_parser.py` (Bildverarbeitung + CLI), `src/goal_events.py` (reine
Logik), Tests: `venv/bin/python -m unittest tests/test_goal_events.py`
(13 Tests, grün; mit Radar- und Marker-Tests zusammen 47).

Frage: Lässt sich jedes Tor automatisch dem Menschen (= Marker-Farbe)
zuordnen, der es geschossen hat?

**Kurzantwort: Der Torzeitpunkt ist gelöst. Mit den neuen Tafel-Vorlagen
(Abschnitt 2a) werden alle 12 Tore gefunden. Der Spielstand-Bug oben links
liefert die Zeit für 10 davon auf ~0,1 s genau; bei 2 Toren wurde der Jubel
übersprungen, dann kommt sie gröber (~±0,5 s) aus der Tafel. Bei allen 12
Toren trug der
Schütze im Moment des Schusses einen Marker, die Zuordnung ist im Hauptbild
also grundsätzlich möglich. Automatisch klappt sie mit dem einfachen
Ball-Detektor aber nur bei 5/12. Ohne verlässliche Ballverfolgung reicht das
nicht.**

## 1. Torzeitpunkt aus dem Spielstand-Bug

`build_score_timeline.py` liest den Stand an der Anstoß-Tafel. Die erscheint
15–25 s nach dem Tor, nach Jubel und Wiederholung. Ihr `goalMoment` (letzter
Frame mit HUD vor der Lücke) liegt im Skin cross_nation 8–10 s zu spät: Das
HUD bleibt während des Jubels stehen. Für die Highlight-Clips ist das egal
(20 s Vorlauf), für die Zuordnung zum Schützen nicht.

Der Spielstand-Bug oben links (x 255–289, y 60–108; Heim-Ziffer oben,
Gast-Ziffer unten) schaltet dagegen um, solange noch das Live-Bild läuft:

1. Ziffern-Zelle der Tor-Seite mit 10 fps lesen, im Fenster von der vorigen
   Tafel bis zu dieser Tafel (höchstens 60 s).
2. Sichtbar nur, wenn die Zelle überwiegend weiß ist (Median > 220) und jede
   Hälfte 6–45 % dunkle Pixel hat. Das schließt Jubel, grüne Einblendungen
   und weiße Wände aus.
3. Rückwärts lesen: Die neue Ziffer ist die des letzten sichtbaren Frames,
   vor dem 10 Frames dieselbe Ziffer zeigen. Dann zurück, bis eine andere
   Ziffer kommt (IoU < 0,75; 2 und 3 überlappen bei ~0,6). Vorwärts lesen
   ging schief: Das Einblenden nach dem vorigen Tor wurde als Wechsel
   gezählt.

Verzögerung zum echten Tor: An 4 Toren im Bild nachgemessen springt der Bug
**~2,2 s nachdem der Ball die Linie überquert**. `BUG_LAG = 2.2`.

Wird der Jubel sofort übersprungen, springt der Bug erst nach der Tafel um.
Dann zeigt das Fenster nur die alte Ziffer, und `score_change_time` gibt
`None` zurück (vorher kam fälschlich der Fensteranfang heraus). Ersatz:
`goalMoment − BOARD_LAG` (2,0 s). In diesen Fällen fehlt die Jubel-Phase mit
HUD, daher liegt `goalMoment` knapp hinter dem Tor: gemessen 2,5 s (4:3) und
1,7 s (2:3). `scorers.json` vermerkt die Quelle in `timeSource` (`bug` oder
`board`).

## 2. Ergebnis an beiden 2v2-Spielen

„Wahrheit“ = die manuelle Eingabe in der App, am Video geprüft. „Auto“ = letzter Ballkontakt des Tor-Teams vor dem Tor
(Abschnitt 3).

| Spiel | Stand | Seite | Tafel | Bug | Ball über Linie | Schütze (Wahrheit) | Auto |
|---|---|---|---|---|---|---|---|---|
| 8f4eec34 | 0:1 | BVB | 82 s | 57,2 s | ~55,0 s | Pink (Vorlage Cyan) | Pink ✓ |
| 8f4eec34 | 1:1 | Napoli | 117 s | 103,9 s | ~101,7 s | Lila (Vorlage Gelb) | Gelb ✗ |
| 8f4eec34 | 1:2 | BVB | 154 s | 134,8 s | ~132,6 s | Cyan (Vorlage Pink; zuerst falsch als Pink gelabelt) | Pink ✗ |
| 8f4eec34 | 2:2 | Napoli | 241 s | 230,1 s | ~227,9 s | Gelb, Fernschuss (Vorlage Lila) | Lila ✗ |
| 8f4eec34 | 3:2 | Napoli | 690 s | 667,8 s | ~665,6 s | Lila (Vorlage Gelb; zuerst falsch als Gelb gelabelt) | Gelb ✗ |
| 73cc5e91 | 1:0 | Napoli | 152 s | 130,8 s | ~128,6 s | Gelb (Vorlage Lila) | Lila ✗ |
| 73cc5e91 | 1:1 | BVB | 339 s | 315,5 s | ~313,3 s | Pink (Vorlage Cyan) | Pink ✓ |
| 73cc5e91 | 2:1 | Napoli | 404 s | 383,7 s | ~381,5 s | Lila (nach Abpraller, keine Vorlage) | Lila ✓ |
| 73cc5e91 | 2:2 | BVB | 818 s | 793,9 s | ~791,7 s | Cyan (Vorlage Pink; die App hatte Pink als Schützen, am Video korrigiert) | Pink ✗ |
| 8f4eec34 | 3:3 | BVB | 880 s | 854,1 s | ~851,9 s | Pink (Vorlage Cyan) | Cyan ✗ |
| 8f4eec34 | 4:3 | Napoli | 921 s | – (Jubel übersprungen) | 904,0 s aus Tafel (im Bild ~903,5 s) | Lila (Vorlage Gelb) | Lila ✓ |
| 73cc5e91 | 2:3 | BVB | 979 s | – (Jubel übersprungen) | 954,0 s aus Tafel (im Bild ~954,3 s) | Pink (Vorlage Cyan) | Pink ✓ |

Die letzten drei Zeilen kamen erst mit den neuen Tafel-Vorlagen dazu
(Abschnitt 2a).

- Tore gefunden: 12/12 (8f4eec34 endet 4:3, 73cc5e91 2:3), keine
  Fehlalarme. Mit den alten Vorlagen waren es 9/12.
- Torzeitpunkt: 10 aus dem Bug, 2 aus der Tafel (Jubel übersprungen).

### 2a. Warum drei Tore fehlen

Das liegt nicht am Spike, sondern an der Anstoß-Tafel in
`build_score_timeline.py`; `goal_parser.py` sucht den Bug-Wechsel nur bei
Toren, die die Tafel meldet.

- **Keine Vorlagen für 4–9.** In `templates/cross_nation/` liegen nur
  `home_0–3` und `away_0–3`. Ein Stand mit 4 kann nie gelesen werden; das
  4:3 fällt ganz aus.
- **Die Gast-Vorlagen waren falsch zugeschnitten.** `away_1–3` stammen aus
  der 60 px breiten Heim-Zelle, gelesen wird aber die 85 px breite Gast-Zelle;
  nach dem Skalieren ist die Ziffer anders gestaucht. Die Schrift ist
  dieselbe. Die echte Gast-3 trifft `away_3` nur mit 0,66, `away_0` mit 0,72 (Schwelle
  0,5). So wird 3:3 zu 3:0 und 2:3 zu 2:0. Die Summe sinkt, also zählt
  `build_score_timeline` kein Tor. Auch die Gast-2 trifft nur mit 0,74; die
  Heim-Vorlagen treffen mit 0,93–1,0.
- **Behoben** auf Branch `fix/cross-nation-board-templates` (Commit
  `8d02f0a`, nicht gepusht), am 2026-12-16 in diesen Spike-Branch gemergt:
  Vorlagen 0–7 für beide Seiten, Schwelle 0,9. Danach liest die Tafel 7 Tore
  in 8f4eec34 und 5 in 73cc5e91. 8 und 9 fehlen noch.
- Folge über die Highlights hinaus: Jedes Spiel, in dem ein Team mehr als 3
  Tore schießt oder der Gast 3 erreicht, verliert in diesem Skin Tore.
- Schütze automatisch: 5/12 (die 9 alten Tore: 3/9). Varianten (Kontakt muss
  2 Frames halten, einfacher Abstand statt nächster Marker) lagen mit den
  alten Labels bei 4–5/9; mit den korrigierten Labels nicht neu gezählt.
  (Ursprünglich 5/9; die Labels für 8f 3:2, 8f 1:2 und 73 2:2 waren
  falsch, siehe Abschnitt 5.)
- Wahrheit pro Mensch: Gelb 2, Lila 4 (Napoli), Pink 4, Cyan 2 (BVB). Die
  Zuordnung Farbe → Mensch ergibt sich aus der App-Eingabe und ist in
  beiden Spielen dieselbe.

## 3. Schütze: warum der einfache Weg nicht reicht

Der Ansatz: In den 3 s vor dem Tor Ball-Kandidaten suchen und jedem Marker
des Tor-Teams zuordnen, in dessen Fuß-Zone der Ball liegt (40 px seitlich,
25–110 px unter der Marker-Spitze). Ball-Kandidat = weißer, fast runder
Fleck von etwa 9×8 px, um den zu mindestens 70 % Rasen liegt.

Wo es scheitert:

- **Vorbeiflug zählt als Kontakt.** Nach dem Schuss fliegt der Ball an
  Mit- und Gegenspielern vorbei. Die liegen dann für einen Frame in der
  Fuß-Zone (Tor 2:2 in 8f4eec34: Lila stand im Weg des Fernschusses).
- **Zwei Marker dicht beieinander.** In 2v2 laufen beide Menschen eines
  Teams oft nah am Ball. Die Fuß-Zonen überlappen, die Zuordnung pendelt.
- **Fehltreffer des Ball-Detektors.** Weiße Hosen von Napoli, Schuhe und
  Linienstücke erfüllen die Form teils auch. Über die Bildposition allein
  ist das nicht sauber zu trennen; Kameraschwenks verschieben alles.
- **Abstauber und Gewühl.** Bei Abprallern (Torwart, Pfosten) wechselt der
  letzte Kontakt in Zehntelsekunden. Das trennt die 10-fps-Abtastung nicht.

Ein Versuch mit Ball-Spuren (Kandidaten über Frames verketten, schnellste
Strecke = Schuss) war schlechter. Die Spuren springen auf Werbebanden und
erwischen meist den Pass vor dem Schuss.

Positiv: In allen 9 Fällen hatte der Schütze beim Schuss einen Marker über
dem Kopf, auch beim Fernschuss und beim Abstauber. Die Information steht im
Bild. Es fehlt „nur“ ein verlässlicher Ball.

## 4. Empfehlung

1. **Torzeitpunkt aus dem Spielstand-Bug übernehmen.** Er ist schnell
   (~10 s pro Tor), exakt und braucht nur die schon vorhandene `goals.json`.
   Für die Skins bundesliga und premier muss die Ziffern-Zelle noch
   vermessen werden.
2. **Schütze per Vision-Modell, angestoßen vom Torzeitpunkt.** Mit dem
   exakten Zeitpunkt sieht das Modell den Schuss statt den Jubel. Ein Aufruf
   pro Tor. Das ist der kürzeste Weg zu „Tore pro Mensch“. Gebaut, siehe
   Abschnitt 5: mit 15 Bildern 12/12 mit Sonnet 5.5.
3. **Fallback: Tap in der App.** Bei niedriger Konfidenz fragt die App nach
   dem Spiel „Wer hat das 1:0 geschossen?“ mit den Farben bzw. Namen der
   Menschen.
4. **Ball-Tracking gehört zum echten Tracker.** Dieselbe Lücke trat schon
   beim Marker-Spike auf (Ballbesitz im Hauptbild). Ein verlässlicher Ball
   löst Tore, Vorlagen und Pässe gemeinsam.

## 5. Vision-Schütze (`detect_scorer.py`)

Umgebaut von 1v1 rot/blau auf 2v2 mit vier Farben. Je Tor:

1. 9 Frames von `netTime − 2,6 s` bis `netTime − 0,2 s` (0,3 s Abstand),
   zugeschnitten auf y 90–990 (Werbebande und Spieler-HUD weg).
2. `marker_parser.detect_markers` läuft auf genau diesem Frame, jeder Marker
   bekommt seinen Farbnamen daneben. Die gespeicherte `markers.json` taugt
   dafür nicht: Ihre Zeitstempel liegen 1–2 Frames neben dem gegriffenen Bild,
   dann steht die Beschriftung am falschen Spieler.
3. Ein Aufruf an `claude-sonnet-5-5` (Standard seit 2026-12-16, vorher
   `claude-opus-5-5`), effort `high`, strukturierte Ausgabe per
   JSON-Schema. Das Schema lässt als Schütze nur die beiden Farben des
   Tor-Teams oder `unknown` zu, als Vorlage zusätzlich `none`. Serverseitige
   Fallbacks (`fallbacks: "default"`) fangen eine Ablehnung ab.
4. `parse_result` normalisiert die Antwort: fremde Farbe → `unknown`,
   Vorlage = Schütze → `none`, bei `unknown` höchstens Konfidenz 0,5.

Geprüft ohne API: Tests (`tests/test_detect_scorer.py`, 13 Fälle), die
Frames aller 9 Tore per `frames`-Befehl (Beschriftung sitzt am richtigen
Spieler) und die Anfrage gegen einen lokalen Mock (Modell, Beta-Header,
Schema, 9 Bilder plus Text). Die Trefferquote wurde am 2026-12-16 mit
eigenem Key gemessen, siehe unten.

Beobachtungen aus den Frames:

- Ein kleiner gelber Pfeil ohne Beschriftung (Passziel/KI-Anzeige) steht
  manchmal neben dem Ball. Der Prompt sagt, dass unbeschriftete Pfeile keine
  Menschen sind.
- Auf der Werbebande oben wird gelegentlich ein „CYAN“ erkannt. Der Prompt
  erklärt Beschriftungen außerhalb des Spielfelds zu Fehlern; besser wäre,
  sie schon im Marker-Parser zu verwerfen.

### Messungen 2026-12-16 (effort high)

Labels für beide Spiele stammen aus der manuellen Eingabe in der App
(Schütze und Vorlage), danach am Video geprüft. Die Farben passen in beiden
Spielen zu derselben festen Zuordnung Farbe → Mensch. Gegenüber meinen
Labels aus den Frames änderte sich ein Schütze: 8f 1:2 ist Cyan (nicht
Pink). Beim 73 2:2 lag die App falsch: Cyan schoss, Pink gab die Vorlage
(wie mein erstes Label und Sonnet). Das unsichere 73 1:0 (Gelb) stimmte.

Lauf 1: Sonnet und Opus auf den 9 zuerst gefundenen Toren. Lauf 2: Sonnet
auf allen 12. Lauf 3: Sonnet mit 15 Bildern pro Tor (Umbau für Vorlagen),
in Klammern die erkannte Vorlage. Bewertet ist jeweils
mit den heutigen Labels.

| Stand | Label (Vorlage) | Sonnet Lauf 1 | Opus Lauf 1 | Sonnet Lauf 2 | Sonnet Lauf 3 |
|---|---|---|---|---|---|
| 8f 0:1 | pink (cyan) | pink 0,85 ✓ | pink 0,80 ✓ | pink 0,80 ✓ | pink 0,60 ✓ (none ✗) |
| 8f 1:1 | purple (yellow) | purple 0,60 ✓ | purple 0,80 ✓ | purple 0,70 ✓ | purple 0,60 ✓ (yellow ✓) |
| 8f 1:2 | cyan (pink) | pink 0,55 ✗ | cyan 0,80 ✓ | cyan 0,60 ✓ | cyan 0,55 ✓ (pink ✓) |
| 8f 2:2 | yellow (purple) | yellow 0,80 ✓ | yellow 0,80 ✓ | yellow 0,72 ✓ | yellow 0,80 ✓ (purple ✓) |
| 8f 3:2 | purple (yellow) | purple 0,60 ✓ | purple 0,72 ✓ | purple 0,75 ✓ | purple 0,50 ✓ (none ✗¹) |
| 8f 3:3 | pink (cyan) | – | – | pink 0,72 ✓ | pink 0,55 ✓ (cyan ✓) |
| 8f 4:3 | purple (yellow) | – | – | purple 0,72 ✓ | purple 0,80 ✓ (yellow ✓) |
| 73 1:0 | yellow (purple) | unknown 0,25 ✗ | yellow 0,72 ✓ | unknown 0,25 ✗ | yellow 0,50 ✓ (unknown ✗) |
| 73 1:1 | pink (cyan) | pink 0,50 ✓ | pink 0,72 ✓ | pink 0,60 ✓ | pink 0,55 ✓ (none ✗) |
| 73 2:1 | purple (none) | purple 0,70 ✓ | purple 0,75 ✓ | purple 0,72 ✓ | purple 0,50 ✓ (none ✓) |
| 73 2:2 | cyan (pink) | cyan 0,55 ✓ | pink 0,55 ✗ | cyan 0,50 ✓ | cyan 0,60 ✓ (pink ✓) |
| 73 2:3 | pink (cyan) | – | – | pink 0,80 ✓ | pink 0,82 ✓ (cyan ✓) |
| **Schütze** | | **7/9** | **8/9** | **11/12** (alte 9: 8/9) | **12/12** (alte 9: 9/9) |
| **Vorlage** | | 3/9 | 2/9 | 4/12 | 8/12 (9/12¹) |
| Tokens ein / aus | | 192 825 / 21 346 | 192 825 / 6 663 | 257 100 / 19 682 | 424 080 / 22 632 |
| Kosten (Listenpreis) | | ≈ 0,60 $ | ≈ 0,90 $ | ≈ 0,71 $ | ≈ 1,07 $ |
| pro Tor | | ≈ 0,07 $ | ≈ 0,10 $ | ≈ 0,06 $ | ≈ 0,09 $ |

¹ 8f 3:2: Laut App gab Gelb die Vorlage. Am Video ist „none“ vertretbar:
Der Pass kam an, aber erst ein Trick brachte den Schützen in Schussposition.

Zum Vergleich: regelbasiert (Abschnitt 3) 3/9 bzw. 5/12.

- **Mit 9 Bildern liegen Opus und Sonnet nah beieinander.** Auf denselben
  9 Toren: Opus 8/9, Sonnet 7/9 und 8/9. Sonnet kostet etwa zwei Drittel.
  Mit 15 Bildern (Lauf 3) traf Sonnet alle 12 Schützen.
- **Die Antworten schwanken zwischen Läufen.** Sonnet hatte das 1:2 in Lauf 1
  falsch und in Lauf 2 richtig. Gleiche Eingabe, andere Antwort.
- **Schwelle:** Alle Antworten mit Konfidenz ≥ 0,7 waren richtig (Sonnet
  11/11 über beide Läufe, Opus 8/8). Alle falschen lagen bei ≤ 0,55. Mit 0,7
  wären in Sonnet-Lauf 2 8 von 12 Toren automatisch durchgegangen, mit 0,8
  nur 2. Die Schwelle ist an genau diesen Toren abgelesen und muss sich an
  neuen Spielen bestätigen.
- **Standard 2026-12-16:** `claude-sonnet-5-5` mit `SCORER_CONF` 0,7 (vorher
  Opus 5.5 mit 0,8). Beides per Umgebungsvariable überschreibbar. Nach der
  Neubewertung bewusst bei Sonnet geblieben: Unsicheres fängt die Schwelle
  ab und landet beim Tap in der App; Opus bleibt per `SCORER_MODEL`
  erreichbar.
- **Mit 9 Bildern werden Vorlagen kaum erkannt (2–4 richtig).** 11 der 12
  Tore haben eine Vorlage, immer vom anderen Menschen im Team; eins hat
  keine. Die
  Modelle nennen meist „none“: Die Frames zeigen nur die letzten 2,4 s, und
  oft dribbelt der Schütze in dieser Zeit selbst. Der Pass liegt dann vor
  dem Fenster.
- **Umbau für Vorlagen (2026-12-16):** Gemeint ist der
  echte letzte Pass, nicht automatisch der Mitspieler. Zu den 9 dichten
  Frames kommen 6 lockere von 8,0 s bis 2,9 s vor dem Tor (~1 s Abstand,
  `SCORER_EARLY_FRAMES`, 0 schaltet sie ab). Der Prompt beschreibt die
  Vorlage als letzten Pass zum Schützen und sagt, dass das Label zum
  Zeitpunkt des Passes zählt, weil der Marker beim Wechseln weiterspringt.
  15 statt 9 Bilder: geschätzt ~0,09 $ statt ~0,06 $ pro Tor mit Sonnet.
  Der Radar half hier nicht: Seine Teamzuordnung kippt im Spiel, und die
  meisten Pässe haben keine Farbe.
- **Lauf 3 (15 Bilder):** Schütze 12/12, Vorlage 8/12, bei großzügiger
  Wertung des 8f 3:2 9/12. Alle vier Fehler sind „none“ oder „unknown“, nie
  eine falsche Farbe. Beim 8f 0:1 stehen die Marker von Cyan und Gelb an
  derselben Stelle; auch am Video ist die Vorlage schwer zu lesen. Bei 73
  1:0 und 1:1 ist der Pass am Video klar und wurde trotzdem nicht erkannt.
  Kosten wie geschätzt ≈ 0,09 $ pro Tor.
- **Preis des Umbaus: weniger Konfidenz.** Lauf 2 hatte auf allen 12 Toren
  8 mit ≥ 0,7, Lauf 3 nur 3 (alle richtig). Die 9 übrigen sind ebenfalls
  richtig, liegen aber bei 0,50–0,60 und gehen an den Tap. Die Schwelle
  lässt sich deshalb nicht senken: Die falschen Antworten aus Lauf 1 und 2
  lagen im selben Bereich (≤ 0,55). Die Konfidenz trennt richtig und falsch
  also nur oberhalb von 0,7.
- **Abstimmung (2026-12-16):** Weil die
  selbst angegebene Konfidenz kaum trennt und das Modell bei gleicher
  Eingabe verschieden antwortet, fragt `detect_scorer.py` jedes Tor jetzt
  dreimal (`SCORER_VOTES`). Die Mehrheit entscheidet, automatisch übernommen
  wird nur einstimmig; die Vorlage zählt unter den Stimmen für den
  Mehrheits-Schützen. Die zweite und dritte Stimme lesen die Bilder aus dem
  Prompt-Cache (0,05× Eingabepreis bei Sonnet 5.5), die erste schreibt ihn
  (1,25×). Geschätzt ~0,13 $ statt ~0,09 $ pro Tor. `--out` speichert alle
  Antworten, `rescore` bewertet sie nach einer Label-Korrektur ohne neuen
  Aufruf neu.
- **Lauf 4 (Abstimmung, 3 Stimmen, beide Spiele):** Alle 12 Schützen
  einstimmig und richtig, 36/36 Einzelantworten richtig. Automatisch
  übernommen wären 12/12; mit Konfidenz ≥ 0,7 nur 2. Die selbst angegebene
  Konfidenz lag fast immer bei 0,5–0,7, egal wie sicher die Antwort war.
- **Vorlage in Lauf 4:** nach Mehrheit 9/12. Wenn die Mehrheit eine Farbe
  nennt, stimmte sie immer (8/8, davon 4 einstimmig). Alle drei Fehler sind
  „none“ oder „unknown“, wo laut App eine Farbe stimmt (8f 0:1, 8f 3:3,
  73 1:1); zwei davon einstimmig „none“. Das echte „keine Vorlage“ (73 2:1)
  wurde mit 2/3 erkannt. Das Modell übersieht Pässe, erfindet aber keine.
  Eingebaute Regel (`assist_auto`): Die Vorlage wird übernommen, wenn der
  Schütze übernommen wird und die Mehrheit seiner Stimmen eine Farbe nennt;
  bei „none“/„unknown“ fragt die App nach. Mit `rescore` an diesen 12 Toren:
  8 automatisch (8/8 richtig), 4 Nachfragen, darunter das richtige „none“
  beim 73 2:1.
- **Was Lauf 4 nicht zeigt:** Es gab keine falsche Schützen-Antwort, also
  ist noch nicht belegt, dass Uneinigkeit Fehler zuverlässig abfängt. Bei
  12 von 12 kann die wahre Fehlerquote noch bei bis zu ~25 % liegen (95 %).
  Dafür braucht es mehr Spiele.
- **Kosten Lauf 4:** ≈ 1,92 $ für 12 Tore (≈ 0,16 $ pro Tor; jede Antwort
  hat ~2 000 Ausgabe-Tokens, mehr als geschätzt). Der Cache greift: je Tor
  ~35 000 Tokens geschrieben, doppelt so viele gelesen. Eine Stimme blieb
  hängen und lief nach dem Neuversuch durch.
- **Labels sind fehleranfällig, aus den Frames wie aus der App.** Zwei
  meiner Schützen-Labels waren falsch (8f 3:2, 8f 1:2), und die App hatte
  beim 73 2:2 den Vorlagengeber als Schützen. Jedes Mal lag ein Modell
  richtig. Belastbar ist erst die App-Eingabe mit Blick ins Video.
- **Fehlerbild:** Verwechselt werden Schütze und Vorlage bzw. zwei Spieler
  dicht beieinander. Bei 0,3 s Frame-Abstand liegt der Schuss oft zwischen
  zwei Frames. Nächster Versuch: dichtere Frames in der letzten Sekunde.
- **Ein Bild kostet ~2 400 Tokens**, nicht ~1 500 wie geschätzt
  (107 125 Eingabe-Tokens für 5 Tore à 9 Bilder).

Labels: `fixtures/scorer_labels_8f4eec34.json` (7 Tore) und
`fixtures/scorer_labels_73cc5e91.json` (5 Tore), aus der App und am Video
geprüft.

## Offene Fragen

- ~~Welche Farbe gehört zu welcher Person?~~ Gelöst 2026-12-16: Die App fragt
  auf dem Spielplakat (ab drei echten Personen) nach der Controller-Farbe,
  die API speichert sie in `game_players.controller_color` (Migration 029)
  und gibt sie in `/recording/timeline` mit. `src/controller_owners.py`
  übersetzt Farbe in Person; `detect_scorer.py eval/rescore --players`
  nennt die Personen. Mit den gespeicherten Antworten beider Spiele ergibt
  das Gelb 2, Lila 4, Cyan 2, Pink 4, wie die Wahrheit. Noch offen: Der
  Vision-Schütze läuft nicht in der Live-Pipeline; dort steht die Farbe
  bisher nur im Log.
- Eigentore: Bisher kam keines vor. Der letzte Kontakt wäre dann ein Marker
  des Gegners. Die Logik sucht nur im Tor-Team und gäbe „kein Schütze“ zurück.
- Darf das Vision-Modell im Pipeline-Lauf genutzt werden (Kosten, Key auf
  dem Mini-PC)? `extract_postmatch.py` nutzt es bereits.

## Reproduzieren

```bash
venv/bin/python -m unittest tests/test_goal_events.py
# 1) goals.json wie in der Pipeline (Frames mit 2 fps, Skin cross_nation)
# 2) markers.json aus marker_parser.py (ganzes Spiel)
venv/bin/python src/goal_parser.py recordings/game_8f4eec34-6513-4ced-a548-1d5024f1ad0c.mov \
    --goals goals.json --markers markers.json \
    --owner yellow=home,purple=home,cyan=away,pink=away --out scorers.json
```

Laufzeit: ~10–15 s pro Tor (60 s Ziffern-Zelle + 3,3 s volle Frames).

Vision-Schütze (Anmeldung vorher im eigenen Terminal: `ant auth login` oder
`ANTHROPIC_API_KEY` setzen):

```bash
venv/bin/python -m unittest tests/test_detect_scorer.py
venv/bin/python src/detect_scorer.py frames recordings/<spiel>.mov scorers.json --dump frames/
venv/bin/python src/detect_scorer.py eval recordings/<spiel>.mov scorers.json \
    fixtures/scorer_labels_<id>.json --owner yellow=home,purple=home,cyan=away,pink=away
```
