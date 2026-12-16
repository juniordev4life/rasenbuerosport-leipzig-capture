"""HUD-Profile pro FC26-Skin.

Jeder Wettbewerb (Liga-Lizenz) rendert die lesbaren Tafeln anders. Ein Profil
beschreibt PRO Skin, wo und wie Stand und Minute stehen. Detektion, Schnitt
und Reel-Bau bleiben skin-unabhaengig — nur dieses Profil wechselt.

Region-Tupel: (x, y, w, h, method, psm)
  method:
    "otsu_inv" - helle Schrift auf dunkel (Otsu invertiert)        -> Bundesliga
    "otsu"     - dunkle Schrift auf hell  (Otsu normal)            -> Premier home/minute
    "white"    - nur weisse Ziffer behalten (gegen gemischten BG)  -> Premier away
  psm: Tesseract-Modus (10 = Einzelzeichen, 8 = Wort, 7 = Zeile)

Score:
  mode "dash"  -> EINE Region "H - A"                 (Bundesliga)
  mode "split" -> ZWEI Einzelziffer-Regionen home/away (Premier; Logo dazwischen)

Minute: pro Tor-Seite (home/away) — die Tafel ist je nach Schuetze gespiegelt.
  None = fuer diese Seite noch nicht kalibriert.
"""
import os

from paths import TEMPLATES

HUD_PROFILES = {
    "bundesliga": {
        # Stand "H - A" per Template-Abgleich (NICHT OCR). Tesseract liest die
        # Tafel unzuverlaessig: laesst den Bindestrich weg ("2 - 0" -> "20", an
        # der strikten Regex gescheitert -> 2:0 ging verloren) UND verliest im
        # Spiel Marker/Ball zu Phantom-Staenden (4:4, 8:8 ...). Graustufen-
        # Korrelation der zwei Einzelziffern ist robust in beide Richtungen
        # (Live-Play korreliert <0.3). Siehe build_templates_bundesliga.py.
        # Validiert ueber das ganze Spiel: 0 Falsch-Positive, 2:0 sicher erkannt.
        "score": {
            "mode": "template",
            "home_region": (931, 936, 22, 24),   # Heim-Ziffer links vom Strich
            "away_region": (967, 936, 22, 24),    # Gast-Ziffer rechts vom Strich
            "templates": os.path.join(TEMPLATES, "bundesliga"),
            "threshold": 0.5,
        },
        "minute": {
            # Schuetzen-Zeile "NAME MM'": die Minute ist die LETZTE Zahl. Ihre
            # X-Position haengt von der Namenslaenge ab (rechtsbuendig: Heim
            # endet ~x940, Gast ~x1255) — darum die ganze Zeile scannen statt
            # einer engen Box (wie Premier, mode "line"). Validiert an MUSIALA 34',
            # TAH 53' (Heim) und MILOSEVIC 55', MBANGULA 75' (Gast).
            "mode": "line",
            "home": (600, 880, 360, 38, "otsu_inv", 7),
            "away": (960, 880, 360, 38, "otsu_inv", 7),
        },
        # Normales Spiel-HUD (Uhr + Team-Boxen, opak) -> Praesenz fuer
        # Wiederholungs- UND Elfmeterschiessen-Erkennung.
        "hud": {
            "region": (185, 55, 195, 65),               # "BAY"/"SVW"-Boxen (stabil, kontrastreich)
            "ref": os.path.join(TEMPLATES, "bundesliga", "hud_ref.png"),
            "threshold": 0.5,
        },
        # Elfmeterschiessen (mode "banner"): das Recap-Banner "TEAM X:Y TEAM" mit
        # dunklem Score-Kasten ist waehrend des Schiessens dauerhaft sichtbar und
        # traegt den laufenden Stand. detect_shootout liest ihn aus tally.box per
        # Ziffern-Template (Connected-Component-Split + Pixel-Match, robuster als
        # OCR) und rekonstruiert monoton. green_region/min_length bleiben fuer den
        # Clip-Zuschnitt. HINWEIS: tally.box ist heimname-abhaengig kalibriert
        # (DORTMUND-Layout); andere Heimteams ggf. nachkalibrieren.
        "shootout": {
            "mode": "banner",
            "label": "Elfmeterschießen",
            "min_reads": 8,            # so viele lesbare Schiessen-Frames noetig
            "max_gap_sec": 25,         # groessere Luecke -> getrennter Lese-Block
            "tally": {
                "box": (383, 60, 52, 34),   # "X:Y"-Kasten (1080p)
                "templates": os.path.join(TEMPLATES, "bundesliga", "shootout"),
                "min_digit_h": 14,
                "min_digit_area": 40,
                "match_min": 0.82,
            },
            "green_region": (560, 560, 800, 400),
            "green_min": 0.30,
            "min_length": 20,
        },
    },
    "premier": {
        "score": {
            # Template-Abgleich statt OCR: die Heim-Ziffer ist hell auf hellem
            # Chevron (niedriger Kontrast) -> OCR verliest sie. Graustufen-
            # Korrelation gegen Referenz-Ziffern ist robust. Siehe build_templates.py.
            # Templates 0-9 aus echten Tafeln (samples/premier_boards/, Stand
            # 2026-12-16: game_19313e64 bis 8:9). Heim- und Gast-Ziffer sind
            # dieselbe Bitmap, Gast 148 px rechts. Schwelle bleibt 0.5: die
            # alte Arsenal-Tafel (Heim hell auf hellem Chevron) trifft nur 0.70;
            # 0 Fehllesungen auf 198 Tafel- und 1196 Live-Frames.
            "mode": "template",
            "home_region": (864, 831, 45, 88),
            "away_region": (1008, 822, 62, 92),
            "templates": os.path.join(TEMPLATES, "premier"),
            "threshold": 0.5,
        },
        "minute": {
            # ganze Schuetzen-Zeile scannen, letzte Zahl = Minute (Position
            # haengt von der Namenslaenge ab). Heim-Tor links, Gast-Tor rechts.
            "mode": "line",
            "home": (600, 916, 250, 38, "otsu", 7),    # "EZE 36'" / "TROSSARD 90'"
            "away": (1075, 916, 415, 38, "otsu", 7),   # "ZUBIMENDI (ET) 72'" / "MBEUMO 86'"
        },
        # HUD-Praesenz (Score-Bug oben links) -> erkennt Wiederholungen: waehrend
        # Jubel/Replay ist das HUD weg. Fuer den adaptiven Clip-Start.
        "hud": {
            "region": (268, 78, 42, 40),
            "ref": os.path.join(TEMPLATES, "premier", "hud_ref.png"),
            "threshold": 0.45,
        },
    },
    "cross_nation": {
        # Tafel: breite Ziffern dunkel-auf-weiss links/rechts vom Logo,
        # KONTRASTREICH. Heim und Gast sind dieselbe Bitmap, zentriert in ihrer
        # Zelle (Gast-Zelle 163 px rechts der Heim-Zelle); die Tafel steht bei
        # Heim- und Gast-Tor an derselben Stelle, nur das Schuetzen-Foto wechselt
        # die Seite. Templates 0-7 aus echten Tafeln (build_templates_cross.py);
        # 8/9 fehlen, bis eine echte Tafel sie zeigt. Minute "MM'" steht unter
        # dem Schuetzen-Foto: Heim-Tor links, Gast-Tor rechts (gespiegelt).
        #
        # threshold 0.9 statt 0.5: Ruhende Tafeln treffen die richtige Ziffer mit
        # >= 0.95, jede falsche mit <= 0.86. Bei 0.5 las die Einblend-Animation
        # einzelne Frames falsch ("1:4", "4:2"), und eine Ziffer ohne Template
        # (8/9) wuerde als Nachbar gelesen (5<->6 bei 0.86). Bei 0.9 bleibt
        # beides "nicht gelesen" statt falsch.
        "score": {
            "mode": "template",
            "home_region": (850, 888, 60, 74),
            "away_region": (1005, 888, 85, 74),
            "templates": os.path.join(TEMPLATES, "cross_nation"),
            "threshold": 0.9,
        },
        "minute": {
            "mode": "digit",
            # psm 8 verliert die "1" vor dem Apostroph (11'->1', 61'->6'); die
            # 1v1-Tafel-Erkennung liest darum zusaetzlich mit psm 7 gegen, siehe
            # build_hud_timeline.read_digit_minute.
            "home": (480, 985, 56, 28, "otsu", 8),    # "43'" unter Foto links
            "away": (1383, 985, 55, 28, "otsu", 8),   # "84'" unter Foto rechts
        },
        "hud": {
            "region": (90, 48, 200, 78),               # gruenes V-Logo + PSG/AVL-Box
            "ref": os.path.join(TEMPLATES, "cross_nation", "hud_ref.png"),
            "threshold": 0.45,
        },
        # Elfmeterschiessen (mode "label"): Beim cross-Skin bleibt waehrend des
        # Schiessens ein HUD stehen (V-Logo + Penalty-Stand + "ELFMETER"), das das
        # normale HUD noch teilweise matcht (~0.62) -> der hud_gap-Ansatz greift
        # NICHT. Stattdessen die untere HUD-Zeile pruefen: dort steht "ELFMETER"
        # (statt der Uhr) -> per Template erkannt. Der Block reicht vom ersten
        # ELFMETER-Frame bis zum letzten gruenen Wiese-Frame (Sieger-Jubel), bevor
        # die End-Screens kommen.
        "shootout": {
            "mode": "label",
            "label_region": (150, 106, 150, 28),       # untere HUD-Zeile (Uhr bzw. "ELFMETER")
            "label_ref": os.path.join(TEMPLATES, "cross_nation", "elfmeter_ref.png"),
            "label_threshold": 0.7,
            "green_region": (560, 560, 800, 400),
            "green_min": 0.30,
            "min_length": 45,
            "label": "Elfmeterschießen",
        },
    },
}
