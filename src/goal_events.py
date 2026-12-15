"""SPIKE: reine Logik für Tore pro Mensch — Torzeitpunkt und Schütze.

Zwei Teile:

1. Torzeitpunkt aus dem Spielstand-Bug oben links (Skin cross_nation). Die
   Ziffer der Tor-Seite springt ~2,2 s nachdem der Ball die Linie überquert,
   noch im Live-Bild und lange vor der Anstoß-Tafel, die
   build_score_timeline.py liest. Hier wird nur entschieden, WANN die Ziffer
   wechselt; das Ausschneiden der Ziffern-Zelle macht goal_parser.py.

2. Schütze = Marker-Farbe des eigenen Teams, an dessen Füßen der Ball zuletzt
   vor dem Tor war (Fuß-Zone unter der Marker-Spitze). Experimentell: mit dem
   einfachen Ball-Detektor aus goal_parser.py nur 5/9 richtig, siehe
   docs/GOALS_SPIKE.md.

Test: venv/bin/python -m unittest tests/test_goal_events.py
"""
from dataclasses import dataclass

import numpy as np

STABLE_FRAMES = 10     # so viele sichtbare Frames müssen die neue Ziffer zeigen
SAME_GLYPH_IOU = 0.75  # darunter gilt die Ziffer als andere (2 vs 3 liegt bei ~0,6)
BUG_LAG = 2.2          # s vom Ball über der Linie bis zum Wechsel im Spielstand-Bug

FEET_DX = 40           # px links/rechts der Marker-Spitze
FEET_DY = (25, 110)    # px unter der Marker-Spitze: Körper bis Füße
FEET_CENTRE_DY = 70    # Bezugspunkt für "welcher Marker ist näher"
SHOT_GUARD = 0.2       # s vor dem Torzeitpunkt: spätere Kontakte sind Flug/Netz


@dataclass
class DigitSample:
    t: float
    visible: bool       # Bug sichtbar (weiße Box, plausibler Tinten-Anteil)
    ink: np.ndarray     # bool-Maske der Ziffer


def glyph_iou(a: np.ndarray, b: np.ndarray) -> float:
    """Überdeckung zweier Ziffern-Masken (0 = nichts gemeinsam, 1 = gleich)."""
    union = np.logical_or(a, b).sum()
    return float(np.logical_and(a, b).sum() / union) if union else 0.0


def score_change_time(samples: list[DigitSample]) -> float | None:
    """Zeitpunkt, ab dem die Ziffer der Tor-Seite den neuen Stand zeigt.

    Rückwärts gelesen, damit Einblend-Animationen und Jubel-Lücken am Anfang
    nicht stören: Die neue Ziffer ist die des letzten sichtbaren Frames, vor
    dem STABLE_FRAMES sichtbare Frames dieselbe Ziffer zeigen. Von dort geht
    es zurück, bis eine andere Ziffer kommt. Unsichtbare Frames (Jubel,
    Wiederholung) werden übersprungen. None, wenn kein stabiler Stand da ist.
    """
    vis = [s for s in samples if s.visible]
    end = None
    for i in range(len(vis) - 1, STABLE_FRAMES - 1, -1):
        if all(glyph_iou(vis[i].ink, vis[j].ink) > SAME_GLYPH_IOU
               for j in range(i - STABLE_FRAMES, i)):
            end = i
            break
    if end is None:
        return None
    new = vis[end].ink
    hit = None
    for i in range(end, -1, -1):
        if glyph_iou(vis[i].ink, new) < SAME_GLYPH_IOU:
            break
        hit = vis[i].t
    return hit


def net_time(bug_change: float) -> float:
    """Geschätzter Moment, in dem der Ball die Linie überquert."""
    return bug_change - BUG_LAG


def touching_colour(ball: tuple[float, float],
                    markers: list[tuple[str, float, float]]) -> str | None:
    """Farbe des Markers, in dessen Fuß-Zone der Ball liegt (der nächste, falls
    mehrere). markers: (Farbe, x, y) mit (x, y) = Spitze des Dreiecks."""
    bx, by = ball
    best = None
    for colour, x, y in markers:
        if abs(bx - x) < FEET_DX and y + FEET_DY[0] < by < y + FEET_DY[1]:
            d = abs(bx - x) + 0.5 * abs(by - (y + FEET_CENTRE_DY))
            if best is None or d < best[0]:
                best = (d, colour)
    return best[1] if best else None


def last_touch(touches: list[tuple[float, str]], team_colours: set[str],
               goal_t: float) -> str | None:
    """Letzte Farbe des Tor-Teams mit Ballkontakt vor goal_t - SHOT_GUARD."""
    own = [(t, c) for t, c in touches if c in team_colours and t <= goal_t - SHOT_GUARD]
    return max(own)[1] if own else None
