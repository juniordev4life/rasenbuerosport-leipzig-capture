# Spike: Controller-Marker im Hauptbild → Pässe pro Mensch

Stand 2026-12-15 · Branch `spike/controller-markers` (abgezweigt von
`spike/radar-tracker`) · Code: `src/marker_parser.py` (Bildverarbeitung + CLI),
`src/marker_events.py` (reine Logik), Tests:
`venv/bin/python -m unittest tests/test_marker_events.py` (9 Tests, grün;
zusammen mit den Radar-Tests 34).

Frage: Das Radar allein reicht nicht (siehe `RADAR_SPIKE.md`). Liefert der
farbige Marker über dem gesteuerten Spieler im Hauptbild, wer wann welchen
Spieler steuert, und springt er bei einem Pass zum Empfänger?

**Kurzantwort: Der Marker selbst ist zuverlässig lesbar (74–93 % der aktiven
Frames, praktisch keine Doppel-Treffer). Ein Sprung des Markers ist aber kein
Pass: Etwa die Hälfte aller Wechsel passiert in der Abwehr. Ohne eigenen
Ballbesitz aus dem Hauptbild lässt sich das nicht trennen.**

## 1. Wie der Marker aussieht

- Pro Mensch ein großes, nach unten zeigendes Dreieck über dem Kopf des
  gesteuerten Spielers. Gefüllt in der Controller-Farbe, mit schwarzer Kontur.
- Daneben gibt es kleine, blasse Dreiecke („nächster Wechsel“-Vorschlag). Der
  Detektor ignoriert sie, sie sind kleiner und haben keine Kontur.
- Größe im 1080p-Bild: Füllung etwa 11×10 px, Fläche 60–85 px. Sie schwankt mit
  dem Kamerazoom.
- Farben in HSV (OpenCV-Skala):

| Farbe | H | S | V |
|---|---|---|---|
| Gelb | 22–36 | 150–255 | 200–255 |
| Cyan | 88–104 | 70–200 | 220–255 |
| Pink | 155–175 | 140–255 | 170–255 |
| Lila | 112–132 | 60–190 | 130–235 |

## 2. Detektion (`marker_parser.py`)

1. ffmpeg dekodiert das volle Bild mit 10 fps.
2. Pro Farbe: HSV-Maske, danach Connected Components.
3. Größenfilter: Fläche 35–400 px, Box 8–26 × 7–24 px.
4. Formfilter: Das Dreieck ist oben breiter als unten (Verhältnis ≥ 1,8) und
   hat eine Füllrate von 0,35–0,75.
5. Konturtest: Mindestens 15 % des Rings um die Komponente sind dunkel
   (V < 70). Echte Marker liegen bei 0,23–0,44, Trikot-Flächen bei ~0. Das ist
   der Filter, der die Fehltreffer auf gelben und blauen Trikots entfernt.
6. Ausschlusszonen: Spielstand, LIVE-Logo, HUDs unten links/rechts, Radar.
7. Gespeichert wird die Spitze (x, y) des Dreiecks, also der Spieler darunter.

Visuell geprüft im 90-s-Fenster 247–337 s von `game_8f4eec34`
(Overlay-Video): Die Marker sitzen richtig. Fehltreffer auf Trikots, Werbebanden
oder Zuschauern waren nicht zu sehen.

## 3. Wie oft wird der Marker gefunden?

„Aktiv“ = Frames, in denen überhaupt ein Marker zu sehen ist. Replays, Menüs
und Zwischensequenzen fallen damit heraus.

| Farbe | 8f4eec34 | 73cc5e91 | Team |
|---|---|---|---|
| Pink | 92,2 % | 93,1 % | BVB (B) |
| Lila | 90,8 % | 91,2 % | Napoli (A) |
| Gelb | 82,4 % | 83,9 % | Napoli (A) |
| Cyan | 73,7 % | 78,2 % | BVB (B) |

- Treffer pro Anwesenheit: 1,00–1,04. Eine Farbe wird also fast nie doppelt
  gefunden. Wenn doch, nimmt `pick_per_colour` den Treffer, der der letzten
  Position am nächsten liegt.
- Zum Vergleich der Radar-Ring: Gelb ~58 %, Pink ~49 %, Cyan ~29 %, Lila ~7 %.
  Der Marker ist für jede Farbe deutlich besser, für Lila um eine Größenordnung.
- Cyan fehlt am häufigsten. Vermutete Ursachen: helle Rasenstreifen und
  Spieler am Bildrand, wo der Marker abgeschnitten ist. Noch nicht einzeln
  ausgezählt.
- Ein Marker fehlt immer, wenn der gesteuerte Spieler außerhalb des Bildes
  ist (Kamera folgt dem Ball). Das ist ein prinzipielles Limit des Hauptbilds.

## 4. Wechsel (`marker_events.py`)

Ein Wechsel ist ein Sprung des Markers um mehr als 90 px, der mindestens 3
Sichtungen stabil bleibt. Lücken über 1 s setzen die Spur zurück.

| | 8f4eec34 | 73cc5e91 |
|---|---|---|
| Gelb | 251 | 225 |
| Lila | 376 | 371 |
| Cyan | 281 | 317 |
| Pink | 315 | 285 |
| Napoli (A) gesamt | 627 | 596 |
| BVB (B) gesamt | 596 | 602 |

- Ein Wechsel pro Mensch etwa alle 1,2–2,8 s (Median). Lila wechselt am
  häufigsten, Gelb am seltensten. Das passt zu Spielstilen, ist aber nicht
  verifiziert.
- 30–54 % der Wechsel kommen weniger als 1,5 s nach dem vorherigen. Das ist
  typisch für schnelles Umschalten in der Abwehr.
- Beide Teams wechseln fast gleich oft (≈ 600 pro Spiel). Die FC-Statistik
  zählt dagegen 107–133 angekommene Pässe pro Team.

## 5. Wechsel gegen Pässe

`src/marker_join.py radar.json markers.json` ordnet jeden Wechsel einer Klasse zu. Grundlage ist
der Radar-Ballbesitz des eigenen Teams in den 2 s davor: „Angriff“ = eigenes
Team hatte den Ball, „Abwehr“ = Gegner, „unklar“ = Radar blind oder Ball frei.

| | 8f4eec34 | 73cc5e91 |
|---|---|---|
| Angriff / Abwehr / unklar | 304 / 267 / 652 | 286 / 277 / 635 |
| Angriffswechsel Napoli (A) | 98 | 116 |
| FC angekommene Pässe Napoli | 133 | 120 |
| Angriffswechsel BVB (B) | 206 | 170 |
| FC angekommene Pässe BVB | 107 | 103 |

- Napoli wird unter-, BVB überzählt. Der Grund ist der Radar-Ballbesitz, nicht
  der Marker: Über das ganze Spiel sieht das Radar B 960 bzw. 856 Frames im
  Ballbesitz, A nur 534 bzw. 548. Es ist dieselbe Heim/Dreieck-Schwäche wie im
  Radar-Spike. Die Klassifikation erbt also den Fehler.
- Über die Hälfte der Wechsel ist „unklar“, weil das Radar in ~50 % der Zeit
  nicht lesbar ist.
- Die Radar-Pässe, die es gibt, werden fast immer bestätigt: 12/16 (A) und
  43/48 (B) bzw. 21/26 und 31/34 Radar-Pässe haben einen Wechsel desselben
  Teams im Fenster [Abspiel − 0,3 s, Annahme + 1,0 s]. Das Hauptbild kann
  Radar-Pässe also gut einem Menschen zuordnen, auch wenn der Radar-Ring fehlt.
- Ob der wechselnde Mensch der Passgeber ist, ist schwächer: Nur 5/16, 27/48,
  8/26 und 17/34 Mal ist die Radar-Ringfarbe unter den wechselnden Farben.
  In 2v2 springt beim Pass oft der Marker des Mitspielers. Beispiel bei
  ~259,7 s: Gelb (Napoli) springt zum Empfänger eines langen Balls, während
  Cyan (BVB) auf einen Verteidiger wechselt.

## 6. Bekannte Fehlerfälle

- Kleine blasse „nächster Wechsel“-Dreiecke werden bewusst ignoriert. Wenn
  FC ihre Darstellung ändert, muss der Konturtest neu justiert werden.
- Starker Kamerazoom (Ecken, Freistöße, Torjubel) macht den Marker größer.
  Die Größengrenzen (Fläche ≤ 400) sind dafür großzügig, aber nicht in
  Wiederholungen getestet. Die zählen ohnehin nicht.
- Schwenks: Wenn die Kamera schnell schwenkt, springt die Bildposition des
  Markers, ohne dass gewechselt wurde. `JUMP_MIN = 90` und `MIN_STABLE = 3`
  fangen das meiste ab, aber nicht alles. Das Bild ist eine Kamera-, keine
  Spielfeldkoordinate.
- Gesteuerter Spieler außerhalb des Bildes: Marker fehlt, der nächste Treffer
  zählt eventuell als Wechsel, obwohl keiner passiert ist.
- Nur zwei Aufnahmen mit vier Farben getestet, beide Napoli gegen BVB. Andere
  Trikots (z. B. gelbe oder pinke Kits) können den Farbfilter stören.

## 7. Empfehlung für die nächste Stufe

1. **Marker als Quelle für „wer steuert wen“ übernehmen.** Er ersetzt den
   Radar-Ring komplett und ist für alle vier Farben brauchbar.
2. **Tore pro Mensch** sind der kleinste nächste Schritt: Tor-Zeitpunkt aus
   Spielstand/Torjubel, dann der Marker des schießenden Teams in den 1–2 s
   davor. Das braucht keinen Ballbesitz und keine Passlogik.
3. **Pässe pro Mensch über FC-Summen aufteilen** statt sie selbst zu zählen:
   Die FC-Statistik liefert die Team-Summe exakt. Der Marker liefert den
   Anteil pro Mensch, z. B. über Zeit am Ball oder Wechsel im Angriff. Dafür
   muss die Angriff/Abwehr-Trennung fair sein. Das heißt:
4. **Ballbesitz aus dem Hauptbild** statt aus dem Radar: Ball (weiß/gelb)
   nahe der Marker-Spitze des eigenen Teams = Ballbesitz dieses Menschen. Das
   ist der Baustein, der die Team-Verzerrung entfernen würde, und gehört zum
   echten Tracker (Entscheidung vom 2026-12-15 bleibt).

## Offene Fragen

- Welche Controller-Farbe gehört zu welcher Person? Die Zuordnung Farbe →
  Team ist pro Spiel stabil (Gelb/Lila = Napoli, Cyan/Pink = BVB). Farbe →
  Mensch braucht eine Eingabe in der Lobby oder ein Controller-Mapping.
- Ist Auto-Switch bei allen vier Menschen gleich eingestellt? Das ändert, wie
  oft der Marker beim Pass von selbst springt, und damit jede Pass-Zählung
  über Wechsel.
- Wie genau zählt FC „Pässe“ (inkl. Flanken, Abstöße)? Das bleibt aus dem
  Radar-Spike offen.

## Reproduzieren

```bash
venv/bin/python -m unittest tests/test_marker_events.py tests/test_radar_events.py
venv/bin/python src/marker_parser.py recordings/game_8f4eec34-6513-4ced-a548-1d5024f1ad0c.mov \
    --ss 247 --t 90 --out markers.json --overlay markers.mp4
```

Ein ganzes Spiel dauert mit 10 fps im vollen Bild einige Minuten (lief parallel
zum Radar-Parser). `src/radar_parser.py --out` schreibt jetzt zusätzlich
`"possession"`: einen String pro Frame („A“/„B“, „-“ = Ball frei, „x“ = Radar
blind), damit Marker und Radar zusammengeführt werden können.
