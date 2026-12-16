"""Baut die Score-Ziffern-Templates fuer den premier-Skin (PL-Tafel mit Loewe).

Quelle: echte Tafel-Frames in samples/premier_boards/. Jede Datei ist der
Tafel-Streifen x820..1100, y800..940 eines ruhenden Boards (nicht waehrend der
Einblend-Animation, die beim Premier-Skin ~1,5 s dauert), der Dateiname traegt
den Stand:
    <spiel>_<zehntelsekunden>ds_<heim>-<gast>.png     z.B. 19313e64_13568ds_8-9.png

Warum neu (2026-12-16): Die alten Templates stammten aus EINEM Arsenal-Spiel
(Heim 0-4, Gast 0-2) und aus einem frames_-Ordner, den es nicht mehr gibt. Auf
dem 8:9 in game_19313e64 (Aston Villa - Nottingham) trafen sie die richtige
Heim-Ziffer nur mit 0.63-0.87, und fehlende Ziffern wurden UEBER der Schwelle 0.5
als Nachbar gelesen: Heim-8 als 0 (0.69), Heim-5 als 3 (0.51), Gast-8 als 0
(0.63), Gast-7 als 2 (0.53). Mit Templates aus game_19313e64 ist das behoben.

Wie:
- Ziffern sind auf beiden Seiten DIESELBE Bitmap (weiss mit schwarzer Kontur);
  die Gast-Ziffer liegt genau AWAY_SHIFT = 148 px rechts der Heim-Ziffer, gleiche
  Hoehe (gemessen: Heim-Crop im Gast-Bereich 0.97-0.99 fuer 1, 3-8). Die Regionen
  sind aber verschieden gross (Heim 45x88, Gast 62x92), darum getrennte Saetze.
  Eine Heim-Ziffer, die auf keiner echten Heim-Tafel vorkommt (0, 9), wird aus
  der Gast-Seite geschnitten: Heim-Region um 148 px nach rechts verschoben.
  Umgekehrt genauso fuer Gast-Ziffern, die nur auf der Heim-Seite vorkamen.
- Pro Ziffer und Seite wird der Median ueber alle Samples gespeichert.
- Samples mit Praefix "check_" fliessen NICHT in die Templates ein, werden aber
  validiert. check_arsenal_1-0.png ist die alte Arsenal-Tafel (Heim-Ziffer hell
  auf hellem Chevron), damit ein Neubau sie nicht unbemerkt verliert.

    venv/bin/python src/tools/build_templates.py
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

SAMPLES = os.path.join(ROOT, "samples", "premier_boards")
SCORE = HUD_PROFILES["premier"]["score"]
TPL = SCORE["templates"]
HOME = SCORE["home_region"]
AWAY = SCORE["away_region"]
ORIGIN = (820, 800)   # Lage des Sample-Streifens im 1920x1080-Frame
AWAY_SHIFT = 148      # Gast-Ziffer liegt so weit rechts der Heim-Ziffer
SIZE = (50, 70)       # wie TPL_SIZE in build_score_timeline.py
NAME = re.compile(r"_(\d+)-(\d+)\.png$")


def crop(img, region, dx=0):
    x, y, w, h = region
    x, y = x - ORIGIN[0] + dx, y - ORIGIN[1]
    return img[y:y + h, x:x + w]


def norm(im):
    return cv2.normalize(cv2.resize(im, SIZE), None, 0, 255, cv2.NORM_MINMAX)


def corr(a, b):
    return float(cv2.matchTemplate(norm(a), norm(b), cv2.TM_CCOEFF_NORMED)[0][0])


def median(crops):
    return np.median(np.stack(crops), axis=0).astype(np.uint8)


samples = []
for fn in sorted(os.listdir(SAMPLES)):
    m = NAME.search(fn)
    if m:
        samples.append((fn, cv2.imread(os.path.join(SAMPLES, fn), 0), int(m.group(1)), int(m.group(2))))
if not samples:
    raise SystemExit(f"Keine Samples in {SAMPLES}")

home_src, away_src, home_from_away, away_from_home = (collections.defaultdict(list) for _ in range(4))
for fn, img, h, a in samples:
    if fn.startswith("check_"):
        continue
    home_src[h].append(crop(img, HOME))
    away_src[a].append(crop(img, AWAY))
    home_from_away[a].append(crop(img, HOME, AWAY_SHIFT))
    away_from_home[h].append(crop(img, AWAY, -AWAY_SHIFT))

home = {d: median(v) for d, v in home_src.items()}
away = {d: median(v) for d, v in away_src.items()}

# Die Verschiebung muss die echten Ziffern der anderen Seite reproduzieren.
# Schwelle 0.95 statt 0.99 wie bei cross: die Tafel-Hintergruende sind hier
# Teamfarben (Villa dunkel, Nottingham rot), die Ziffer selbst ist identisch.
print("Ziffer aus der anderen Seite (um 148 px verschoben) vs. echte Ziffer:")
for label, real, shifted in (("heim", home, home_from_away), ("gast", away, away_from_home)):
    for d in sorted(set(real) & set(shifted)):
        s = corr(median(shifted[d]), real[d])
        print(f"  {label} {d}: {s:.4f}")
        if s < 0.95:
            raise SystemExit(f"Verschiebung trifft {label}-{d} nur mit {s:.3f} — Tafel-Layout pruefen, nichts geschrieben.")

derived_home = sorted(set(home_from_away) - set(home))
derived_away = sorted(set(away_from_home) - set(away))
for d in derived_home:
    home[d] = median(home_from_away[d])
for d in derived_away:
    away[d] = median(away_from_home[d])

for fn in os.listdir(TPL):
    if fn.startswith(("home_", "away_")):
        os.remove(os.path.join(TPL, fn))
for d, g in home.items():
    cv2.imwrite(os.path.join(TPL, f"home_{d}.png"), g)
for d, g in away.items():
    cv2.imwrite(os.path.join(TPL, f"away_{d}.png"), g)
print(f"\nTemplates in {os.path.relpath(TPL, ROOT)}/: home {sorted(home)}, away {sorted(away)}"
      f" (home {derived_home} aus der Gast-, away {derived_away} aus der Heim-Seite)")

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
