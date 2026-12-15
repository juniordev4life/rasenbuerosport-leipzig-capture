"""SPIKE: liest das FC27-Radar (Minimap unten mittig) und leitet Pässe ab.

Ziel des Spikes: prüfen, ob das Radar zuverlässig genug ist, um Pässe und
Fehlpässe pro Controller (= Mensch) zu zählen. Klassische CV auf der CPU,
kein ML. Die reine Logik (Ballbesitz, Pass-Regeln, Tracking) liegt in
`radar_events.py` und ist dort getestet; hier steckt nur die Bildverarbeitung.

Radar-Geometrie (1920x1080, gemessen an game_8f4eec34, Median aus 552 Frames):
  Crop            x 800-1120, y 855-1035 (320x180) — das Radar plus Rand
  Spielfeld-Rect  x 813-1105, y 867-1024 (dunkles Rechteck = Feldgrenzen,
                  Strafräume stoßen an die linke/rechte Kante, Tore liegen
                  als weiße Balken bei x 806 / x 1112 außerhalb)
Hintergrund-Template `templates/radar/radar_bg.png` = Median-Crop ohne
Icons; der Vordergrund ist die Abweichung davon (Feldlinien fallen raus).

Icons (je ~10 px): Team A Dreiecke, Team B Kreise, Füllung = Trikotfarbe,
Rand weiß — beim gesteuerten Spieler in der Controller-Farbe. Ball = gelbes
Kreuz, liegt ÜBER dem Spieler.

Aufruf:
  venv/bin/python src/radar_parser.py <video> --out radar.json \
      [--ss 300 --t 90] [--fps 12] [--overlay overlay.mp4]
"""
import argparse
import json
import os
import subprocess
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import radar_events as rev                          # noqa: E402
from paths import TEMPLATES                         # noqa: E402

CROP_X, CROP_Y, CROP_W, CROP_H = 800, 855, 320, 180
PITCH = (13, 12, 305, 169)              # x0, y0, x1, y1 im Crop
BG_PATH = os.path.join(TEMPLATES, "radar", "radar_bg.png")

# Radar-Zustand: Korrelation der Feinstruktur (Hochpass) mit dem leeren
# Radar. Das Radar ist halb durchsichtig und je nach Hauptbild heller oder
# dunkler — die Helligkeit taugt daher nicht als Test, die eigenen Feldlinien
# schon. game_8f4eec34, 1 fps: zweigipflig, Radar sichtbar >= 0,3 (53 %),
# Replays/Wipes/Menüs <= 0,2.
LINE_SCORE_MIN = 0.3
SOLID_MAX_DIFF = 14.0       # nur noch Info: Median |crop-bg| (deckend vs. heller)
MIN_ICONS_USABLE = 16       # weniger erkannte Spieler = Frame unbrauchbar

FG_MIN = 40                 # lokaler Kontrast (max. Kanal), ab dem ein Pixel Vordergrund ist
LOCAL_BG_KSIZE = 15         # Median-Fenster für den lokalen Hintergrund (Icons ~10 px)
HOLE_MAX_AREA = 60          # Löcher bis zu dieser Fläche füllen (Kreis-Füllung ~50 px)
SHAPE_RATIO_MAX_TRI = 0.7  # Breite oberes/unteres Drittel: darunter = Dreieck
ICON_IOU_MIN = 0.5          # IoU Silhouette vs. Form-Template, ab der ein Icon zählt
NMS_DIST = 6                # px: Mindestabstand zweier Icon-Zentren
STATIC_SAME_MAX = 45        # so nah am leeren Radar = statische Linie, kein Icon
BALL_OVERLAP_MAX = 0.45     # Anteil Ballpixel in einem Treffer, ab dem er "nur Ball" ist

# Ball: gesättigtes Gelb/Orange (#ffcc00-artig). Die gelbe Controller-
# Farbe ist blasser (S ~120, H ~39) und fällt damit raus.
BALL_HSV_LO = (15, 170, 170)
BALL_HSV_HI = (32, 255, 255)
BALL_MIN_AREA = 10

# Controller-Ring: mittlere Lab-Chroma (a*, b*) der hellen Randpixel eines
# Icons. Weiße Ränder liegen je Team eng beieinander (Grünstich vom Radar);
# ein gesteuerter Spieler weicht davon ab. Referenzen = Cluster-Mediane über
# 468 brauchbare Frames von game_8f4eec34. Cyan ist auf dem Radar sehr blass
# und liegt nur ~14 Einheiten vom Weiß entfernt — der schwächste Fall.
RING_MIN_VAL = 150          # V-Schwelle für "heller Randpixel"
RING_MIN_PIXELS = 5
RING_DEV_MIN = 9.0          # Abstand zum Team-Median, ab dem ein Ring farbig ist
CONTROLLER_REFS = {"pink": (34.0, 7.0), "yellow": (-20.0, 33.0),
                   "purple": (-1.0, -14.0), "cyan": (-8.0, -4.0)}
CONTROLLER_REF_MAX = 12.0   # weiter weg von jeder Referenz -> "unknown"

# Team-Zuordnung: die Trikot-Füllfarbe (2 Cluster je Spiel) schlägt die Form,
# wenn sie eindeutig ist; sonst entscheidet die Form (Dreieck/Kreis).
FILL_CONFIDENT_RATIO = 0.5  # d_nah / d_fern darunter = Farbe eindeutig
FILL_MAX_DIST = 45.0        # Lab-Abstand zum nächsten Trikot, darüber = kein Spieler
RING_FILL_EXCL = 25.0       # Randpixel so nah an der eigenen Trikotfarbe ignorieren


def _shape_templates(size=13):
    """Gefüllte Silhouetten der Icons, gemessen am echten Radar: Dreieck 11 breit
    x 9 hoch (Spitze oben), Kreis 11 px Durchmesser."""
    c = size // 2
    disc = np.zeros((size, size), np.uint8)
    cv2.circle(disc, (c, c), 5, 1, -1)
    tri = np.zeros((size, size), np.uint8)
    pts = np.array([[c, c - 5], [c - 5, c + 4], [c + 5, c + 4]], np.int32)
    cv2.fillPoly(tri, [pts], 1)
    return {"circle": disc, "triangle": tri}


TEMPLATES_SHAPE = _shape_templates()
TPL_SIZE = 13
TPL_OFF = TPL_SIZE // 2


def _ring_masks():
    """Randbänder je Form (für die Controller-Farbe), Zentrum = Template-Mitte."""
    out = {}
    k = np.ones((3, 3), np.uint8)
    for name, t in TEMPLATES_SHAPE.items():
        band = cv2.dilate(t, k) - cv2.erode(t, k)
        out[name] = band.astype(bool)
    return out


RING_MASKS = _ring_masks()


def load_background():
    bg = cv2.imread(BG_PATH)
    if bg is None:
        raise SystemExit(f"Radar-Hintergrund fehlt: {BG_PATH}")
    return bg


def iter_crops(video, fps, ss=0.0, t=None):
    """Liefert (zeit_s, crop) — ffmpeg dekodiert und croppt, Python sieht nur 320x180."""
    cmd = ["ffmpeg", "-v", "error", "-threads", "0", "-ss", str(ss)]
    if t:
        cmd += ["-t", str(t)]
    cmd += ["-i", video, "-vf",
            f"fps={fps},crop={CROP_W}:{CROP_H}:{CROP_X}:{CROP_Y}",
            "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    n = CROP_W * CROP_H * 3
    i = 0
    try:
        while True:
            buf = proc.stdout.read(n)
            if len(buf) < n:
                break
            yield ss + i / fps, np.frombuffer(buf, np.uint8).reshape(CROP_H, CROP_W, 3)
            i += 1
    finally:
        proc.stdout.close()
        proc.wait()


INSIDE = np.zeros((CROP_H, CROP_W), bool)
INSIDE[PITCH[1]:PITCH[3] + 1, PITCH[0]:PITCH[2] + 1] = True
INSIDE_CORE = np.zeros_like(INSIDE)
INSIDE_CORE[PITCH[1] + 8:PITCH[3] - 8, PITCH[0] + 8:PITCH[2] - 8] = True

_STATIC = {}


def static_structure(bg):
    """Pixel des leeren Radars mit eigenem lokalen Kontrast (Rect-Kante,
    Feldlinien, Tor-Balken). Dort zählt ein Pixel nur als Icon, wenn er sich
    deutlich vom Template unterscheidet — sonst verschmelzen Spieler an der
    Seitenlinie mit der Rect-Kante."""
    key = id(bg)
    if key not in _STATIC:
        loc = cv2.medianBlur(bg, LOCAL_BG_KSIZE)
        m = cv2.absdiff(bg, loc).max(axis=2) >= FG_MIN * 0.6
        _STATIC[key] = cv2.dilate(m.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    return _STATIC[key]


def silhouette(crop, bg=None):
    """Binäre Icon-Silhouetten: lokaler Kontrast gegen einen Median-Hintergrund,
    kleine Löcher gefüllt (Kreise mit Trikot-Füllung nahe Rasenfarbe bleiben so
    trotzdem voll). Unabhängig vom Radar-Template, weil das Radar halb
    durchsichtig ist und das Hauptbild durchscheint."""
    c3 = cv2.medianBlur(crop, 3).copy()              # Capture-Rauschen (weiße Punkte)
    # Außerhalb des Rects liegt das Hauptbild (heller Rasen). Mit der Rect-
    # Farbe auffüllen, sonst wird die Rect-Kante selbst zu "Vordergrund".
    c3[~INSIDE] = np.median(c3[INSIDE_CORE], axis=0).astype(np.uint8)
    loc = cv2.medianBlur(c3, LOCAL_BG_KSIZE)
    fg = (cv2.absdiff(c3, loc).max(axis=2) >= FG_MIN).astype(np.uint8)
    if bg is not None:
        same = cv2.absdiff(c3, bg).max(axis=2) < STATIC_SAME_MAX
        fg[static_structure(bg) & same] = 0
    cnts, hier = cv2.findContours(fg, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if hier is not None:
        for c, h in zip(cnts, hier[0]):
            if h[3] >= 0 and cv2.contourArea(c) <= HOLE_MAX_AREA:   # inneres Loch
                cv2.drawContours(fg, [c], -1, 1, -1)
    return fg


def iou_maps(sil):
    """IoU je Position und Form: Schnitt / Vereinigung von Template und der
    Silhouette im Template-Fenster (13x13). Rückgabe auf Crop-Größe gepolstert,
    Index = Zentrum."""
    f = sil.astype(np.float32)
    win = cv2.boxFilter(f, -1, (TPL_SIZE, TPL_SIZE), normalize=False,
                        borderType=cv2.BORDER_CONSTANT)
    out = {}
    for name, t in TEMPLATES_SHAPE.items():
        inter = cv2.filter2D(f, -1, t.astype(np.float32), borderType=cv2.BORDER_CONSTANT)
        union = float(t.sum()) + win - inter
        out[name] = inter / np.maximum(union, 1.0)
    return out


_BG_HP = {}


def _highpass(img):
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
    return g - cv2.GaussianBlur(g, (0, 0), 3)


LINE_MASK = np.zeros((CROP_H, CROP_W), bool)
LINE_MASK[PITCH[1] - 8:PITCH[3] + 8, PITCH[0] - 10:PITCH[2] + 10] = True


def radar_line_score(crop, bg):
    """Normierte Korrelation der Hochpass-Struktur mit dem leeren Radar."""
    key = id(bg)
    if key not in _BG_HP:
        b = _highpass(bg)[LINE_MASK]
        _BG_HP[key] = (b - b.mean()) / b.std()
    c = _highpass(crop)[LINE_MASK]
    c = (c - c.mean()) / (c.std() + 1e-6)
    return float((c * _BG_HP[key]).mean())


def radar_diff(crop, bg):
    """Median-Abweichung im Rect-Inneren — klein = Radar deckend sichtbar."""
    x0, y0, x1, y1 = PITCH
    d = cv2.absdiff(crop[y0 + 3:y1 - 3, x0 + 3:x1 - 3], bg[y0 + 3:y1 - 3, x0 + 3:x1 - 3])
    return float(np.median(d.max(axis=2)))


def detect_ball(crop):
    """Ballposition (x, y) im Crop oder None. Größte gelbe Komponente im Rect."""
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, BALL_HSV_LO, BALL_HSV_HI)
    x0, y0, x1, y1 = PITCH
    roi = np.zeros_like(mask)
    roi[y0 - 6:y1 + 6, x0 - 8:x1 + 8] = 255      # Ball darf knapp über den Rand
    mask &= roi
    n, lab, stats, cents = cv2.connectedComponentsWithStats(mask)
    best = None
    for i in range(1, n):
        area = stats[i, cv2.CC_STAT_AREA]
        if area >= BALL_MIN_AREA and (best is None or area > stats[best, cv2.CC_STAT_AREA]):
            best = i
    if best is None:
        return None, mask
    return (float(cents[best][0]), float(cents[best][1])), mask


def _ring_pixels(crop_lab, crop_v, ball_near, x, y, shape):
    """Lab-Werte der hellen Randpixel eines Icons (N x 3, float32) oder None.
    ball_near = Ballmaske, aufgeweitet: die blassen Kanten des gelben Kreuzes
    färben sonst den Ring des Ballführers gelb."""
    r = TPL_OFF
    y0, x0 = int(y) - r, int(x) - r
    if y0 < 0 or x0 < 0 or y0 + TPL_SIZE > crop_lab.shape[0] or x0 + TPL_SIZE > crop_lab.shape[1]:
        return None
    sl = (slice(y0, y0 + TPL_SIZE), slice(x0, x0 + TPL_SIZE))
    band = RING_MASKS[shape] & (ball_near[sl] == 0) & INSIDE[sl] & (crop_v[sl] >= RING_MIN_VAL)
    if band.sum() < RING_MIN_PIXELS:
        return None
    return crop_lab[sl][band].astype(np.float32)


def ring_chroma(px, exclude_lab=None):
    """Mittlere (a*, b*) der Randpixel; Pixel nahe der eigenen Trikotfarbe
    (exclude_lab) zählen nicht — hellblaue Füllung sieht sonst aus wie Cyan."""
    if px is None:
        return None
    if exclude_lab is not None:
        px = px[np.linalg.norm(px - exclude_lab, axis=1) > RING_FILL_EXCL]
    if len(px) < RING_MIN_PIXELS:
        return None
    ab = px[:, 1:].mean(axis=0) - 128.0
    return float(ab[0]), float(ab[1])


def controller_label(ab):
    best, dist = None, 1e9
    for name, ref in CONTROLLER_REFS.items():
        d = float(np.hypot(ab[0] - ref[0], ab[1] - ref[1]))
        if d < dist:
            best, dist = name, d
    return best if dist <= CONTROLLER_REF_MAX else "unknown"


def classify_shape(sil, cx, cy, maps):
    """Dreieck vs. Kreis über das Breitenprofil der Silhouette: beim Dreieck ist
    das obere Drittel deutlich schmaler als das untere (~0,4), beim Kreis sind
    beide ähnlich (~1). Robuster als der IoU-Vergleich, weil Nachbar-Icons und
    Feldlinien beide IoUs gleich stark drücken. Fällt bei unklarer Höhe auf den
    IoU-Vergleich zurück."""
    ya, yb = max(cy - TPL_OFF, 0), min(cy + TPL_OFF + 1, sil.shape[0])
    xa, xb = max(cx - 5, 0), min(cx + 6, sil.shape[1])
    rows = sil[ya:yb, xa:xb].sum(axis=1)
    on = np.where(rows >= 2)[0]
    fallback = "circle" if maps["circle"][cy, cx] >= maps["triangle"][cy, cx] else "triangle"
    if len(on) == 0:
        return fallback
    top, bot = on[0], on[-1]
    h = bot - top + 1
    if h < 6 or h > 13:
        return fallback
    k = max(2, h // 3)
    ratio = rows[top:top + k].mean() / max(rows[bot - k + 1:bot + 1].mean(), 1.0)
    return "triangle" if ratio < SHAPE_RATIO_MAX_TRI else "circle"


def detect_players(crop, ball_mask=None, bg=None):
    """Spieler-Icons: Liste von dict(x, y, shape, score, fill_lab, ring_ab).

    Silhouette -> IoU gegen gefülltes Dreieck und gefüllten Kreis -> lokale
    Maxima -> NMS. Die Form mit der höheren IoU gewinnt. Treffer, die zum
    großen Teil aus Ballpixeln bestehen, sind das Kreuz selbst und fallen raus.
    """
    sil = silhouette(crop, bg)
    maps = iou_maps(sil)
    best = np.maximum(maps["circle"], maps["triangle"])
    dil = cv2.dilate(best, np.ones((5, 5), np.uint8))
    ys, xs = np.where((best >= ICON_IOU_MIN) & (best >= dil - 1e-6))
    cands = sorted(zip(best[ys, xs], xs, ys), reverse=True)
    x0, y0, x1, y1 = PITCH
    bm = ball_mask if ball_mask is not None else np.zeros(crop.shape[:2], np.uint8)
    picked = []
    for score, cx, cy in cands:
        if not (x0 - 4 <= cx <= x1 + 4 and y0 - 4 <= cy <= y1 + 4):
            continue
        if any((cx - p[0]) ** 2 + (cy - p[1]) ** 2 < NMS_DIST ** 2 for p in picked):
            continue
        shape = classify_shape(sil, cx, cy, maps)
        ya, xa = cy - TPL_OFF, cx - TPL_OFF
        if ya >= 0 and xa >= 0 and ya + TPL_SIZE <= bm.shape[0] and xa + TPL_SIZE <= bm.shape[1]:
            t = TEMPLATES_SHAPE[shape].astype(bool)
            inside = sil[ya:ya + TPL_SIZE, xa:xa + TPL_SIZE].astype(bool) & t
            ballpx = (bm[ya:ya + TPL_SIZE, xa:xa + TPL_SIZE] > 0) & inside
            if inside.sum() and ballpx.sum() / inside.sum() > BALL_OVERLAP_MAX:
                continue
        picked.append((int(cx), int(cy), shape, float(score)))
    lab = cv2.cvtColor(crop, cv2.COLOR_BGR2LAB)
    v = crop.max(axis=2)
    ball_near = cv2.dilate(bm, np.ones((5, 5), np.uint8))
    out = []
    for cx, cy, shape, score in picked:
        sl = (slice(max(cy - 1, 0), cy + 2), slice(max(cx - 1, 0), cx + 2))
        ball_on_fill = bool((bm[sl] > 0).any())
        fill = lab[sl].reshape(-1, 3).astype(np.float32).mean(0)
        out.append({"x": float(cx), "y": float(cy), "shape": shape, "score": round(score, 3),
                    "fill_lab": None if ball_on_fill else [round(float(c), 1) for c in fill],
                    "ring_px": _ring_pixels(lab, v, ball_near, cx, cy, shape)})
    return out


def assign_controllers(players, model=None):
    """Gesteuerte Spieler je Team: Ring-Chroma weicht vom Team-Median (= weiße
    Ränder der übrigen Spieler) um >= RING_DEV_MIN ab. Je Team und Farbe nur
    der stärkste Ausreißer — ein Controller steuert genau einen Spieler.
    Ballverdeckte Icons (Team None) werden gegen den Median aller Teams
    gemessen; ihr Ring ist oft der einzige Hinweis auf das Team."""
    fill_of = {}
    if model is not None:
        for k in (0, 1):
            fill_of[model["team"][k]] = model["centers"][k]
    for p in players:
        p["controller"] = None
        p["ring_ab"] = ring_chroma(p["ring_px"], fill_of.get(p["team"]))
    known = [p["ring_ab"] for p in players if p["team"] is not None and p["ring_ab"] is not None]
    global_med = np.median(np.array(known), axis=0) if len(known) >= 8 else None
    for team in ("A", "B", None):
        ring = [p for p in players if p["team"] == team and p["ring_ab"] is not None]
        if team is None:
            if global_med is None:
                continue
            med = global_med
        else:
            if len(ring) < 4:
                continue
            med = np.median(np.array([p["ring_ab"] for p in ring]), axis=0)
        best = {}
        for p in ring:
            dev = float(np.hypot(p["ring_ab"][0] - med[0], p["ring_ab"][1] - med[1]))
            if dev < RING_DEV_MIN:
                continue
            lab = controller_label(p["ring_ab"])
            if lab not in best or best[lab][0] < dev:
                best[lab] = (dev, p)
        for lab, (_dev, p) in best.items():
            p["controller"] = lab


def analyse_crop(t, crop, bg):
    """Ein Frame -> Rohdaten (Detektionen ohne Team-Entscheidung)."""
    diff = radar_diff(crop, bg)
    ball, bmask = detect_ball(crop)
    players = detect_players(crop, bmask, bg)
    score = radar_line_score(crop, bg)
    return {"t": t, "diff": round(diff, 1), "line": round(score, 3),
            "solid": score >= LINE_SCORE_MIN, "ball": ball, "players": players}


def fit_team_colours(raws):
    """Zwei Füllfarben-Cluster (Lab) über alle deckenden Frames; jedes Cluster
    bekommt das Team, dessen Form darin überwiegt. None, wenn zu wenig Daten
    oder beide Cluster dieselbe Form-Mehrheit haben (z.B. ähnliche Trikots)."""
    fills, shapes = [], []
    for r in raws:
        if not r["solid"]:
            continue
        for p in r["players"]:
            if p["fill_lab"] is not None:
                fills.append(p["fill_lab"])
                shapes.append(p["shape"] == "triangle")
    if len(fills) < 200:
        return None
    data = np.array(fills, np.float32)
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 50, 0.5)
    _c, labels, centers = cv2.kmeans(data, 2, None, crit, 3, cv2.KMEANS_PP_CENTERS)
    labels = labels.ravel()
    shapes = np.array(shapes)
    tri_share = [shapes[labels == k].mean() for k in (0, 1)]
    if (tri_share[0] > 0.5) == (tri_share[1] > 0.5):
        return None
    team = ["A" if s > 0.5 else "B" for s in tri_share]
    return {"centers": centers, "team": team, "tri_share": [round(float(s), 3) for s in tri_share]}


def assign_teams(raw, model):
    """Team je Detektion: Füllfarbe, wenn eindeutig, sonst Form. Liegt der
    Ball auf der Füllung, bleibt das Team offen (None) — die Form ist dann
    unzuverlässig (Kreuz + Dreieck sieht aus wie ein Kreis); der Tracker
    oder die Ringfarbe klären es. Füllfarben weit weg von beiden Trikots sind
    keine Spieler (Hauptbild scheint durch) und fallen raus."""
    keep = []
    for p in raw["players"]:
        by_shape = "A" if p["shape"] == "triangle" else "B"
        p["team"], p["team_src"] = by_shape, "shape"
        if model is None:
            keep.append(p)
            continue
        if p["fill_lab"] is None:
            p["team"], p["team_src"] = None, "ball"
            keep.append(p)
            continue
        d = np.linalg.norm(model["centers"] - np.array(p["fill_lab"], np.float32), axis=1)
        k = int(np.argmin(d))
        if d[k] > FILL_MAX_DIST:
            continue
        if d[k] / max(d[1 - k], 1e-6) <= FILL_CONFIDENT_RATIO:
            p["team"], p["team_src"] = model["team"][k], "fill"
        keep.append(p)
    raw["players"] = keep


def calibrate_controllers(raws):
    """Jede Controller-Farbe gehört zu genau einem Team: dem, bei dem sie im
    Spiel am häufigsten auftaucht. Treffer derselben Farbe beim anderen Team
    sind Fehllesungen (Trikot-/Ball-Farbsaum) und werden verworfen; bei
    ballverdeckten Icons (Team None) legt die Farbe das Team fest.
    Rückgabe: {farbe: team} plus Zählung."""
    counts = {}
    for r in raws:
        for p in r["players"]:
            if p["controller"] and p["controller"] != "unknown" and p["team"]:
                c = counts.setdefault(p["controller"], {"A": 0, "B": 0})
                c[p["team"]] += 1
    owner = {lab: max(c, key=c.get) for lab, c in counts.items()}
    for r in raws:
        for p in r["players"]:
            lab = p["controller"]
            if not lab or lab not in owner:
                continue
            if p["team"] is None:
                p["team"], p["team_src"] = owner[lab], "ring"
            elif p["team"] != owner[lab]:
                p["controller"] = None
    return {"owner": owner, "counts": counts}


def to_observation(raw):
    usable = raw["solid"] and len(raw["players"]) >= MIN_ICONS_USABLE
    return rev.FrameObs(
        t=raw["t"], usable=usable, ball=raw["ball"],
        players=[rev.PlayerObs(p["x"], p["y"], p["team"], p["controller"])
                 for p in raw["players"]])


def scan(video, fps=12, ss=0.0, t=None, team_model=None):
    """Zwei Durchgänge: erst alle Detektionen, dann Team-Farbmodell, Teams,
    Controller und FrameObs. team_model kann aus einem längeren Lauf kommen."""
    bg = load_background()
    raws = [analyse_crop(ts, crop, bg) for ts, crop in iter_crops(video, fps, ss, t)]
    model = team_model or fit_team_colours(raws)
    for r in raws:
        assign_teams(r, model)
        assign_controllers(r["players"], model)
    ctrl = calibrate_controllers(raws)
    if model is not None:
        model = dict(model, controllers=ctrl)
    return [to_observation(r) for r in raws], raws, model


# ---------------------------------------------------------------- Overlay
TEAM_COL = {"A": (0, 165, 255), "B": (255, 0, 255), None: (255, 255, 255)}  # A orange, B magenta
CTRL_BGR = {"yellow": (0, 230, 255), "cyan": (255, 230, 0), "pink": (180, 60, 255),
            "purple": (255, 80, 150)}


def render_overlay(video, frames, raw, events, poss, out_path, fps, ss, t, scale=3):
    """Debug-Video: links Radar-Crop roh, rechts mit Detektionen, unten Event-Log."""
    bg = load_background()
    W, H = CROP_W * scale, CROP_H * scale
    panel_h = 170
    writer = cv2.VideoWriter(out_path + ".tmp.mp4", cv2.VideoWriter_fourcc(*"mp4v"), fps,
                             (W * 2, H + panel_h))
    ev_by_t = sorted(events, key=lambda e: e.t_release)
    shown = []
    for k, (ts, crop) in enumerate(iter_crops(video, fps, ss, t)):
        if k >= len(frames):
            break
        f, d, pz = frames[k], raw[k], poss[k]
        left = cv2.resize(crop, (W, H), interpolation=cv2.INTER_NEAREST)
        right = cv2.resize(crop, (W, H), interpolation=cv2.INTER_NEAREST)
        right = cv2.addWeighted(right, 0.55, np.zeros_like(right), 0.45, 0)
        for p in d["players"]:
            cx, cy = int(p["x"] * scale), int(p["y"] * scale)
            team = p["team"]
            col = TEAM_COL[team]
            if team != "A":
                cv2.circle(right, (cx, cy), 13, col, 2)
            else:
                pts = np.array([[cx, cy - 15], [cx - 14, cy + 11], [cx + 14, cy + 11]], np.int32)
                cv2.polylines(right, [pts], True, col, 2)
            if p.get("controller"):
                cv2.circle(right, (cx, cy), 20, CTRL_BGR.get(p["controller"], (255, 255, 255)), 3)
        if f.ball:
            bx, by = int(f.ball[0] * scale), int(f.ball[1] * scale)
            cv2.drawMarker(right, (bx, by), (0, 255, 255), cv2.MARKER_CROSS, 26, 3)
        if pz.owner is not None:
            ox, oy = int(pz.owner_xy[0] * scale), int(pz.owner_xy[1] * scale)
            cv2.circle(right, (ox, oy), 28, (0, 0, 255) if pz.team == "A" else (255, 0, 255), 2)
            if f.ball:
                cv2.line(right, (ox, oy), (bx, by), (0, 0, 255), 1)
        # Status
        state = "OK" if f.usable else ("NO RADAR" if not d["solid"] else "FEW ICONS")
        poss_txt = f"poss: {pz.team or '-'} #{pz.owner if pz.owner is not None else '-'}" \
                   f" ctrl={pz.controller or '-'}"
        cv2.putText(right, f"{ts:7.2f}s {state} line={d['line']} n={len(d['players'])}",
                    (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
        cv2.putText(right, poss_txt, (8, 46), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
        panel = np.zeros((panel_h, W * 2, 3), np.uint8)
        while ev_by_t and ev_by_t[0].t_receive <= ts:
            shown.append(ev_by_t.pop(0))
        for j, e in enumerate(reversed(shown[-6:])):
            col = (80, 255, 80) if e.kind == "pass" else (60, 60, 255) if e.kind == "misplaced" \
                else (200, 200, 200)
            txt = (f"{e.t_release:7.2f}s  {e.kind.upper():10s} team {e.team}  "
                   f"ctrl={e.controller or '?':7s} dist={e.distance:5.1f}px  -> {e.to_team}")
            cv2.putText(panel, txt, (10, 26 + j * 25), cv2.FONT_HERSHEY_SIMPLEX, 0.6,
                        col if j else tuple(min(255, c + 0) for c in col), 2 if j == 0 else 1)
        if shown and ts - shown[-1].t_receive < 1.0:
            cv2.putText(right, shown[-1].kind.upper(), (W - 230, H - 20),
                        cv2.FONT_HERSHEY_SIMPLEX, 1.2,
                        (80, 255, 80) if shown[-1].kind == "pass" else (60, 60, 255), 3)
        writer.write(np.vstack([np.hstack([left, right]), panel]))
    writer.release()
    # mp4v -> h264, damit es überall abspielt
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", out_path + ".tmp.mp4", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", "-crf", "20", out_path], check=True)
    os.remove(out_path + ".tmp.mp4")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("video")
    ap.add_argument("--fps", type=float, default=12)
    ap.add_argument("--ss", type=float, default=0.0)
    ap.add_argument("--t", type=float, default=None)
    ap.add_argument("--out", default=None, help="JSON mit Frames-Statistik + Events")
    ap.add_argument("--overlay", default=None, help="Debug-Overlay-Video (mp4)")
    args = ap.parse_args()

    frames, raw, model = scan(args.video, args.fps, args.ss, args.t)
    tracked = rev.track_players(frames)
    poss = rev.possession_timeline(tracked)
    events = rev.pass_events(poss, tracked)
    summary = rev.summarise(frames, events)
    summary["team_model"] = None if model is None else {
        "tri_share": model["tri_share"], "team": model["team"],
        "controllers": model.get("controllers")}
    print(json.dumps(summary, indent=2))
    if args.out:
        with open(args.out, "w") as fh:
            json.dump({"video": os.path.basename(args.video), "fps": args.fps, "ss": args.ss,
                       "summary": summary,
                       "frame_stats": [{"t": round(f.t, 3), "usable": f.usable,
                                        "diff": d["diff"], "line": d["line"], "n": len(d["players"]),
                                        "ball": f.ball is not None,
                                        "controllers": sorted(p["controller"] for p in d["players"]
                                                              if p.get("controller"))}
                                       for f, d in zip(frames, raw)],
                       "events": [e.as_dict() for e in events],
                       # Besitz je Frame: A/B, "-" = loose, "x" = blind (für marker_parser)
                       "possession": "".join(p.team if p.state == "own" else
                                             ("x" if p.state == "blind" else "-")
                                             for p in poss)}, fh, indent=1)
    if args.overlay:
        render_overlay(args.video, frames, raw, events, poss, args.overlay, args.fps,
                       args.ss, args.t)


if __name__ == "__main__":
    main()
