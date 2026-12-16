"""SPIKE: Tore pro Mensch — genauer Torzeitpunkt + Schütze per Controller-Marker.

Eingaben:
  - goals.json aus build_score_timeline.py (Stand + Seite je Tor, gelesen an
    der Anstoß-Tafel, also 15–25 s nach dem Tor)
  - markers.json aus marker_parser.py (Marker je Frame, 10 fps)

Je Tor:
  1. Ziffern-Zelle der Tor-Seite im Spielstand-Bug oben links lesen (10 fps,
     Fenster vorige Tafel .. diese Tafel) -> Wechsel-Zeitpunkt
     (goal_events.score_change_time), minus BUG_LAG = Ball über der Linie.
  2. EXPERIMENTELL: 3 s davor Ball-Kandidaten suchen (weißer runder Fleck mit
     Rasen drumherum) und dem Marker zuordnen, in dessen Fuß-Zone er liegt.
     Letzter Kontakt des Tor-Teams = Schütze. Trifft an 9 Toren nur 5/9 —
     der Ball-Detektor findet auch Stutzen, Schuhe und Werbung.

Nur Skin cross_nation vermessen (Spielstand-Bug oben links).

Aufruf:
  venv/bin/python src/goal_parser.py <video> --goals goals.json \
      --markers markers.json --owner yellow=home,purple=home,cyan=away,pink=away \
      [--out goals_scorers.json]
"""
import argparse
import json
import os
import subprocess
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import goal_events as gev                           # noqa: E402

W, H = 1920, 1080
FPS = 10

# Spielstand-Bug (cross_nation): beide Ziffern übereinander, Heim oben.
DIGITS_X, DIGITS_Y, DIGITS_W, DIGITS_H = 255, 60, 34, 48
INK_V_MAX = 110             # dunkle Ziffer auf weißer Box
BOX_MEDIAN_MIN = 220        # Zelle überwiegend weiß = Bug sichtbar
INK_FRACTION = (0.06, 0.45)  # je Hälfte; schließt leere/grüne/weiße Flächen aus
WINDOW_MAX = 60.0           # s vor der Tafel, in denen der Wechsel gesucht wird

# Ball-Kandidaten (Hauptbild, Weitwinkel-Kamera): Ball ~9x8 px, Fläche ~48.
BALL_V_MIN, BALL_S_MAX = 190, 70
BALL_BOX = (5, 14)          # px Breite/Höhe
BALL_AREA = (15, 110)
BALL_ASPECT = (0.7, 1.4)
BALL_FILL_MIN = 0.5
BALL_RING_GREEN_MIN = 0.7   # Anteil Rasen-Pixel im Ring um den Fleck
BALL_Y_RANGE = (120, 930)   # ohne Bande oben und HUD unten
SHOT_WINDOW = 3.0           # s vor dem Torzeitpunkt


def _ffmpeg_gray(video, t0, dur, crop):
    x, y, w, h = crop
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", f"{t0:.2f}", "-t", f"{dur:.2f}", "-i", video,
         "-vf", f"fps={FPS},crop={w}:{h}:{x}:{y},format=gray", "-f", "rawvideo", "-"],
        capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, h, w)


def _ffmpeg_bgr(video, t0, dur):
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", f"{t0:.2f}", "-t", f"{dur:.2f}", "-i", video,
         "-vf", f"fps={FPS}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
        capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, H, W, 3)


def digit_samples(video, t0, t1, side):
    """Ziffern-Zelle der Seite ('home'/'away') als DigitSample-Liste."""
    cells = _ffmpeg_gray(video, t0, t1 - t0, (DIGITS_X, DIGITS_Y, DIGITS_W, DIGITS_H))
    half = DIGITS_H // 2
    out = []
    for k, cell in enumerate(cells):
        top, bottom = cell[:half] < INK_V_MAX, cell[half:] < INK_V_MAX
        visible = (np.median(cell) > BOX_MEDIAN_MIN
                   and all(INK_FRACTION[0] < m.mean() < INK_FRACTION[1] for m in (top, bottom)))
        out.append(gev.DigitSample(t0 + k / FPS, bool(visible), top if side == "home" else bottom))
    return out


_K_IN, _K_OUT = np.ones((3, 3), np.uint8), np.ones((9, 9), np.uint8)


def ball_candidates(img):
    """Weiße, runde, kleine Flecken mit Rasen drumherum -> [(x, y)]."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    white = ((hsv[..., 2] > BALL_V_MIN) & (hsv[..., 1] < BALL_S_MAX)).astype(np.uint8)
    green = (hsv[..., 0] >= 30) & (hsv[..., 0] <= 90) & (hsv[..., 1] > 60)
    n, lab, st, cen = cv2.connectedComponentsWithStats(white)
    out = []
    for i in range(1, n):
        x, y, w, h, a = st[i]
        if not (BALL_BOX[0] <= w <= BALL_BOX[1] and BALL_BOX[0] <= h <= BALL_BOX[1]):
            continue
        if not (BALL_AREA[0] <= a <= BALL_AREA[1] and BALL_ASPECT[0] <= w / h <= BALL_ASPECT[1]):
            continue
        if a / (w * h) < BALL_FILL_MIN or not (BALL_Y_RANGE[0] <= y <= BALL_Y_RANGE[1]):
            continue
        x0, y0 = max(0, x - 5), max(0, y - 5)
        blob = (lab[y0:y + h + 5, x0:x + w + 5] == i).astype(np.uint8)
        ring = cv2.dilate(blob, _K_OUT) & (1 - cv2.dilate(blob, _K_IN))
        g = green[y0:y + h + 5, x0:x + w + 5][ring > 0]
        if g.size and g.mean() >= BALL_RING_GREEN_MIN:
            out.append((float(cen[i][0]), float(cen[i][1])))
    return out


def scorer_touches(video, goal_t, markers_by_t):
    """Ballkontakte je Frame in [goal_t - SHOT_WINDOW, goal_t] -> [(t, Farbe)]."""
    t0 = goal_t - SHOT_WINDOW
    touches = []
    for k, img in enumerate(_ffmpeg_bgr(video, t0, SHOT_WINDOW + 0.3)):
        t = round(t0 + k / FPS, 1)
        ms = markers_by_t.get(t, [])
        for b in ball_candidates(img):
            c = gev.touching_colour(b, [tuple(m) for m in ms])
            if c:
                touches.append((t, c))
    return touches


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--goals", required=True, help="goals.json aus build_score_timeline.py")
    ap.add_argument("--markers", required=True, help="markers.json aus marker_parser.py")
    ap.add_argument("--owner", required=True, help="Farbe=Seite, z.B. yellow=home,cyan=away")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    owner = dict(kv.split("=") for kv in args.owner.split(","))
    goals = [g for g in json.load(open(args.goals)) if g.get("type", "goal") == "goal"]
    mk = json.load(open(args.markers))
    by_t = {round(f["t"], 1): f["m"] for f in mk["frames"]}

    out, prev_board = [], 0.0
    for g in goals:
        board = float(g["videoSecond"])
        t0 = max(prev_board + 1, board - WINDOW_MAX)
        prev_board = board
        change = gev.score_change_time(digit_samples(args.video, t0, board, g["scoredBy"]))
        entry = {**g, "bugChange": change, "netTime": None, "timeSource": None,
                 "scorerColour": None}
        net = None
        if change is not None:
            net, entry["timeSource"] = gev.net_time(change), "bug"
        elif g.get("goalMoment") is not None:
            net, entry["timeSource"] = gev.board_net_time(float(g["goalMoment"])), "board"
        if net is not None:
            team = {c for c, side in owner.items() if side == g["scoredBy"]}
            touches = scorer_touches(args.video, net, by_t)
            entry.update(netTime=round(net, 1),
                         scorerColour=gev.last_touch(touches, team, net))
        print(f"{g['score']:>5} {g['scoredBy']:4} Tafel {board:6.1f}s  Bug {change}  "
              f"Tor {entry['netTime']} ({entry['timeSource']})  "
              f"Schütze {entry['scorerColour']}")
        out.append(entry)
    if args.out:
        with open(args.out, "w") as f:
            json.dump(out, f, indent=1)


if __name__ == "__main__":
    main()
