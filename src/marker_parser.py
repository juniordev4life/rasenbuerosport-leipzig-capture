"""SPIKE: Controller-Marker im Hauptbild (farbige Dreiecke über den Spielern).

Folge-Spike zu `radar_parser.py` (docs/RADAR_SPIKE.md): Das Radar ist für
Pässe pro Mensch zu grob, und gerade beim Ballführer liegt dort der Ring
unter dem Ballkreuz. Die Marker im Hauptbild sind größer, immer frei und
auch dann sichtbar, wenn das Radar ausgeblendet ist.

Zwei Marker-Typen (gemessen an game_8f4eec34, 1920x1080):
  groß   ~18x16 px, Spitze unten, satte Füllung in der Controller-Farbe,
         schwarzer Rand — genau einer je Mensch, über dem gesteuerten Spieler
  klein  ~13x11 px, blasse/weiße Mitte, farbiger Rand, ohne schwarzen Rand —
         vermutlich der Hinweis auf den nächsten Wechsel-Kandidaten
Der Spike zählt nur die großen.

Aufruf:
  venv/bin/python src/marker_parser.py <video> --out markers.json \
      [--ss 300 --t 90] [--fps 10] [--overlay overlay.mp4]
"""
import argparse
import json
import os
import subprocess
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import marker_events as mev                         # noqa: E402

W, H = 1920, 1080

# Füllfarben der großen Marker (OpenCV-HSV, H 0-180). Rasen liegt bei
# H ~42 / S ~177 / V ~134; Napoli-Hellblau bei H ~95 / S ~103 / V ~176 —
# deshalb Cyan nur mit hohem V, und immer Form + schwarzer Rand dazu.
COLOURS = {
    "yellow": ((22, 150, 200), (36, 255, 255)),
    "cyan": ((88, 70, 220), (104, 200, 255)),
    "pink": ((155, 140, 170), (175, 255, 255)),
    "purple": ((112, 60, 130), (132, 190, 235)),
}

AREA_MIN, AREA_MAX = 35, 400          # px Füllfläche (Marker-Füllung ~60-85 px)
BOX_W = (8, 26)                       # Bounding-Box-Breite (Füllung ~11 px)
BOX_H = (7, 24)
TOP_BOTTOM_MIN = 1.8                  # Breite oberes / unteres Drittel (Spitze unten)
FILL_RATIO = (0.35, 0.75)             # Fläche / Bounding-Box (Dreieck ~0,5)
OUTLINE_DARK_V = 70                   # V darunter = schwarzer Rand
OUTLINE_MIN_FRAC = 0.15               # Anteil dunkler Pixel im Ring (echt 0,23-0,44, Trikot ~0,0)

# HUD-Bereiche, in denen nie ein Marker steht (x0, y0, x1, y1)
EXCLUDE = [
    (80, 40, 310, 150),        # Spielstand + Uhr
    (1720, 40, 1840, 140),     # LIVE-Logo
    (0, 940, 460, 1080),       # HUD unten links
    (1460, 940, 1920, 1080),   # HUD unten rechts
    (790, 850, 1130, 1045),    # Radar
]


def iter_frames(video, fps, ss=0.0, t=None):
    cmd = ["ffmpeg", "-v", "error", "-threads", "0", "-ss", str(ss)]
    if t:
        cmd += ["-t", str(t)]
    cmd += ["-i", video, "-vf", f"fps={fps}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, bufsize=W * H * 3 * 2)
    n = W * H * 3
    i = 0
    try:
        while True:
            buf = proc.stdout.read(n)
            if len(buf) < n:
                break
            yield ss + i / fps, np.frombuffer(buf, np.uint8).reshape(H, W, 3)
            i += 1
    finally:
        proc.stdout.close()
        proc.wait()


_EXCL = np.ones((H, W), np.uint8)
for _x0, _y0, _x1, _y1 in EXCLUDE:
    _EXCL[_y0:_y1, _x0:_x1] = 0


def _shape_ok(comp):
    """Dreieck mit Spitze nach unten: obere Zeilen deutlich breiter als untere."""
    h, w = comp.shape
    if not (BOX_W[0] <= w <= BOX_W[1] and BOX_H[0] <= h <= BOX_H[1]):
        return False
    ratio = comp.sum() / float(w * h)
    if not (FILL_RATIO[0] <= ratio <= FILL_RATIO[1]):
        return False
    rows = comp.sum(axis=1).astype(np.float32)
    k = max(2, h // 3)
    return rows[:k].mean() >= TOP_BOTTOM_MIN * max(rows[-k:].mean(), 1.0)


def detect_markers(frame):
    """Große Controller-Marker: Liste dict(colour, x, y, w, h, outline).

    x, y = Spitze des Dreiecks (zeigt auf den Kopf des Spielers).
    """
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    v = hsv[:, :, 2]
    out = []
    for name, (lo, hi) in COLOURS.items():
        mask = cv2.inRange(hsv, lo, hi) & _EXCL
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
        n, lab, stats, _c = cv2.connectedComponentsWithStats(mask)
        for i in range(1, n):
            x, y, w, h, area = stats[i]
            if not (AREA_MIN <= area <= AREA_MAX):
                continue
            comp = (lab[y:y + h, x:x + w] == i).astype(np.uint8)
            if not _shape_ok(comp):
                continue
            # schwarzer Rand: Ring 1-3 px um die Füllung
            ya, yb, xa, xb = max(y - 3, 0), min(y + h + 3, H), max(x - 3, 0), min(x + w + 3, W)
            full = np.zeros((yb - ya, xb - xa), np.uint8)
            full[y - ya:y - ya + h, x - xa:x - xa + w] = comp
            ring = cv2.dilate(full, np.ones((5, 5), np.uint8)) - full
            frac = float((v[ya:yb, xa:xb][ring > 0] < OUTLINE_DARK_V).mean())
            if frac < OUTLINE_MIN_FRAC:
                continue
            tip_x = float(x + np.mean(np.where(comp[-1])[0])) if comp[-1].any() else x + w / 2
            out.append({"colour": name, "x": round(tip_x, 1), "y": float(y + h),
                        "w": int(w), "h": int(h), "outline": round(frac, 2)})
    return out


def scan(video, fps=10, ss=0.0, t=None):
    return [mev.MarkerFrame(ts, [mev.Marker(m["colour"], m["x"], m["y"]) for m in detect_markers(f)])
            for ts, f in iter_frames(video, fps, ss, t)]


BGR = {"yellow": (0, 230, 255), "cyan": (255, 230, 0), "pink": (180, 60, 255),
       "purple": (200, 80, 120)}


def render_overlay(video, frames, switches, out_path, fps, ss, t, scale=0.5):
    """Debug-Video: halbe Auflösung, Kreis um jeden Marker, Wechsel-Log unten."""
    ow, oh = int(W * scale), int(H * scale)
    panel = 130
    tmp = out_path + ".tmp.mp4"
    writer = cv2.VideoWriter(tmp, cv2.VideoWriter_fourcc(*"mp4v"), fps, (ow, oh + panel))
    pending = sorted(switches, key=lambda s: s.t)
    shown = []
    for k, (ts, frame) in enumerate(iter_frames(video, fps, ss, t)):
        if k >= len(frames):
            break
        img = cv2.resize(frame, (ow, oh), interpolation=cv2.INTER_AREA)
        for m in frames[k].markers:
            c = (int(m.x * scale), int(m.y * scale))
            cv2.circle(img, (c[0], c[1] - 5), 14, BGR[m.colour], 2)
            cv2.putText(img, m.colour, (c[0] + 14, c[1] - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.45,
                        BGR[m.colour], 1)
        cv2.putText(img, f"{ts:7.2f}s markers={len(frames[k].markers)}", (10, 24),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
        while pending and pending[0].t <= ts:
            shown.append(pending.pop(0))
        bar = np.zeros((panel, ow, 3), np.uint8)
        for j, s in enumerate(reversed(shown[-5:])):
            cv2.putText(bar, f"{s.t:7.2f}s SWITCH {s.colour:7s} jump={s.distance:5.0f}px",
                        (10, 24 + j * 24), cv2.FONT_HERSHEY_SIMPLEX, 0.55,
                        BGR[s.colour], 2 if j == 0 else 1)
        writer.write(np.vstack([img, bar]))
    writer.release()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", tmp, "-c:v", "libx264", "-crf", "26",
                    "-pix_fmt", "yuv420p", out_path], check=True)
    os.remove(tmp)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("video")
    ap.add_argument("--fps", type=float, default=10)
    ap.add_argument("--ss", type=float, default=0.0)
    ap.add_argument("--t", type=float, default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--overlay", default=None)
    args = ap.parse_args()
    frames = scan(args.video, args.fps, args.ss, args.t)
    switches = mev.switch_events(frames)
    summary = mev.summarise(frames, switches)
    print(json.dumps(summary, indent=2))
    if args.out:
        with open(args.out, "w") as fh:
            json.dump({"video": os.path.basename(args.video), "fps": args.fps, "ss": args.ss,
                       "summary": summary,
                       "frames": [{"t": round(f.t, 2),
                                   "m": [[m.colour, m.x, m.y] for m in f.markers]} for f in frames],
                       "switches": [s.as_dict() for s in switches]}, fh)
    if args.overlay:
        render_overlay(args.video, frames, switches, args.overlay, args.fps, args.ss, args.t)


if __name__ == "__main__":
    main()
