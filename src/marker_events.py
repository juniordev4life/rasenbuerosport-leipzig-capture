"""SPIKE: reine Logik über Controller-Marker — Spur je Farbe, Wechsel-Events.

Ein Mensch steuert immer genau einen Spieler; sein Marker wandert mit dem
Spieler mit (kleine Schritte von Frame zu Frame). Wechselt die Steuerung auf
einen anderen Spieler — per Pass/Auto-Switch oder per Hand (L1/LB) —, springt
der Marker. Diese Sprünge sind die Kandidaten für Pass-Ereignisse.

Koordinaten in Pixeln des 1920x1080-Hauptbilds. Kamerabewegung verschiebt
alle Marker gleichzeitig; das fängt die Schwelle (JUMP_MIN) hier nur grob ab.

Test: venv/bin/python -m unittest tests/test_marker_events.py
"""
from collections import Counter
from dataclasses import dataclass, field, asdict
import math

JUMP_MIN = 90.0        # px zwischen zwei Sichtungen: darüber = anderer Spieler
MAX_GAP = 1.0          # s ohne Sichtung, nach denen kein Sprung mehr gefolgert wird
MIN_STABLE = 3         # Sichtungen in Folge am neuen Ort, bis ein Wechsel zählt


@dataclass
class Marker:
    colour: str
    x: float
    y: float


@dataclass
class MarkerFrame:
    t: float
    markers: list = field(default_factory=list)


@dataclass
class Switch:
    colour: str
    t: float               # erste Sichtung am neuen Ort
    from_xy: tuple
    to_xy: tuple
    distance: float

    def as_dict(self):
        d = asdict(self)
        d["from_xy"] = [round(v) for v in self.from_xy]
        d["to_xy"] = [round(v) for v in self.to_xy]
        d["distance"] = round(self.distance, 1)
        d["t"] = round(self.t, 2)
        return d


def _dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def pick_per_colour(frame, last):
    """Je Farbe eine Sichtung: bei mehreren die nächste zur letzten Position
    (Fehltreffer auf Trikots/Banden), sonst die erste."""
    out = {}
    by = {}
    for m in frame.markers:
        by.setdefault(m.colour, []).append(m)
    for col, ms in by.items():
        if col in last and len(ms) > 1:
            ms = sorted(ms, key=lambda m: _dist((m.x, m.y), last[col][1]))
        out[col] = (ms[0].x, ms[0].y)
    return out


def switch_events(frames, jump=JUMP_MIN, max_gap=MAX_GAP, min_stable=MIN_STABLE):
    """Sprünge je Farbe. Ein Sprung zählt erst, wenn der Marker min_stable
    Sichtungen in Folge am neuen Ort bleibt (einzelne Fehltreffer springen
    hin und zurück)."""
    last = {}          # colour -> (t, xy) letzte bestätigte Position
    cand = {}          # colour -> [t0, from_xy, [xy...]]
    events = []
    for f in frames:
        seen = pick_per_colour(f, last)
        for col, xy in seen.items():
            if col not in last or f.t - last[col][0] > max_gap:
                last[col] = (f.t, xy)
                cand.pop(col, None)
                continue
            if _dist(xy, last[col][1]) < jump:
                last[col] = (f.t, xy)
                cand.pop(col, None)
                continue
            c = cand.get(col)
            if c and _dist(xy, c[2][-1]) < jump:
                c[2].append(xy)
            else:
                cand[col] = c = [f.t, last[col][1], [xy]]
            if len(c[2]) >= min_stable:
                events.append(Switch(col, c[0], c[1], c[2][0], _dist(c[1], c[2][0])))
                last[col] = (f.t, xy)
                cand.pop(col)
    return events


def summarise(frames, switches):
    n = len(frames)
    active = [f for f in frames if f.markers]
    per = Counter(m.colour for f in active for m in {m.colour: m for m in f.markers}.values())
    dup = Counter(m.colour for f in active for m in f.markers)
    return {
        "frames": n,
        "frames_with_marker": len(active),
        "presence_in_active": {c: round(v / len(active), 3) for c, v in sorted(per.items())}
        if active else {},
        "detections_per_presence": {c: round(dup[c] / per[c], 2) for c in sorted(per)},
        "switches": dict(Counter(s.colour for s in switches)),
    }
