"""Baut die Score-Ziffern-Templates fuer den cross_nation-Skin (FC27-Tafel).

Quelle: echte Tafel-Frames aus FC27-Aufnahmen in samples/cross_nation_boards/.
Jede Datei ist der Tafel-Streifen x700..1220, y860..990 eines ruhenden Boards
(nicht waehrend der Einblend-Animation), der Dateiname traegt den Stand:
    <spiel>_<zehntelsekunden>ds_<heim>-<gast>.png     z.B. 8f4eec34_09235ds_4-3.png

Warum neu (2026-12-16): Die alten Templates gab es nur fuer 0-3, und away_1-3
waren aus der 60 px breiten HEIM-Region geschnitten, gelesen wird aber die 85 px
breite Gast-Region. Nach dem Skalieren auf 50x70 ist die Ziffer dann anders
gestaucht: eine echte Gast-3 traf away_3 mit 0.66, away_0 aber mit 0.72 -> 3:3
wurde als 3:0 gelesen, 4:3 gar nicht. (Die Schrift selbst ist dieselbe wie in
den alten samples/cn_sample_board*.png; die lesen die neuen Templates auch.)

Wie:
- Ziffern sind auf beiden Seiten DIESELBE Bitmap, zentriert in ihrer Zelle; die
  Gast-Zelle liegt genau AWAY_SHIFT = 163 px rechts der Heim-Zelle (gemessen:
  Heim-0 x854-902, Gast-0 x1017-1065; Korrelation Heim/Gast 0.9997+ fuer 0-3).
  Eine Gast-Ziffer, die auf keiner echten Gast-Tafel vorkommt, wird darum aus
  der Heim-Tafel geschnitten: Gast-Region um 163 px nach links verschoben.
- Pro Ziffer und Seite wird der Median ueber alle Samples gespeichert (gegen
  Kompressionsrauschen).
- Es gibt nur Ziffern, die auf einer echten Tafel zu sehen waren (Stand
  2026-12-16: 0-7). 8 und 9 fehlen bewusst: Keine installierte Schrift trifft
  die Tafel-Schrift gut genug (beste IoU ~0.87), ein gerendertes Template waere
  geraten. Taucht eine 8/9 in einer Aufnahme auf, das Board als Sample ablegen
  und das Skript neu laufen lassen.

    venv/bin/python src/tools/build_templates_cross.py
"""
import collections
import os
import re
import sys

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "src"))
from hud_profiles import HUD_PROFILES  # noqa: E402

SAMPLES = os.path.join(ROOT, "samples", "cross_nation_boards")
SCORE = HUD_PROFILES["cross_nation"]["score"]
TPL = SCORE["templates"]
HOME = SCORE["home_region"]
AWAY = SCORE["away_region"]
ORIGIN = (700, 860)   # Lage des Sample-Streifens im 1920x1080-Frame
AWAY_SHIFT = 163      # Gast-Zelle liegt so weit rechts der Heim-Zelle
SIZE = (50, 70)       # wie TPL_SIZE in build_score_timeline.py
NAME = re.compile(r"_(\d+)-(\d+)\.png$")


def crop(img, region, dx=0):
    x, y, w, h = region
    x, y = x - ORIGIN[0] - dx, y - ORIGIN[1]
    return img[y:y + h, x:x + w]


def norm(im):
    return cv2.normalize(cv2.resize(im, SIZE), None, 0, 255, cv2.NORM_MINMAX)


def corr(a, b):
    return float(cv2.matchTemplate(norm(a), norm(b), cv2.TM_CCOEFF_NORMED)[0][0])


samples = []
for fn in sorted(os.listdir(SAMPLES)):
    m = NAME.search(fn)
    if m:
        samples.append((fn, cv2.imread(os.path.join(SAMPLES, fn), 0), int(m.group(1)), int(m.group(2))))
if not samples:
    raise SystemExit(f"Keine Samples in {SAMPLES}")

home_src, away_src, away_from_home = (collections.defaultdict(list) for _ in range(3))
for _fn, img, h, a in samples:
    home_src[h].append(crop(img, HOME))
    away_src[a].append(crop(img, AWAY))
    away_from_home[h].append(crop(img, AWAY, AWAY_SHIFT))


def median(crops):
    return np.median(np.stack(crops), axis=0).astype(np.uint8)


home = {d: median(v) for d, v in home_src.items()}
away = {d: median(v) for d, v in away_src.items()}
derived = sorted(set(away_from_home) - set(away))
for d in derived:
    away[d] = median(away_from_home[d])

# Die Verschiebung muss die echten Gast-Ziffern reproduzieren, sonst nichts schreiben.
print("Gast aus Heim-Tafel (um 163 px verschoben) vs. echte Gast-Ziffer:")
for d in sorted(set(away_src) & set(away_from_home)):
    s = corr(median(away_from_home[d]), away[d])
    print(f"  {d}: {s:.4f}")
    if s < 0.99:
        raise SystemExit(f"Verschiebung trifft Gast-{d} nur mit {s:.3f} — Tafel-Layout pruefen, nichts geschrieben.")

for fn in os.listdir(TPL):
    if fn.startswith(("home_", "away_")):
        os.remove(os.path.join(TPL, fn))
for d, g in home.items():
    cv2.imwrite(os.path.join(TPL, f"home_{d}.png"), g)
for d, g in away.items():
    cv2.imwrite(os.path.join(TPL, f"away_{d}.png"), g)
print(f"\nTemplates in {os.path.relpath(TPL, ROOT)}/: home {sorted(home)}, away {sorted(away)}"
      f" (away {derived} aus der Heim-Tafel)")

# Validierung wie read_score: beste Ziffer, Schwelle aus dem Profil.
HT = {d: norm(g) for d, g in home.items()}
AT = {d: norm(g) for d, g in away.items()}


def best(im, T):
    c = norm(im)
    s = sorted(((float(cv2.matchTemplate(c, t, cv2.TM_CCOEFF_NORMED)[0][0]), d) for d, t in T.items()), reverse=True)
    return s[0][1], s[0][0], s[1][0]


print(f"\nValidierung auf {len(samples)} Samples (Schwelle {SCORE['threshold']}):")
bad = 0
for fn, img, h, a in samples:
    hd, hs, h2 = best(crop(img, HOME), HT)
    ad, as_, a2 = best(crop(img, AWAY), AT)
    ok = (hd, ad) == (h, a) and min(hs, as_) >= SCORE["threshold"]
    bad += not ok
    print(f"  {fn}: {hd}:{ad}  (heim {hs:.3f}, naechste {h2:.3f} | gast {as_:.3f}, naechste {a2:.3f})"
          f"{'' if ok else '  <-- FALSCH'}")
print("ALLE OK" if not bad else f"{bad} FALSCH")
sys.exit(1 if bad else 0)
