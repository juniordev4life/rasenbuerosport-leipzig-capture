"""Prueft, dass read_score (build_score_timeline, Profil cross_nation) jede
eingecheckte FC27-Tafel in samples/cross_nation_boards/ richtig liest.

Hintergrund (2026-12-16): Die alten Templates lasen eine Gast-3 als 0 und
kannten keine 4 -> in game_8f4eec34 (Endstand 4:3) fehlten 3:3 und 4:3.
Ausserdem: Eine Ziffer ohne Template (8, 9) darf nie als ANDERE Ziffer gelesen
werden, wenn ihr Template fehlt — geprueft per Leave-one-out an echten Ziffern.

Aufruf: venv/bin/python tests/test_cross_nation_board.py
"""
import importlib
import os
import re
import sys
import tempfile

import cv2
import numpy as np

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "src"))
SAMPLES = os.path.join(ROOT, "samples", "cross_nation_boards")
ORIGIN = (700, 860)  # Lage des Sample-Streifens im 1920x1080-Frame

# build_score_timeline ist ein Skript: beim Import laeuft es ueber FRAMES_DIR.
# Leerer Ordner + Ausgaben ins Temp-Verzeichnis -> nur die Funktionen bleiben.
TMP = tempfile.mkdtemp()
os.environ.update({
    "HUD_PROFILE": "cross_nation",
    "FRAMES_DIR": TMP,
    "SCORE_TIMELINE_OUT": os.path.join(TMP, "timeline.json"),
    "GOALS_OUT": os.path.join(TMP, "goals.json"),
})
_stdout = sys.stdout
sys.stdout = open(os.devnull, "w")
try:
    bst = importlib.import_module("build_score_timeline")
finally:
    sys.stdout.close()
    sys.stdout = _stdout

FAILED = []


def check(condition, label):
    print(f"  {'ok  ' if condition else 'FAIL'} — {label}")
    if not condition:
        FAILED.append(label)


def frame_from(sample):
    """Sample-Streifen in einen vollen 1080p-Frame setzen (Rest schwarz)."""
    frame = np.zeros((1080, 1920, 3), np.uint8)
    h, w = sample.shape[:2]
    frame[ORIGIN[1]:ORIGIN[1] + h, ORIGIN[0]:ORIGIN[0] + w] = sample
    return frame


samples = []
for fn in sorted(os.listdir(SAMPLES)):
    m = re.search(r"_(\d+)-(\d+)\.png$", fn)
    if m:
        samples.append((fn, frame_from(cv2.imread(os.path.join(SAMPLES, fn))), int(m.group(1)), int(m.group(2))))

print(f"T1: read_score liest alle {len(samples)} FC27-Tafeln")
check(len(samples) >= 30, f"genug Samples ({len(samples)})")
for fn, frame, h, a in samples:
    got = bst.read_score(frame)
    check(got == (h, a), f"{fn}: erwartet {h}:{a}, gelesen {got}")

print("T2: die Tafeln aus dem Bug-Report")
by_name = {fn: frame for fn, frame, _h, _a in samples}
check(bst.read_score(by_name["8f4eec34_08805ds_3-3.png"]) == (3, 3), "8f4eec34 3:3 (vorher 3:0)")
check(bst.read_score(by_name["8f4eec34_09235ds_4-3.png"]) == (4, 3), "8f4eec34 4:3 (vorher nicht gelesen)")
check(bst.read_score(by_name["73cc5e91_09805ds_2-3.png"]) == (2, 3), "73cc5e91 2:3 (vorher 2:0)")

print("T3: Templates fuer 0-7 auf beiden Seiten")
home_t, away_t = bst._load_templates(bst.PROFILE["score"]["templates"])
check(sorted(home_t) == list(range(8)), f"home {sorted(home_t)}")
check(sorted(away_t) == list(range(8)), f"away {sorted(away_t)}")

print("T4: fehlt das Template einer Ziffer, wird sie nicht als andere gelesen")
sc = bst.PROFILE["score"]
for side, region, templates in [("home", sc["home_region"], home_t), ("away", sc["away_region"], away_t)]:
    x, y, w, h = region
    for digit in sorted(templates):
        reads = set()
        for fn, frame, *score in samples:
            if score[0 if side == "home" else 1] != digit:
                continue
            others = {d: t for d, t in templates.items() if d != digit}
            gray = cv2.cvtColor(frame[y:y + h, x:x + w], cv2.COLOR_BGR2GRAY)
            reads.add(bst._match_digit(gray, others, sc["threshold"]))
        if reads:
            check(reads == {None}, f"{side} {digit} ohne Template -> {sorted(reads, key=str)}")

print("ALLE TESTS OK" if not FAILED else f"{len(FAILED)} FEHLGESCHLAGEN")
sys.exit(1 if FAILED else 0)
