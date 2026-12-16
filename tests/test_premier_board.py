"""Prueft, dass read_score (build_score_timeline, Profil premier) jede
eingecheckte PL-Tafel in samples/premier_boards/ richtig liest.

Hintergrund (2026-12-16): Die alten Templates kannten nur Heim 0-4 und Gast 0-2
(aus einem Arsenal-Spiel). Auf dem 8:9 in game_19313e64 lasen sie Heim-8 als 0,
Heim-5 als 3, Gast-8 als 0 und Gast-7 als 2 — jeweils UEBER der Schwelle 0.5.
Die neuen Templates (build_templates.py) decken 0-9 auf beiden Seiten ab.

Anders als bei cross_nation gibt es hier KEINEN Leave-one-out-Test: bei der
Schwelle 0.5 trifft eine Ziffer ohne Template ihren Nachbarn mit bis zu 0.75.
Seit alle Ziffern 0-9 ein Template haben, kann das nicht mehr auftreten; die
Schwelle bleibt 0.5, weil die alte Arsenal-Tafel (Heim hell auf hellem Chevron)
nur mit 0.70 trifft.

Aufruf: venv/bin/python tests/test_premier_board.py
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
SAMPLES = os.path.join(ROOT, "samples", "premier_boards")
ORIGIN = (820, 800)  # Lage des Sample-Streifens im 1920x1080-Frame

# build_score_timeline ist ein Skript: beim Import laeuft es ueber FRAMES_DIR.
# Leerer Ordner + Ausgaben ins Temp-Verzeichnis -> nur die Funktionen bleiben.
TMP = tempfile.mkdtemp()
os.environ.update({
    "HUD_PROFILE": "premier",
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

print(f"T1: read_score liest alle {len(samples)} PL-Tafeln")
check(len(samples) >= 20, f"genug Samples ({len(samples)})")
for fn, frame, h, a in samples:
    got = bst.read_score(frame)
    check(got == (h, a), f"{fn}: erwartet {h}:{a}, gelesen {got}")

print("T2: die Tafeln aus dem Befund")
by_name = {fn: frame for fn, frame, _h, _a in samples}
check(bst.read_score(by_name["19313e64_12992ds_8-8.png"]) == (8, 8), "19313e64 8:8 (vorher 0:0)")
check(bst.read_score(by_name["19313e64_13568ds_8-9.png"]) == (8, 9), "19313e64 8:9 (vorher nicht gelesen)")
check(bst.read_score(by_name["check_arsenal_1-0.png"]) == (1, 0), "alte Arsenal-Tafel 1:0 bleibt lesbar")

print("T3: Templates fuer 0-9 auf beiden Seiten")
home_t, away_t = bst._load_templates(bst.PROFILE["score"]["templates"])
check(sorted(home_t) == list(range(10)), f"home {sorted(home_t)}")
check(sorted(away_t) == list(range(10)), f"away {sorted(away_t)}")

print("ALLE TESTS OK" if not FAILED else f"{len(FAILED)} FEHLGESCHLAGEN")
sys.exit(1 if FAILED else 0)
