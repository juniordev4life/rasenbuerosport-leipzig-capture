"""Schützen-Erkennung per Vision-Modell für 2v2 (vier Controller-Farben).

Ablauf je Tor:
  1. Zeitpunkt: `netTime` aus goal_parser.py (Spielstand-Bug oben links,
     ~2,2 s nach dem Ball über der Linie; siehe docs/GOALS_SPIKE.md). Damit
     zeigen die Frames den Schuss und nicht den Jubel. Ohne netTime gilt der
     alte `goalMoment` bzw. die Tafel-Sekunde, was meist zu spät ist.
  2. FRAME_COUNT Frames im Fenster [netTime - LEAD, netTime - TAIL].
  3. marker_parser.detect_markers läuft auf genau dem gesendeten Frame und
     jeder Marker wird mit seinem Farbnamen beschriftet (eine gespeicherte
     markers.json liegt zeitlich 1-2 Frames daneben, dann sitzt die
     Beschriftung am falschen Spieler). Die Marker sind im verkleinerten Bild nur ~8 px
     groß; mit der Beschriftung muss das Modell sie nicht selbst finden,
     sondern nur sehen, welcher markierte Spieler den Ball zuletzt spielt.
  4. Ein Aufruf mit strukturierter Ausgabe (JSON-Schema mit festen Farben).
     Hohe Konfidenz -> automatisch übernehmen, sonst Tap in der App.

Voraussetzung: `anthropic` und ANTHROPIC_API_KEY. Modell per SCORER_MODEL
(Default claude-sonnet-5-5), Denktiefe per SCORER_EFFORT (Default high),
Schwelle für die automatische Übernahme per SCORER_CONF (Default 0.7).
Warum Sonnet und 0,7: docs/GOALS_SPIKE.md Abschnitt 5 (Messung an 12 Toren).

Eval gegen von Hand geprüfte Tore:
    venv/bin/python src/detect_scorer.py eval <video> <scorers.json> <labels.json> \\
        --owner yellow=home,purple=home,cyan=away,pink=away

scorers.json = Ausgabe von goal_parser.py --out. labels.json: Liste je Tor
{"score": "2:1", "scorer_color": "purple", "assist_color": "yellow"}
("none"/"unknown" erlaubt), Zuordnung zu den Toren über den Stand.
"""
import argparse
import base64
import json
import os
import re
import subprocess
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import marker_parser  # noqa: E402

MODEL = os.environ.get("SCORER_MODEL", "claude-sonnet-5-5")
EFFORT = os.environ.get("SCORER_EFFORT", "high")
# Ab hier automatisch übernehmen. 0,7 ist an den 12 gelabelten Toren abgelesen
# (alle Antworten >= 0,7 richtig, alle falschen <= 0,6); an neuen Spielen prüfen.
CONF_THRESHOLD = float(os.environ.get("SCORER_CONF", "0.7"))

COLOURS = ("yellow", "purple", "cyan", "pink")
LABEL_BGR = {"yellow": (0, 230, 255), "purple": (230, 90, 170),
             "cyan": (255, 230, 0), "pink": (190, 70, 255)}

FRAME_COUNT = 9
LEAD = 2.6          # s vor dem Ball über der Linie: erster dichter Frame
TAIL = 0.2          # s vor dem Ball über der Linie: letzter Frame
# Für die Vorlage: Oft dribbelt der Schütze in den letzten 2,6 s selbst, der
# Pass liegt davor. Deshalb zusätzlich lockere Frames weiter zurück.
EARLY_FRAMES = int(os.environ.get("SCORER_EARLY_FRAMES", "6"))
EARLY_LEAD = 8.0    # s vor dem Ball über der Linie: erster lockerer Frame
EARLY_GAP = 0.5     # s Abstand zwischen letztem lockeren und erstem dichten Frame
CROP_Y = (90, 990)  # Werbebande oben und Spieler-HUD unten weg
JPEG_QUALITY = 88
W, H = 1920, 1080

FALLBACK_BETA = "server-side-fallback-2026-07-01"

PROMPT = """These {n} frames come from an EA Sports FC match played 2 vs 2: two humans \
control the {team_name} team, two humans the other team. Each human's controlled \
player has a small coloured triangle above the head. The detected triangles are \
labelled with their colour name in the frames. Small unlabelled arrows or \
rings (pass targets, AI indicators) are not humans; ignore them. A label on \
an advertising board or outside the pitch is a false detection.

The frames are in time order. Times relative to the last frame: {times}. \
{spacing}A goal for the {team_name} team crosses the line about {lead_after:.1f} s \
after the last frame. The {team_name} team's humans are: {team}. The other \
team's humans are: {other}.

Find the player who struck the ball that went into the goal (the last touch by \
the {team_name} team before the goal) and read the colour label above that \
player. Then find the assist: the last pass to the scorer's player before the \
shot. Often the scorer dribbles for a few seconds first, so look back through \
all frames, including the early ones. If the player who played that pass \
carried the other {team_name} human's label at the moment of the pass, that \
colour is the assist. A marker moves to another player when its human \
switches, so read the label at the time of the pass, not later.

Rules:
- Only the {team_name} colours ({team}) can be scorer or assist.
- A pass by an unmarked teammate (an AI player) does not count as an assist: \
answer "none". Answer "none" too if the scorer won the ball from the other \
team and scored without a pass. Answer "unknown" if the pass is not visible.
- If the ball is not visible at the shot, the shooter has no label, or two \
labelled players are equally likely, answer "unknown" with a low confidence. \
A wrong colour is worse than "unknown".
- shot_frame is the 0-based index of the frame closest to the shot, or -1."""


def output_schema(team_colours):
    """JSON-Schema der Antwort: nur die Farben des Tor-Teams sind erlaubt."""
    team = sorted(team_colours)
    return {
        "type": "object",
        "properties": {
            "scorer_color": {"type": "string", "enum": team + ["unknown"]},
            "assist_color": {"type": "string", "enum": team + ["none", "unknown"]},
            "confidence": {"type": "number"},
            "shot_frame": {"type": "integer"},
            "reason": {"type": "string"},
        },
        "required": ["scorer_color", "assist_color", "confidence", "shot_frame", "reason"],
        "additionalProperties": False,
    }


def frame_times(net_time, count=FRAME_COUNT, lead=LEAD, tail=TAIL,
                early=EARLY_FRAMES, early_lead=EARLY_LEAD, early_gap=EARLY_GAP):
    """Zeitpunkte: `early` lockere Frames in [net - early_lead, net - lead -
    early_gap] für die Vorlage, dann `count` dichte in [net - lead, net - tail]
    für den Schuss. early=0 schaltet die lockeren Frames ab."""
    out = []
    if early > 0:
        e_end = lead + early_gap
        e_step = (early_lead - e_end) / (early - 1) if early > 1 else 0.0
        out += [round(net_time - early_lead + i * e_step, 2) for i in range(early)]
    if count == 1:
        return out + [round(net_time - tail, 2)]
    step = (lead - tail) / (count - 1)
    return out + [round(net_time - lead + i * step, 2) for i in range(count)]


def build_prompt(times, team_colours, side):
    """Prompt-Text für die gegebenen Frame-Zeiten und das Tor-Team."""
    team = sorted(team_colours)
    other = [c for c in COLOURS if c not in team_colours]
    rel = ", ".join(f"#{i} t={t - times[-1]:+.2f}s" for i, t in enumerate(times))
    gaps = [round(b - a, 2) for a, b in zip(times, times[1:])]
    spacing = ""
    if gaps and max(gaps) - min(gaps) > 0.05:
        spacing = ("The early frames are about {:.1f} s apart, the last ones {:.2f} s "
                   "apart. ").format(max(gaps), min(gaps))
    return PROMPT.format(n=len(times), team_name="home" if side == "home" else "away",
                         spacing=spacing, times=rel, lead_after=TAIL,
                         team=", ".join(team), other=", ".join(other))


def parse_result(data, team_colours):
    """Antwort-JSON prüfen und normalisieren. Unbekanntes wird 'unknown'."""
    scorer = data.get("scorer_color", "unknown")
    assist = data.get("assist_color", "unknown")
    if scorer not in team_colours:
        scorer = "unknown"
    if assist not in team_colours and assist != "none":
        assist = "unknown"
    if assist == scorer and scorer != "unknown":
        assist = "none"
    try:
        conf = min(1.0, max(0.0, float(data.get("confidence", 0.0))))
    except (TypeError, ValueError):
        conf = 0.0
    if scorer == "unknown":
        conf = min(conf, 0.5)
    return {"scorer_color": scorer, "assist_color": assist, "confidence": conf,
            "shot_frame": int(data.get("shot_frame", -1) or -1),
            "reason": str(data.get("reason", ""))}


def annotate(img, markers):
    """Farbnamen neben jeden erkannten Marker schreiben (schwarz umrandet)."""
    for colour, x, y in markers:
        if colour not in LABEL_BGR:
            continue
        org = (int(x) + 14, int(y) - 6)
        cv2.putText(img, colour.upper(), org, cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 5)
        cv2.putText(img, colour.upper(), org, cv2.FONT_HERSHEY_SIMPLEX, 0.8, LABEL_BGR[colour], 2)
    return img


def grab_frame(video, t):
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", video, "-frames:v", "1",
         "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(H, W, 3).copy()


def goal_frames(video, goal, label=True, out_dir=None):
    """JPEG-Bytes der Frames vor dem Tor (optional zusätzlich als Dateien)."""
    net = goal.get("netTime")
    if net is None:
        net = goal.get("goalMoment") or goal.get("videoSecond", 0)
    times = frame_times(float(net))
    jpegs = []
    for i, t in enumerate(times):
        img = grab_frame(video, t)
        if label:
            annotate(img, [(m["colour"], m["x"], m["y"]) for m in marker_parser.detect_markers(img)])
        img = img[CROP_Y[0]:CROP_Y[1]]
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
        jpegs.append(buf.tobytes())
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
            with open(os.path.join(out_dir, f"{goal.get('score', 'x').replace(':', '-')}_{i:02d}.jpg"), "wb") as f:
                f.write(buf.tobytes())
    return times, jpegs


def detect_scorer(jpegs, times, team_colours, side, color_map=None, model=MODEL, effort=EFFORT):
    """Ein Vision-Aufruf -> {scorer_color, assist_color, confidence, shot_frame,
    reason, scorer, assist, stop_reason}. color_map (optional) Farbe -> Name."""
    import anthropic  # lazy: Modul bleibt ohne Paket/Key importierbar

    content = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                            "data": base64.standard_b64encode(j).decode()}}
               for j in jpegs]
    content.append({"type": "text", "text": build_prompt(times, team_colours, side)})

    # Ohne thinking-Parameter denken Sonnet 5.5 und Opus 5.5 adaptiv; die Tiefe
    # steuert effort. Fallbacks: bei einer Ablehnung springt serverseitig das
    # Standard-Ersatzmodell ein (für Sonnet 5.5 die empfohlene Form).
    resp = anthropic.Anthropic().beta.messages.create(
        model=model, max_tokens=16000,
        betas=[FALLBACK_BETA], fallbacks="default",
        output_config={"effort": effort,
                       "format": {"type": "json_schema", "schema": output_schema(team_colours)}},
        messages=[{"role": "user", "content": content}])

    if resp.stop_reason == "refusal":
        data = {}
    else:
        text = next((b.text for b in resp.content if b.type == "text"), "")
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            m = re.search(r"\{.*\}", text, re.DOTALL)
            data = json.loads(m.group(0)) if m else {}
    out = parse_result(data, team_colours)
    out["stop_reason"] = resp.stop_reason
    out["model"] = resp.model
    out["usage"] = {"input": resp.usage.input_tokens, "output": resp.usage.output_tokens}
    if color_map:
        out["scorer"] = color_map.get(out["scorer_color"])
        out["assist"] = color_map.get(out["assist_color"])
    return out


def _key(score):
    m = re.search(r"(\d+)\s*:\s*(\d+)", str(score))
    return (int(m.group(1)), int(m.group(2))) if m else None


def _owner(arg):
    return dict(kv.split("=") for kv in arg.split(","))


def evaluate(video, goals_json, labels_json, owner, label=True, dump_dir=None,
             conf_threshold=CONF_THRESHOLD):
    """detect_scorer über alle Tore, Vergleich mit den Labels."""
    goals = [g for g in json.load(open(goals_json)) if g.get("type", "goal") == "goal"]
    labels = {_key(l["score"]): l for l in json.load(open(labels_json))}
    total = correct = hi = hi_correct = 0
    a_total = a_correct = 0  # Vorlage, nur wo das Label sie kennt
    tokens_in = tokens_out = 0
    print(f"{'Stand':>6} | {'wahr':>7} | {'erkannt':>7} | {'Konf':>4} | Vorlage | ok? | Grund")
    for g in goals:
        lab = labels.get(_key(g.get("score")))
        if not lab:
            print(f"{g.get('score'):>6} | (kein Label)")
            continue
        team = {c for c, s in owner.items() if s == g["scoredBy"]}
        times, jpegs = goal_frames(video, g, label, dump_dir)
        pred = detect_scorer(jpegs, times, team, g["scoredBy"])
        tokens_in += pred["usage"]["input"]
        tokens_out += pred["usage"]["output"]
        truth = lab["scorer_color"]
        ok = pred["scorer_color"] == truth
        if lab.get("assist_color", "unknown") != "unknown":
            a_total += 1
            a_correct += pred["assist_color"] == lab["assist_color"]
        total += 1
        correct += ok
        if pred["confidence"] >= conf_threshold:
            hi += 1
            hi_correct += ok
        print(f"{g['score']:>6} | {truth:>7} | {pred['scorer_color']:>7} | {pred['confidence']:4.2f} | "
              f"{pred['assist_color']:>7} | {'OK' if ok else 'X ':>3} | {pred['reason'][:90]}")
    if not total:
        print("Keine Tore mit Label.")
        return
    print(f"\nGesamt: {correct}/{total} richtig ({100 * correct / total:.0f} %)")
    if a_total:
        print(f"Vorlage: {a_correct}/{a_total} richtig (nur Tore mit bekannter Vorlage)")
    if hi:
        print(f"Konfidenz >= {conf_threshold}: {hi_correct}/{hi} richtig, "
              f"{total - hi} gingen an Tap/Review")
    print(f"Tokens: {tokens_in} ein / {tokens_out} aus ({MODEL}, effort {EFFORT})")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    ev = sub.add_parser("eval", help="gegen Labels messen")
    ev.add_argument("video")
    ev.add_argument("goals", help="Ausgabe von goal_parser.py --out")
    ev.add_argument("labels")
    ev.add_argument("--owner", required=True, help="Farbe=Seite, z.B. yellow=home,cyan=away")
    ev.add_argument("--no-labels", action="store_true", help="Marker nicht beschriften")
    ev.add_argument("--dump", default=None, help="Ordner für die gesendeten Frames")
    fr = sub.add_parser("frames", help="nur die Frames erzeugen (ohne API-Aufruf)")
    fr.add_argument("video")
    fr.add_argument("goals")
    fr.add_argument("--no-labels", action="store_true")
    fr.add_argument("--dump", required=True)
    args = ap.parse_args()

    if args.cmd == "eval":
        evaluate(args.video, args.goals, args.labels, _owner(args.owner), not args.no_labels, args.dump)
    else:
        for g in json.load(open(args.goals)):
            if g.get("type", "goal") == "goal":
                goal_frames(args.video, g, not args.no_labels, args.dump)
        print(f"Frames in {args.dump}")


if __name__ == "__main__":
    main()
