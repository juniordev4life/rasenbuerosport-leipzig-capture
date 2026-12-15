# Spike: Tore pro Mensch über die Controller-Marker

Stand 2026-12-15 · Branch `spike/controller-markers` · Code:
`src/goal_parser.py` (Bildverarbeitung + CLI), `src/goal_events.py` (reine
Logik), Tests: `venv/bin/python -m unittest tests/test_goal_events.py`
(13 Tests, grün; mit Radar- und Marker-Tests zusammen 47).

Frage: Lässt sich jedes Tor automatisch dem Menschen (= Marker-Farbe)
zuordnen, der es geschossen hat?

**Kurzantwort: Der Torzeitpunkt ist gelöst. Der Spielstand-Bug oben links
liefert ihn für 9/9 Tore auf ~0,1 s genau. Bei allen 9 Toren trug der
Schütze im Moment des Schusses einen Marker, die Zuordnung ist im Hauptbild
also grundsätzlich möglich. Automatisch klappt sie mit dem einfachen
Ball-Detektor aber nur bei 5/9. Ohne verlässliche Ballverfolgung reicht das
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

## 2. Ergebnis an beiden 2v2-Spielen

„Wahrheit“ = von Hand Bild für Bild geprüft (Ausschnitte im Abstand von
0,2 s um den Schuss). „Auto“ = letzter Ballkontakt des Tor-Teams vor dem Tor
(Abschnitt 3).

| Spiel | Stand | Seite | Tafel | Bug | Ball über Linie | Schütze (Wahrheit) | Auto |
|---|---|---|---|---|---|---|---|
| 8f4eec34 | 0:1 | BVB | 82 s | 57,2 s | ~55,0 s | Pink | Pink ✓ |
| 8f4eec34 | 1:1 | Napoli | 117 s | 103,9 s | ~101,7 s | Lila | Gelb ✗ |
| 8f4eec34 | 1:2 | BVB | 154 s | 134,8 s | ~132,6 s | Pink (Vorlage Cyan) | Pink ✓ |
| 8f4eec34 | 2:2 | Napoli | 241 s | 230,1 s | ~227,9 s | Gelb, Fernschuss (Vorlage Lila) | Lila ✗ |
| 8f4eec34 | 3:2 | Napoli | 690 s | 667,8 s | ~665,6 s | Gelb (Vorlage Lila) | Gelb ✓ |
| 73cc5e91 | 1:0 | Napoli | 152 s | 130,8 s | ~128,6 s | Gelb (unsicher) | Lila ✗ |
| 73cc5e91 | 1:1 | BVB | 339 s | 315,5 s | ~313,3 s | Pink | Pink ✓ |
| 73cc5e91 | 2:1 | Napoli | 404 s | 383,7 s | ~381,5 s | Lila (nach Abpraller) | Lila ✓ |
| 73cc5e91 | 2:2 | BVB | 818 s | 793,9 s | ~791,7 s | Cyan, Abstauber nach Pink (unsicher) | Pink ✗ |

- Torzeitpunkt: 9/9, keine Fehlalarme.
- Schütze automatisch: 5/9. Varianten (Kontakt muss 2 Frames halten,
  einfacher Abstand statt nächster Marker) lagen bei 4–5/9.
- Wahrheit pro Mensch: Gelb 3, Lila 2 (Napoli), Pink 3, Cyan 1 (BVB). Ob
  dieselbe Farbe in beiden Aufnahmen derselbe Mensch ist, ist unbekannt.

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
2. **Schütze per Vision-Modell, angestoßen vom Torzeitpunkt.** Das Gerüst
   `detect_scorer.py` gibt es schon, aber für 1v1 gegen CPU mit rot/blau. Es
   muss auf vier Farben und zwei Menschen pro Team umgestellt werden. Dann
   4–6 Frames aus [Ball über Linie − 2 s, Ball über Linie] schicken. Mit
   dem exakten Zeitpunkt sieht das Modell den Schuss statt den Jubel. Ein
   Aufruf pro Tor. Das ist der kürzeste Weg zu „Tore pro Mensch“.
3. **Fallback: Tap in der App.** Bei niedriger Konfidenz fragt die App nach
   dem Spiel „Wer hat das 1:0 geschossen?“ mit den Farben bzw. Namen der
   Menschen.
4. **Ball-Tracking gehört zum echten Tracker.** Dieselbe Lücke trat schon
   beim Marker-Spike auf (Ballbesitz im Hauptbild). Ein verlässlicher Ball
   löst Tore, Vorlagen und Pässe gemeinsam.

## Offene Fragen

- Welche Farbe gehört zu welcher Person? Das ist dieselbe Frage wie im
  Marker-Spike. Ohne Zuordnung bleibt „Tore pro Farbe“.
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
