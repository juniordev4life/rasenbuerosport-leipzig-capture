"""SPIKE: reine Logik über Radar-Beobachtungen — Tracking, Ballbesitz, Pässe.

Keine Bildverarbeitung hier (die liegt in `radar_parser.py`), damit die Regeln
ohne Video testbar sind: `venv/bin/python -m unittest tests/test_radar_events.py`.

Koordinaten sind Radar-Pixel im 320x180-Crop. Das Radar-Spielfeld ist
292x157 px; 1 px in x entspricht grob 0,36 m (105 m / 292 px).

Regeln (bewusst einfach, die Schwellen stehen unten als Konstanten):
- Besitz-Kandidat je Frame = nächster Spieler zum Ball innerhalb OWN_RADIUS.
  Steht ein Gegner fast gleich nah (CONTEST_MARGIN), ist der Frame umkämpft
  und zählt als "kein Besitzer".
- Ein Besitz gilt erst, wenn derselbe Spieler MIN_HOLD_FRAMES in Folge vorne
  liegt (Glättung gegen Ball-im-Flug-an-Spieler-vorbei).
- Folge zweier Besitzphasen:
    gleiches Team, anderer Spieler, Ballweg >= MIN_PASS_DIST  -> "pass"
    anderes Team, Ballweg >= MIN_PASS_DIST                    -> "misplaced"
    anderes Team, Ballweg kürzer                              -> "tackle"
    Lücke mit unbrauchbaren Frames > MAX_BLIND_GAP oder Flug
    länger als MAX_FLIGHT                                     -> "unresolved"
- Zweikampf-Flackern: ein Spell kürzer als FLICKER_MAX, dessen Vorgänger und
  Nachfolger beide dem anderen Team gehören, wird verworfen (im Gedränge
  springt der nächste Spieler zum Ball sonst zwischen den Teams hin und her).
- Der Passgeber-Controller ist die häufigste Ringfarbe des Passgebers in den
  letzten RELEASE_WINDOW Sekunden vor dem Abspiel.
"""
from collections import Counter
from dataclasses import dataclass, field, asdict
import math

OWN_RADIUS = 10.0        # px: Ball so nah am Icon = Besitz-Kandidat
CONTEST_MARGIN = 3.0     # px: Gegner so viel weiter weg = trotzdem umkämpft
MIN_HOLD_FRAMES = 3      # Frames in Folge, bis ein Besitz bestätigt ist
MIN_PASS_DIST = 15.0     # px Ballweg (~5 m), ab dem ein Besitzwechsel ein Pass ist
FLICKER_MAX = 0.5        # s: kurzer Gegner-Spell zwischen zwei eigenen = Zweikampf
MAX_FLIGHT = 4.0         # s: längere Ballflüge ohne Besitzer -> unresolved
MAX_BLIND_GAP = 0.75     # s unbrauchbarer Frames, ab denen wir nichts folgern
RELEASE_WINDOW = 1.0     # s vor dem Abspiel für die Controller-Abstimmung

TRACK_MAX_STEP = 9.0     # px pro Frame (12 fps: ~3 px normal, Puffer für Sprints)
TRACK_MAX_MISSES = 6     # Frames, die ein Track ohne Treffer überlebt


@dataclass
class PlayerObs:
    x: float
    y: float
    team: str | None                # "A" (Dreiecke) / "B" (Kreise), None = offen
    controller: str | None = None   # Ringfarbe, None = weißer Rand
    tid: int | None = None          # vom Tracker vergeben


@dataclass
class FrameObs:
    t: float
    usable: bool
    ball: tuple | None
    players: list = field(default_factory=list)


@dataclass
class Possession:
    t: float
    state: str                      # "own" | "loose" | "blind"
    team: str | None = None
    owner: int | None = None        # Track-ID
    owner_xy: tuple | None = None
    controller: str | None = None


@dataclass
class PassEvent:
    kind: str                       # pass | misplaced | tackle | unresolved
    team: str
    to_team: str | None
    t_release: float
    t_receive: float | None
    controller: str | None
    from_xy: tuple
    to_xy: tuple | None
    distance: float

    def as_dict(self):
        d = asdict(self)
        d["from_xy"] = [round(v, 1) for v in self.from_xy]
        d["to_xy"] = None if self.to_xy is None else [round(v, 1) for v in self.to_xy]
        d["distance"] = round(self.distance, 1)
        d["t_release"] = round(self.t_release, 2)
        d["t_receive"] = None if self.t_receive is None else round(self.t_receive, 2)
        return d


def _dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def track_players(frames, max_step=TRACK_MAX_STEP, max_misses=TRACK_MAX_MISSES):
    """Vergibt Track-IDs je Team per gierigem Nearest-Neighbour.

    Unbrauchbare Frames lassen die Tracks altern; nach max_misses Frames ohne
    Treffer ist ein Track tot und der Spieler bekommt eine neue ID. Die
    Rückgabe sind dieselben Frames mit gesetztem `tid` (in-place).

    Beobachtungen ohne Team (Icon unter dem Ball) dürfen an jeden Track
    andocken und erben dessen Team; ohne passenden Track bleiben sie ohne
    tid/Team und zählen für den Ballbesitz nicht.
    """
    next_id = 0
    live = {}   # tid -> [team, x, y, misses]
    for f in frames:
        if not f.usable:
            for tr in live.values():
                tr[3] += 1
            live = {k: v for k, v in live.items() if v[3] <= max_misses}
            continue
        pairs = []
        for i, p in enumerate(f.players):
            for tid, (team, x, y, _m) in live.items():
                if p.team is not None and team != p.team:
                    continue
                d = math.hypot(p.x - x, p.y - y)
                if d <= max_step:
                    pairs.append((d, i, tid))
        pairs.sort()
        used_p, used_t = set(), set()
        for d, i, tid in pairs:
            if i in used_p or tid in used_t:
                continue
            used_p.add(i)
            used_t.add(tid)
            f.players[i].tid = tid
            f.players[i].team = live[tid][0]
        for i, p in enumerate(f.players):
            if i not in used_p and p.team is not None:
                p.tid = next_id
                next_id += 1
        for tid in list(live):
            if tid not in used_t:
                live[tid][3] += 1
        for p in f.players:
            if p.tid is not None:
                live[p.tid] = [p.team, p.x, p.y, 0]
        live = {k: v for k, v in live.items() if v[3] <= max_misses}
    return frames


def raw_owner(frame, radius=OWN_RADIUS, margin=CONTEST_MARGIN):
    """Besitz-Kandidat eines Frames oder None (kein Ball, keiner nah, umkämpft)."""
    if not frame.usable or frame.ball is None or not frame.players:
        return None
    players = [p for p in frame.players if p.team is not None and p.tid is not None]
    if not players:
        return None
    ranked = sorted(players, key=lambda p: _dist((p.x, p.y), frame.ball))
    best = ranked[0]
    d0 = _dist((best.x, best.y), frame.ball)
    if d0 > radius:
        return None
    for other in ranked[1:]:
        d = _dist((other.x, other.y), frame.ball)
        if d > d0 + margin:
            break
        if other.team != best.team:
            return None
    return best


def possession_timeline(frames, min_hold=MIN_HOLD_FRAMES):
    """Geglättete Besitz-Zeitreihe, ein Possession-Eintrag je Frame.

    Ein neuer Besitzer wird erst nach min_hold Frames in Folge übernommen;
    die Frames davor werden rückwirkend ihm zugeschrieben (sonst hinkt die
    Release-/Annahmezeit um min_hold Frames hinterher). Frames ohne Kandidat
    sind "loose", unbrauchbare Frames "blind".
    """
    out = []
    current = None              # (team, tid)
    pending, pending_idx = None, []
    for i, f in enumerate(frames):
        if not f.usable:
            out.append(Possession(f.t, "blind"))
            pending, pending_idx = None, []
            continue
        cand = raw_owner(f)
        if cand is None:
            out.append(Possession(f.t, "loose"))
            pending, pending_idx = None, []
            continue
        key = (cand.team, cand.tid)
        if key == current:
            out.append(Possession(f.t, "own", cand.team, cand.tid, (cand.x, cand.y),
                                  cand.controller))
            pending, pending_idx = None, []
            continue
        if key != pending:
            pending, pending_idx = key, []
        pending_idx.append(i)
        out.append(Possession(f.t, "loose"))
        if len(pending_idx) >= min_hold:
            current = key
            for j in pending_idx:
                fj = frames[j]
                pj = next(p for p in fj.players if (p.team, p.tid) == key)
                out[j] = Possession(fj.t, "own", pj.team, pj.tid, (pj.x, pj.y), pj.controller)
            pending, pending_idx = None, []
    return out


@dataclass
class Spell:
    team: str
    tid: int
    i_start: int
    i_end: int
    t_start: float
    t_end: float
    start_xy: tuple
    end_xy: tuple
    controllers: list           # (t, controller) je Frame


def spells(poss):
    """Zusammenhängende Besitzphasen (gleiches Team + Track) aus der Zeitreihe.

    Ein Spell endet nicht an loose-Frames, sondern erst, wenn ein ANDERER
    Besitzer übernimmt — Dribbling mit kurzem Ballvorlauf bleibt ein Spell.
    """
    out = []
    for i, p in enumerate(poss):
        if p.state != "own":
            continue
        if out and out[-1].team == p.team and out[-1].tid == p.owner:
            s = out[-1]
            s.i_end, s.t_end, s.end_xy = i, p.t, p.owner_xy
            s.controllers.append((p.t, p.controller))
        else:
            out.append(Spell(p.team, p.owner, i, i, p.t, p.t, p.owner_xy, p.owner_xy,
                             [(p.t, p.controller)]))
    return out


def drop_flicker(sp, max_len=FLICKER_MAX):
    """Entfernt kurze Spells des Gegners zwischen zwei Spells desselben Teams
    und verschmilzt danach angrenzende Spells desselben Tracks."""
    out = list(sp)
    changed = True
    while changed:
        changed = False
        for k in range(1, len(out) - 1):
            a, m, b = out[k - 1], out[k], out[k + 1]
            if (m.t_end - m.t_start) < max_len and a.team == b.team != m.team:
                del out[k]
                changed = True
                break
    merged = []
    for s in out:
        if merged and merged[-1].team == s.team and merged[-1].tid == s.tid:
            m = merged[-1]
            m.i_end, m.t_end, m.end_xy = s.i_end, s.t_end, s.end_xy
            m.controllers.extend(s.controllers)
        else:
            merged.append(s)
    return merged


def release_controller(spell, window=RELEASE_WINDOW):
    """Häufigste Ringfarbe kurz vor dem Abspiel; None, wenn keiner sichtbar."""
    votes = Counter(c for t, c in spell.controllers if c and t >= spell.t_end - window)
    if not votes:
        votes = Counter(c for _t, c in spell.controllers if c)
    return votes.most_common(1)[0][0] if votes else None


def _blind_time(poss, i0, i1):
    """Summe der Zeit in blind-Frames zwischen zwei Indizes (exklusiv)."""
    total = 0.0
    for j in range(i0 + 1, i1):
        if poss[j].state == "blind":
            prev_t = poss[j - 1].t
            total += poss[j].t - prev_t
    return total


def pass_events(poss, frames=None, min_pass=MIN_PASS_DIST, max_flight=MAX_FLIGHT,
                max_blind=MAX_BLIND_GAP):
    """Pass-Events aus aufeinanderfolgenden Besitzphasen (siehe Modul-Docstring)."""
    sp = drop_flicker(spells(poss))
    events = []
    for a, b in zip(sp, sp[1:]):
        if a.team == b.team and a.tid == b.tid:
            continue
        flight = b.t_start - a.t_end
        blind = _blind_time(poss, a.i_end, b.i_start)
        dist = _dist(a.end_xy, b.start_xy)
        ctrl = release_controller(a)
        if blind > max_blind or flight > max_flight:
            kind = "unresolved"
        elif a.team == b.team:
            if dist < min_pass:
                continue        # Track-Wechsel am selben Fleck, kein Pass
            kind = "pass"
        else:
            kind = "misplaced" if dist >= min_pass else "tackle"
        events.append(PassEvent(kind, a.team, b.team, a.t_end, b.t_start, ctrl,
                                a.end_xy, b.start_xy, dist))
    return events


def summarise(frames, events):
    """Kennzahlen für Report und Vergleich mit den FC-Stats."""
    n = len(frames)
    usable = sum(1 for f in frames if f.usable)
    with_ball = sum(1 for f in frames if f.usable and f.ball is not None)
    per_team = {}
    per_ctrl = {}
    for e in events:
        t = per_team.setdefault(e.team, Counter())
        t[e.kind] += 1
        if e.kind in ("pass", "misplaced"):
            c = per_ctrl.setdefault(f"{e.team}:{e.controller or '?'}", Counter())
            c[e.kind] += 1
    return {
        "frames": n,
        "usable_frames": usable,
        "usable_ratio": round(usable / n, 3) if n else 0.0,
        "ball_seen_in_usable": round(with_ball / usable, 3) if usable else 0.0,
        "per_team": {k: dict(v) for k, v in sorted(per_team.items())},
        "per_controller": {k: dict(v) for k, v in sorted(per_ctrl.items())},
    }
