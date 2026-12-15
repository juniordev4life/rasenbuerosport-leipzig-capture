# Spike: FC27-Radar lesen → Pässe pro Controller

Stand 2026-12-15 · Branch `spike/radar-tracker` · Code: `src/radar_parser.py`
(Bildverarbeitung + CLI), `src/radar_events.py` (reine Logik), Tests:
`venv/bin/python -m unittest tests/test_radar_events.py` (25 Tests, grün).

Frage: Lässt sich das Radar (Minimap unten mittig) mit klassischer CV so
zuverlässig lesen, dass Pässe und Fehlpässe pro Mensch (= Controller-Farbe)
zählbar werden?

**Kurzantwort: Teams und Ball ja, Pässe pro Team nur grob, Pässe pro
Controller noch nicht.** Details und Zahlen unten.

## 1. Radar-Geometrie (1920×1080)

| Element | Position |
|---|---|
| Crop (Radar + Rand) | x 800–1120, y 855–1035 |
| Spielfeld-Rechteck (dunkel) | x 813–1105, y 867–1024 (292×157 px) |
| Tore (weiße Balken außen) | x 806 und x 1112 |
| Mittellinie / Anstoßkreis | x 959, Mitte y ≈ 945 |

- Die Strafräume stoßen an die linke/rechte Rect-Kante, das Rect ist also das
  Spielfeld. Seitenverhältnis 1,86 statt 1,54 — das Radar ist nicht maßstäblich.
  1 px in x ≈ 0,36 m.
- Das leere Radar liegt als Median aus 552 Frames in
  `templates/radar/radar_bg.png`.
- Ausnahme: Während des Aufstellungs-Banners nach dem Anstoß rückt das Radar
  nach oben und wird kleiner (x 828–1090, y 792–935). Diese ~20 s pro Halbzeit
  verwirft der Spike (Strukturtest schlägt fehl). Eine zweite Geometrie wäre
  wenig Aufwand.
- Icons sind ~10 px groß: Heimteam = Dreiecke, Gast = Kreise (in allen fünf
  Aufnahmen so). Füllung = Trikotfarbe, Rand weiß, beim gesteuerten Spieler in
  der Controller-Farbe. Ball = gelbes Kreuz, das ÜBER dem Ballführer liegt.

## 2. Wann ist das Radar lesbar?

Test pro Frame: Korrelation der Hochpass-Struktur mit dem leeren Radar
(Feldlinien, Kanten). Die Helligkeit taugt nicht als Test, weil das Radar halb
durchsichtig ist und je nach Hauptbild deutlich heller oder dunkler ausfällt.
Verteilung (2v2-Spiel, 1 fps) ist sauber zweigipflig: Radar da ≥ 0,3,
Replay/Wipe/Menü/Zwischensequenz ≤ 0,2.

Zusätzlich müssen ≥ 16 Spieler erkannt werden. Das fängt das **Ausblenden** ab:
Das Radar wird fast unsichtbar, sobald Spieler im Hauptbild hinter ihm laufen
(Spiel unten in Kameranähe). Die Linien bleiben dann zwar erkennbar, die Icons
aber nicht mehr.

| Aufnahme | Radar sichtbar | brauchbar (≥ 16 Spieler) | Ball im brauchbaren Frame |
|---|---|---|---|
| game_8f4eec34 (2v2, Napoli–BVB) | 52 % | 49 % | 99 % |
| game_73cc5e91 (2v2, Napoli–BVB) | 53 % | 50 % | 99 % |
| game_19313e64 (Villa–Forest, Premier-Skin) | 49 % | 47 % | 100 % |
| game_a113920f (Barça–Arsenal) | 57 % | 54 % | 100 % |
| fc27_1 (PSG–Barça, beide Trikots dunkel) | 59 % | **5 %** | 98 % |

Rund die Hälfte der Videozeit ist also gar nicht auswertbar. Ein Teil davon
ist sowieso kein Spiel (Replays, Halbzeit, Menüs am Ende), ein spürbarer Teil
aber schon: ausgeblendetes Radar und das Aufstellungs-Banner.

## 3. Detektion

- **Spieler:** lokaler Kontrast gegen einen 15-px-Median (nicht gegen das
  Template, wegen der Transparenz), kleine Löcher gefüllt → Silhouette → IoU
  gegen ein gefülltes Dreieck oder einen gefüllten Kreis → lokale Maxima + NMS.
  Pixel außerhalb des Rects werden mit der Rect-Farbe aufgefüllt, sonst
  verschmelzen Spieler an der Seitenlinie mit der Kante.
- **Form:** Das Breitenprofil (oberes / unteres Drittel; Dreieck ≈ 0,4, Kreis
  ≈ 1) trennt besser als der IoU-Vergleich.
- **Team:** Pro Spiel werden zwei Füllfarben-Cluster (k-means in Lab)
  gebildet. Jedes Cluster bekommt das Team, dessen Form darin überwiegt. Ist die
  Füllfarbe eindeutig, schlägt sie die Form. Bei kontrastreichen Trikots ist
  das sehr sauber: 2v2-Spiel 3 % gegen 88 % Dreiecke je Cluster. Füllfarben
  weit weg von beiden Trikots gelten als Hauptbild-Störung und fallen raus.
- **Ball:** gesättigtes Gelb (HSV H 15–32, S/V ≥ 170), größte Komponente. Im
  lesbaren Radar fast immer gefunden (98–100 %).
- **Ballführer unter dem Kreuz:** Das Kreuz verdeckt die Füllung, und
  Kreuz + Dreieck sieht aus wie ein Kreis. Das war der größte systematische
  Fehler (Ballführer landete beim falschen Team). Lösung: Team offen lassen,
  der Tracker vererbt das Team des nächsten Tracks; alternativ entscheidet die
  Ringfarbe.
- **Controller-Ring:** mittlere Lab-Chroma der hellen Randpixel, gemessen als
  Abweichung vom Team-Median der weißen Ränder. Pixel nahe der eigenen
  Trikotfarbe zählen nicht. Pro Spiel gehört jede Farbe zu genau einem Team
  (Mehrheit), Treffer beim anderen Team werden verworfen.

### Controller-Farben: der schwache Teil

Anteil lesbarer Frames, in denen der Ring einer Farbe gefunden wird (2v2,
90-s-Fenster; ideal wären ~100 %, jeder Mensch steuert immer einen Spieler):

| Farbe | Team (Mehrheit) | Frames mit Ring, game_8f4eec34 | game_73cc5e91 |
|---|---|---|---|
| gelb | Heim (Dreiecke) | 58 % | 60 % |
| pink | Gast (Kreise) | 49 % | 51 % |
| cyan | Gast | 29 % | 29 % |
| lila | Heim | 7 % | 6 % |

In den beiden anderen Spielen (rote, blassgelbe und weinrote Trikots) kommen
dazu mehr als ein „unknown“-Ring pro Frame. Die Farbreferenzen stammen aus
dem Napoli–BVB-Spiel und passen dort nicht. Lila (Napoli, hellblau) wird fast
nie gefunden.

Ursachen:

1. Der Ballführer ist fast immer gesteuert, und genau sein Ring liegt unter
   dem Ballkreuz.
2. Cyan ist auf dem Radar sehr blass und liegt nur ~14 Lab-Einheiten vom Weiß.
3. Lila und Cyan ähneln einer hellblauen Trikotfüllung (Napoli). Der Filter
   gegen die eigene Füllfarbe frisst dann auch den echten Ring.
4. h264 4:2:0 halbiert die Farbauflösung, und die Ränder sind 1–2 px breit.

## 4. Ballbesitz und Pässe (`radar_events.py`)

- Besitz-Kandidat = nächster Spieler zum Ball im Radius 10 px (~3,6 m). Steht
  ein Gegner höchstens 3 px weiter weg, gilt der Ball als umkämpft. Bestätigt
  wird ein Besitz nach 3 Frames in Folge (12 fps).
- Einfacher Nearest-Neighbour-Tracker je Team (max. 9 px/Frame, 6 Frames
  Gnadenfrist).
- Zweikampf-Flackern: Ein Gegner-Spell unter 0,5 s zwischen zwei Spells des
  anderen Teams wird verworfen.
- Wechsel gleiches Team, anderer Spieler, Ballweg ≥ 15 px → `pass`; anderes
  Team, ≥ 15 px → `misplaced`; kürzer → `tackle`. Mehr als 0,75 s blind oder
  mehr als 4 s Flug → `unresolved` (meist Ball im Aus → Replay, Standards,
  Torschüsse).
- Passgeber-Controller = häufigste Ringfarbe des Passgebers in der letzten
  Sekunde vor dem Abspiel.

## 5. Vergleich mit den FC-Stats („Pässe“-Tab)

Alle fünf Aufnahmen enthalten den Pässe-Tab am Ende (gefunden mit
`extract_postmatch.classify`, abgelesen von Hand). „Abgeschlossen“ = FC
angekommene Pässe, „Abgefangen“ = FC abgefangene Bälle.

| Spiel | Team | FC abgeschl. | Radar `pass` | FC abgefangen | Radar `misplaced` | Radar `tackle` | Radar `unresolved` |
|---|---|---|---|---|---|---|---|
| 8f4eec34 (2v2) | Napoli (Heim) | 133 | 16 | 20 | 11 | 7 | 27 |
| | BVB | 107 | 48 | 18 | 11 | 10 | 28 |
| 73cc5e91 (2v2) | Napoli (Heim) | 120 | 26 | 18 | 12 | 4 | 24 |
| | BVB | 103 | 34 | 19 | 14 | 12 | 32 |
| 19313e64 | Aston Villa (Heim) | 179 | 5 | 24 | 10 | 4 | 10 |
| | Forest | 210 | 82 | 24 | 6 | 7 | 69 |
| a113920f | Barcelona (Heim) | 121 | 19 | 21 | 11 | 4 | 17 |
| | Arsenal | 134 | 40 | 12 | 12 | 7 | 32 |
| fc27_1 | PSG (Heim) | 117 | 0 | 14 | 0 | 0 | 1 |
| | Barcelona | 157 | 0 | 18 | 0 | 0 | 3 |

Bewertung:

- **Recall der angekommenen Pässe: 3–45 %, im Schnitt ~20 %.** Auch wenn man
  die ~50 % unbrauchbare Zeit herausrechnet, fehlt noch mehr als die Hälfte.
  Hauptursachen: Die meisten Ball-Frames haben keinen eindeutigen Besitzer
  (90-s-Fenster: 505 von 893 brauchbaren Ball-Frames „loose“ oder umkämpft),
  kurze und direkte Pässe fallen durch die Schwellen, und jeder Pass, der ins
  Ausblenden oder in ein Replay läuft, wird `unresolved`.
- **Starke Schieflage gegen das Heimteam (Dreiecke)** in allen vier
  auswertbaren Spielen, z.B. Villa 5 gegen Forest 82. Der Ballbesitz selbst
  ist ausgeglichen (Fenster: A 185 / B 203 Besitz-Frames). Die Verzerrung
  entsteht also beim Ableiten der Pässe. Wahrscheinlichster Grund: Ein
  Dreieck unter dem Ballkreuz wird schlechter getrackt (Form kippt, Zentrum
  springt). Das ist nicht abschließend geklärt.
- **Fehlpässe** liegen in der Größenordnung der FC-Zahl (11–14 gegen
  12–24). Das ist aber eher Zufall aus zu wenig erkannten echten und
  zusätzlichen falschen Fehlpässen im Gedränge (siehe Overlay ~248–252 s) —
  kein Beleg für Präzision.
- **Pro Controller:** Im 2v2-Spiel ist bei 55 von 86 Pass-Events eine
  Ringfarbe zugeordnet, z.B. BVB cyan 19 angekommen / 4 Fehlpässe, pink
  14 / 3, Napoli gelb 7 / 4, lila 3 / 1. Da schon die Team-Summen um
  Faktor 3–8 danebenliegen, sind diese Zahlen nicht belastbar.
- fc27_1 ist mit zwei dunklen Trikots praktisch nicht lesbar (5 % brauchbar).

## 6. Bekannte Fehlerfälle

- **Gedränge:** Mehrere Spieler innerhalb von 10 px um den Ball. Der nächste
  Spieler springt dann zwischen den Teams (siehe Overlay ~248–252 s), und es
  entstehen falsche `misplaced`/`tackle`. Die Flacker-Regel dämpft das, löst es
  aber nicht.
- **Überlappende Icons:** Ein Dreieck neben einem Kreis wird teils nicht
  erkannt oder bekommt die falsche Form. Die Füllfarbe rettet das Team, aber
  die Erkennung fehlt.
- **Radar ausgeblendet:** Spiel unten in Kameranähe, also auch Flanken und
  Eckbälle auf dieser Seite. Gerade dort entstehen viele Pässe.
- **Aufstellungs-Banner:** andere Radar-Geometrie (siehe 1.).
- **Hauptbild scheint durch:** Weiße Linien oder Spieler im Hauptbild erzeugen
  Fehltreffer. Der Füllfarbfilter fängt die meisten ab.
- **Ähnliche Trikots** (fc27_1 PSG vs. Barça, beide dunkel): Das Farbmodell
  hilft dann kaum, das Team hängt allein an der Form.
- **Kurze Pässe / Direktpässe:** Unter 15 px Ballweg (~5 m) oder mit
  Ballkontakt unter 3 Frames fallen sie systematisch raus, und FC zählt viele
  davon (2v2: 35 bzw. 26 „Direktabnahmen“).
- **Lange Bälle / Flanken über > 4 s** gelten als `unresolved`.

## 7. Empfehlung für die nächste Stufe

**Das Radar allein reicht für Pässe pro Mensch nicht.** Es taugt als
Lagebild: Teams, Positionen und Ball sind in ~50 % der Zeit sauber. Für
Ballbesitz-Wechsel und Pässe ist es zu grob (10-px-Icons, Ball verdeckt den
Ballführer, Zweikämpfe nicht auflösbar, halbe Spielzeit blind), und die
Controller-Ringe sind gerade beim Ballführer selten lesbar.

Vorschlag Stufe 2, in dieser Reihenfolge:

1. **Controller-Marker im Hauptbild statt auf dem Radar.** Die farbigen
   Dreiecke über den Spielern sind groß (~15 px), kräftig gefärbt und immer
   sichtbar, solange gespielt wird — auch wenn das Radar ausgeblendet ist. Ein
   HSV-Detektor dafür ist klassische CV und billig. Damit ist bekannt, wer
   welchen Spieler steuert.
2. **Pass-Ereignisse aus dem Controller-Wechsel ableiten:** Beim Pass springt
   der Marker eines Menschen vom Passgeber zum Empfänger, oder der Marker des
   Mitspielers übernimmt. Zusammen mit dem Radar (Teams, Positionen, Ball) als
   grober Plausibilisierung ist das vermutlich robuster als
   „nächster Spieler zum Ball“.
3. **Ball im Hauptbild** (kleiner weißer Ball, YOLO oder Bewegungsdetektion)
   erst, wenn 1+2 nicht reichen. Das ist der teure Teil (GPU oder viel
   CPU-Zeit).
4. **Kalibrierung gegen die FC-Stats** pro Spiel: Team-Summen von FC als
   Wahrheit nehmen und nur die *Verteilung* auf die Menschen aus der Vision
   holen (Anteil je Controller). Dafür reicht eine deutlich geringere
   Genauigkeit, und es passt zum „Zero-Tracking“-Ansatz von
   `extract_postmatch`.

Punkt 4 ist kurzfristig der pragmatischste Weg zu „Fehlpässe pro Person“:
Die FC-Zahl pro Team ist exakt und schon vorhanden.

Nicht weiter verfolgen: Radar-Schwellen weiter tunen. Die Grenzen sind
strukturell (Auflösung, Verdeckung, Ausblenden), nicht parametrisch.

## Offene Fragen

1. **Controller-Farbe → Mensch:** Wer ist gelb, cyan, pink, lila? Optionen:
   (a) die Lobby der App legt die Reihenfolge fest und FC vergibt die Farben
   nach Controller-Port — dann bräuchte es einmalig die Zuordnung
   Port → Farbe; (b) Vor-Spiel-Bildschirm (Seitenwahl) per CV lesen; (c) eine
   manuelle Bestätigung in der App nach dem Spiel. Aus den Aufnahmen allein
   lässt sich das nicht ableiten.
2. Ist die Farbreihenfolge pro Port in FC27 fest (P1 = …)? Das wäre an einer
   Lobby mit bekannter Belegung einmal zu prüfen.
3. Gilt „Heim = Dreiecke“ immer? In allen fünf Aufnahmen ja.
4. Welche Genauigkeit reicht für die App: Rangliste („wer verliert die meisten
   Bälle“) oder absolute Zahlen? Davon hängt ab, ob Stufe 2 nötig ist.

## Reproduzieren

```bash
venv/bin/python -m unittest tests/test_radar_events.py
venv/bin/python src/radar_parser.py recordings/game_8f4eec34-6513-4ced-a548-1d5024f1ad0c.mov \
    --ss 247 --t 90 --out radar.json --overlay overlay.mp4
```

Laufzeit: ein ganzes Spiel (~17 min Video) dauert auf dem Mac ~3,5–4 min (5 Spiele parallel auf 14 Kernen). ffmpeg
dekodiert und croppt (~40× Echtzeit), Python sieht nur 320×180.
