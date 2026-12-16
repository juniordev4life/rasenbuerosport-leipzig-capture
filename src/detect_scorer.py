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
  4. VOTES Aufrufe mit denselben Bildern und strukturierter Ausgabe
     (JSON-Schema mit festen Farben). Das Modell antwortet bei gleicher
     Eingabe nicht immer gleich; die Mehrheit entscheidet. Nur wenn alle
     Stimmen dieselbe Farbe nennen, wird der Schütze automatisch übernommen,
     sonst Tap in der App. Die Vorlage wird übernommen, wenn zusätzlich die
     Mehrheit eine Farbe nennt; bei 'none'/'unknown' fragt die App nach. Die selbst angegebene Konfidenz trennte an den 12
     gelabelten Toren richtig und falsch nur schlecht (docs/GOALS_SPIKE.md).
     Die Bilder liegen ab dem zweiten Aufruf im Prompt-Cache.

Voraussetzung: `anthropic` und ANTHROPIC_API_KEY. Modell per SCORER_MODEL
(Default claude-sonnet-5-5), Denktiefe per SCORER_EFFORT (Default high),
Anzahl Stimmen per SCORER_VOTES (Default 3, 1 = ein Aufruf wie früher),
nötige gleiche Stimmen für die Übernahme per SCORER_AGREE (Default: alle).
SCORER_CONF (Default 0.7) wird im Eval zum Vergleich mit ausgewiesen.
Warum Sonnet: docs/GOALS_SPIKE.md Abschnitt 5 (Messung an 12 Toren).

Eval gegen von Hand geprüfte Tore:
    venv/bin/python src/detect_scorer.py eval <video> <scorers.json> <labels.json> \\
        --owner yellow=home,purple=home,cyan=away,pink=away [--out antworten.json]

Statt --owner geht --players <aufstellung.json>: die Aufstellung aus
/recording/timeline mit der Controller-Farbe aus der App-Lobby. Dann kommen
die Seiten aus der Aufstellung, und am Ende steht, welcher Person welches Tor
zugeordnet würde (controller_owners.attribute_goal).

--out speichert alle Einzelantworten; `rescore` bewertet sie später gegen
geänderte Labels neu, ohne neuen API-Aufruf.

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
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import marker_parser  # noqa: E402
from controller_owners import attribute_goal, colour_sides, missing_colours  # noqa: E402

MODEL = os.environ.get("SCORER_MODEL", "claude-sonnet-5-5")
EFFORT = os.environ.get("SCORER_EFFORT", "high")
# Ab hier automatisch übernehmen. 0,7 ist an den 12 gelabelten Toren abgelesen
# (alle Antworten >= 0,7 richtig, alle falschen <= 0,6); an neuen Spielen prüfen.
CONF_THRESHOLD = float(os.environ.get("SCORER_CONF", "0.7"))
VOTES = int(os.environ.get("SCORER_VOTES", "3"))
AGREE = int(os.environ.get("SCORER_AGREE", "0"))  # 0 = alle Stimmen gleich

# USD pro Million Tokens: Eingabe, Ausgabe, Cache schreiben (5 min), Cache lesen.
PRICES = {"claude-sonnet-5-5": (2.0, 10.0, 2.5, 0.10),
          "claude-opus-5-5": (4.0, 20.0, 5.0, 0.20)}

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
# Gestreamt, damit eine hängende Verbindung nach READ_TIMEOUT s ohne Daten
# abbricht und das SDK neu versucht (ohne Stream wartet es bis zu 10 min).
READ_TIMEOUT = float(os.environ.get("SCORER_READ_TIMEOUT", "120"))
MAX_RETRIES = 3
# Bricht ein Stream mittendrin ab (Timeout, Verbindung, Überlastung), versucht
# das SDK es nicht neu; das macht call_with_retry: so viele Versuche insgesamt,
# mit diesen Wartezeiten dazwischen.
STREAM_ATTEMPTS = 3
RETRY_WAITS = (5, 20)

_client = None
_client_lock = threading.Lock()


def client():
    """Ein gemeinsamer API-Client für alle Aufrufe (eine Verbindungs-Pool)."""
    global _client
    import anthropic  # lazy: Modul bleibt ohne Paket/Key importierbar
    with _client_lock:
        if _client is None:
            _client = anthropic.Anthropic(
                timeout=anthropic.Timeout(600.0, read=READ_TIMEOUT, write=60.0, connect=10.0),
                max_retries=MAX_RETRIES)
        return _client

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


def build_content(jpegs, prompt, cache=False):
    """Bilder + Prompt als Content-Blöcke. cache=True setzt den Cache-Punkt
    auf den letzten Block, damit weitere Stimmen die Bilder aus dem Cache lesen."""
    content = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                            "data": base64.standard_b64encode(j).decode()}}
               for j in jpegs]
    content.append({"type": "text", "text": prompt})
    if cache:
        content[-1]["cache_control"] = {"type": "ephemeral"}
    return content


def detect_scorer(jpegs, times, team_colours, side, color_map=None, model=MODEL, effort=EFFORT,
                  cache=False):
    """Ein Vision-Aufruf -> {scorer_color, assist_color, confidence, shot_frame,
    reason, scorer, assist, stop_reason}. color_map (optional) Farbe -> Name."""
    content = build_content(jpegs, build_prompt(times, team_colours, side), cache)

    # Ohne thinking-Parameter denken Sonnet 5.5 und Opus 5.5 adaptiv; die Tiefe
    # steuert effort. Fallbacks: bei einer Ablehnung springt serverseitig das
    # Standard-Ersatzmodell ein (für Sonnet 5.5 die empfohlene Form).
    with client().beta.messages.stream(
            model=model, max_tokens=16000,
            betas=[FALLBACK_BETA], fallbacks="default",
            output_config={"effort": effort,
                           "format": {"type": "json_schema", "schema": output_schema(team_colours)}},
            messages=[{"role": "user", "content": content}]) as stream:
        resp = stream.get_final_message()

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
    u = resp.usage
    out["usage"] = {"input": u.input_tokens, "output": u.output_tokens,
                    "cache_write": getattr(u, "cache_creation_input_tokens", 0) or 0,
                    "cache_read": getattr(u, "cache_read_input_tokens", 0) or 0}
    if color_map:
        out["scorer"] = color_map.get(out["scorer_color"])
        out["assist"] = color_map.get(out["assist_color"])
    return out


def _majority(values):
    """(Mehrheitswert, Stimmen). Gleichstand an der Spitze -> 'unknown'."""
    top = Counter(values).most_common()
    if len(top) > 1 and top[0][1] == top[1][1]:
        return "unknown", top[0][1]
    return top[0]


def vote(preds, agree=AGREE):
    """Mehrheit über mehrere Antworten zum selben Tor.

    auto=True nur, wenn mindestens `agree` Stimmen (0 = alle) dieselbe Farbe
    als Schützen nennen und die Farbe nicht 'unknown' ist. Die Vorlage zählt
    nur unter den Stimmen, die den Mehrheits-Schützen nennen.

    assist_auto=True, wenn der Schütze übernommen wird und die Mehrheit dieser
    Stimmen eine Farbe als Vorlage nennt. 'none' und 'unknown' gehen an die
    App-Nachfrage: An den 12 gelabelten Toren stimmte jede Mehrheits-Farbe,
    aber jedes falsche Ergebnis war ein übersehener Pass ('none'/'unknown').
    """
    n = len(preds)
    need = agree or n
    scorer, s_votes = _majority([p["scorer_color"] for p in preds])
    backing = [p for p in preds if p["scorer_color"] == scorer] or preds
    assist, a_votes = _majority([p["assist_color"] for p in backing])
    first = backing[0]
    auto = scorer != "unknown" and s_votes >= need
    return {"scorer_color": scorer, "assist_color": assist,
            "scorer_votes": s_votes, "assist_votes": a_votes, "votes": n,
            "auto": auto,
            "assist_auto": (auto and assist not in ("none", "unknown")
                            and 2 * a_votes > len(backing)),
            "confidence": round(sum(p["confidence"] for p in backing) / len(backing), 3),
            "shot_frame": first["shot_frame"], "reason": first["reason"],
            "answers": [{k: p[k] for k in ("scorer_color", "assist_color", "confidence")}
                        for p in preds]}


def call_with_retry(fn, attempts=STREAM_ATTEMPTS, waits=RETRY_WAITS, label="", sleep=time.sleep):
    """fn() bei vorübergehenden API-Fehlern erneut aufrufen; der letzte Fehler
    wird weitergereicht. Andere Fehler (z. B. ungültige Anfrage) sofort."""
    import anthropic
    transient = (anthropic.APIConnectionError, anthropic.RateLimitError,
                 anthropic.InternalServerError)
    for i in range(attempts):
        try:
            return fn()
        except transient as e:
            if i == attempts - 1:
                raise
            wait = waits[min(i, len(waits) - 1)]
            print(f"    {label}: {type(e).__name__}, neuer Versuch in {wait} s "
                  f"({i + 2}/{attempts})", file=sys.stderr, flush=True)
            sleep(wait)


def detect_scorer_votes(jpegs, times, team_colours, side, votes=VOTES, agree=AGREE, **kw):
    """`votes` Aufrufe mit denselben Bildern, dann vote(). Der erste Aufruf
    schreibt den Cache, die übrigen laufen danach parallel und lesen ihn."""
    cache = votes > 1

    def one(i):
        t0 = time.time()
        p = call_with_retry(lambda: detect_scorer(jpegs, times, team_colours, side,
                                                  cache=cache, **kw),
                            label=f"Stimme {i + 1}/{votes}")
        print(f"    Stimme {i + 1}/{votes}: {p['scorer_color']} ({time.time() - t0:.0f} s)",
              file=sys.stderr, flush=True)
        return p

    first = one(0)
    rest = []
    if votes > 1:
        with ThreadPoolExecutor(max_workers=votes - 1) as pool:
            rest = list(pool.map(one, range(1, votes)))
    preds = [first] + rest
    out = vote(preds, agree)
    out["usage"] = {k: sum(p["usage"][k] for p in preds) for k in first["usage"]}
    out["model"] = first["model"]
    return out


def cost_usd(usage, model=MODEL):
    """Listenpreis-Schätzung aus der Token-Summe; None für unbekannte Modelle."""
    if model not in PRICES:
        return None
    p_in, p_out, p_w, p_r = PRICES[model]
    return (usage["input"] * p_in + usage["output"] * p_out
            + usage.get("cache_write", 0) * p_w + usage.get("cache_read", 0) * p_r) / 1e6


def _key(score):
    m = re.search(r"(\d+)\s*:\s*(\d+)", str(score))
    return (int(m.group(1)), int(m.group(2))) if m else None


def _owner(arg):
    return dict(kv.split("=") for kv in arg.split(","))


def load_players(path):
    """Aufstellung aus einer JSON-Datei: die Liste selbst, {"players": [...]}
    oder die ganze API-Antwort {"data": {"players": [...]}}."""
    data = json.load(open(path))
    if isinstance(data, dict):
        data = (data.get("data") or data).get("players") or []
    return data


def person_summary(results, players, out=print):
    """Tore pro Person nach controller_owners.attribute_goal ausgeben.

    results: Einträge {"score", "side", "result"}; ohne "side" (alte
    --out-Dateien) entfällt die Seitenprüfung. Gibt {username: Tore} zurück."""
    tally = Counter()
    open_goals = 0
    out("\nZuordnung Farbe -> Person (nur automatisch übernommene Schützen):")
    for r in results:
        pred = revote(r["result"])
        a = attribute_goal(pred, players, r.get("side"))
        if a["scorer"]:
            name = a["scorer"].get("username") or a["scorer"].get("player_id")
            tally[name] += 1
            assist = a["assist"] and (a["assist"].get("username") or a["assist"].get("player_id"))
            out(f"{r['score']:>6} | {a['scorer_color']:>7} -> {name}"
                + (f", Vorlage {assist}" if assist else ""))
        else:
            open_goals += 1
            out(f"{r['score']:>6} | {a['scorer_color']:>7} -> offen (Nachfrage in der App)")
    for name, n in tally.most_common():
        out(f"  {name}: {n} {'Tor' if n == 1 else 'Tore'}")
    if open_goals:
        out(f"  offen: {open_goals}")
    missing = missing_colours(players)
    if missing:
        out("  ohne Farbe in der Lobby: "
            + ", ".join(p.get("username") or p.get("player_id") for p in missing))
    return dict(tally)


def revote(pred, agree=AGREE):
    """Abstimmung aus den gespeicherten Einzelantworten neu rechnen, damit
    rescore auch geänderte Regeln anwendet. Ohne Einzelantworten unverändert."""
    answers = pred.get("answers")
    if not answers:
        return pred
    v = vote([{**a, "shot_frame": pred.get("shot_frame", -1), "reason": pred.get("reason", "")}
              for a in answers], agree)
    return {**pred, **{k: v[k] for k in ("scorer_color", "assist_color", "scorer_votes",
                                         "assist_votes", "votes", "auto", "assist_auto",
                                         "confidence")}}


def score_results(results, labels, conf_threshold=CONF_THRESHOLD, out=print, meta=None):
    """Gespeicherte Ergebnisse gegen Labels bewerten und ausgeben.

    results: Liste je Tor {"score", "result"} mit result aus detect_scorer_votes.
    meta: {"model", "effort", "votes"} des Laufs, für Token- und Kostenzeile."""
    meta = meta or {"model": MODEL, "effort": EFFORT, "votes": VOTES}
    labels = {_key(l["score"]): l for l in labels}
    t = Counter()
    usage = Counter()
    out(f"{'Stand':>6} | {'wahr':>7} | {'erkannt':>7} | Stimmen | {'Konf':>4} | "
        f"{'Vorlage':>8} | ok? | Grund   (* = Vorlage automatisch)")
    for r in results:
        lab = labels.get(_key(r["score"]))
        pred = revote(r["result"])
        usage.update(pred.get("usage", {}))
        if not lab:
            out(f"{r['score']:>6} | (kein Label)")
            continue
        truth = lab["scorer_color"]
        ok = pred["scorer_color"] == truth
        t["total"] += 1
        t["correct"] += ok
        answers = pred.get("answers") or [pred]
        t["single"] += len(answers)
        t["single_ok"] += sum(a["scorer_color"] == truth for a in answers)
        if lab.get("assist_color", "unknown") != "unknown":
            a_ok = pred["assist_color"] == lab["assist_color"]
            t["a_total"] += 1
            t["a_correct"] += a_ok
            if pred.get("assist_auto"):
                t["a_auto"] += 1
                t["a_auto_ok"] += a_ok
        if pred.get("auto", pred["confidence"] >= conf_threshold):
            t["auto"] += 1
            t["auto_ok"] += ok
        if pred["confidence"] >= conf_threshold:
            t["hi"] += 1
            t["hi_ok"] += ok
        votes = f"{pred.get('scorer_votes', 1)}/{pred.get('votes', 1)}"
        out(f"{r['score']:>6} | {truth:>7} | {pred['scorer_color']:>7} | {votes:>7} | "
            f"{pred['confidence']:4.2f} | {pred['assist_color'] + ('*' if pred.get('assist_auto') else ''):>8} | "
            f"{'OK' if ok else 'X ':>3} | "
            f"{pred['reason'][:80]}")
    if not t["total"]:
        out("Keine Tore mit Label.")
        return t
    out(f"\nSchütze (Mehrheit): {t['correct']}/{t['total']} richtig "
        f"({100 * t['correct'] / t['total']:.0f} %)")
    if t["single"] > t["total"]:
        out(f"Einzelantworten: {t['single_ok']}/{t['single']} richtig")
    if t["a_total"]:
        out(f"Vorlage (Mehrheit): {t['a_correct']}/{t['a_total']} richtig "
            "(nur Tore mit bekannter Vorlage)")
    out(f"Automatisch übernommen (einstimmig): {t['auto_ok']}/{t['auto']} richtig, "
        f"{t['total'] - t['auto']} gingen an Tap/Review")
    if t["a_total"]:
        out(f"Vorlage automatisch (Mehrheit nennt eine Farbe): {t['a_auto_ok']}/{t['a_auto']} "
            f"richtig, {t['a_total'] - t['a_auto']} gingen an die Nachfrage")
    out(f"Zum Vergleich Konfidenz >= {conf_threshold}: {t['hi_ok']}/{t['hi']} richtig")
    if usage:
        cost = cost_usd(usage, meta["model"])
        out(f"Tokens: {usage['input']} ein, {usage['cache_write']} Cache geschrieben, "
            f"{usage['cache_read']} Cache gelesen, {usage['output']} aus "
            f"({meta['model']}, effort {meta['effort']}, {meta['votes']} Stimmen)"
            + (f" ≈ {cost:.2f} $ Listenpreis" if cost is not None else ""))
    return t


def load_saved(path, meta):
    """Schon bewertete Tore aus einer früheren --out-Datei mit gleichem Modell,
    effort und Stimmenzahl (Stand -> Eintrag). Sonst leer."""
    if not path or not os.path.exists(path):
        return {}
    data = json.load(open(path))
    if any(data.get(k) != v for k, v in meta.items()):
        print(f"  {path}: anderer Lauf ({data.get('model')}, {data.get('votes')} Stimmen), "
              "wird überschrieben", file=sys.stderr)
        return {}
    return {_key(r["score"]): r for r in data.get("goals", [])}


def save_results(path, meta, results):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump({**meta, "goals": results}, f, indent=1)
    os.replace(tmp, path)


def evaluate(video, goals_json, labels_json, owner, label=True, dump_dir=None,
             conf_threshold=CONF_THRESHOLD, out_json=None, votes=VOTES, players=None):
    """detect_scorer_votes über alle Tore mit Label, dann score_results.
    Mit `players` (Aufstellung samt Controller-Farbe) kommt `owner` aus der
    Aufstellung, und person_summary nennt die Personen."""
    if players is not None:
        owner = colour_sides(players)
        if not owner:
            # Ohne Farbe kennt kein Tor seine Kandidaten — jeder Vision-Aufruf
            # wäre bezahlt und nutzlos.
            raise SystemExit("Aufstellung ohne Controller-Farben — kein Aufruf gestartet.")
    goals = [g for g in json.load(open(goals_json)) if g.get("type", "goal") == "goal"]
    labels = json.load(open(labels_json))
    keys = {_key(l["score"]) for l in labels}
    meta = {"model": MODEL, "effort": EFFORT, "votes": votes}
    saved = load_saved(out_json, meta)
    results = []
    for g in goals:
        if _key(g.get("score")) not in keys:
            results.append({"score": g.get("score"), "result": None})
            continue
        if _key(g["score"]) in saved:
            results.append(saved[_key(g["score"])])
            print(f"  {g['score']}: aus {out_json} übernommen", file=sys.stderr)
            continue
        print(f"  {g['score']} …", file=sys.stderr, flush=True)
        team = {c for c, s in owner.items() if s == g["scoredBy"]}
        times, jpegs = goal_frames(video, g, label, dump_dir)
        pred = detect_scorer_votes(jpegs, times, team, g["scoredBy"], votes=votes)
        results.append({"score": g["score"], "side": g["scoredBy"], "times": times,
                        "result": pred})
        print(f"  {g['score']}: {pred['scorer_color']} {pred['scorer_votes']}/{pred['votes']}",
              file=sys.stderr, flush=True)
        if out_json:  # nach jedem Tor, damit ein Abbruch nichts verliert
            save_results(out_json, meta, [r for r in results if r["result"]])
    done = [r for r in results if r["result"]]
    for r in results:
        if not r["result"]:
            print(f"{r['score']:>6} | (kein Label)")
    tally = score_results(done, labels, conf_threshold, meta=meta)
    if players is not None:
        person_summary(done, players)
    return tally


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    ev = sub.add_parser("eval", help="gegen Labels messen")
    ev.add_argument("video")
    ev.add_argument("goals", help="Ausgabe von goal_parser.py --out")
    ev.add_argument("labels")
    who = ev.add_mutually_exclusive_group(required=True)
    who.add_argument("--owner", help="Farbe=Seite, z.B. yellow=home,cyan=away")
    who.add_argument("--players", help="Aufstellung mit Controller-Farben (/recording/timeline)")
    ev.add_argument("--no-labels", action="store_true", help="Marker nicht beschriften")
    ev.add_argument("--dump", default=None, help="Ordner für die gesendeten Frames")
    ev.add_argument("--out", default=None, help="alle Antworten als JSON speichern")
    rs = sub.add_parser("rescore", help="gespeicherte Antworten (--out) neu bewerten")
    rs.add_argument("answers")
    rs.add_argument("labels")
    rs.add_argument("--players", default=None, help="Aufstellung für die Personen-Zuordnung")
    fr = sub.add_parser("frames", help="nur die Frames erzeugen (ohne API-Aufruf)")
    fr.add_argument("video")
    fr.add_argument("goals")
    fr.add_argument("--no-labels", action="store_true")
    fr.add_argument("--dump", required=True)
    args = ap.parse_args()

    if args.cmd == "eval":
        players = load_players(args.players) if args.players else None
        evaluate(args.video, args.goals, args.labels,
                 _owner(args.owner) if args.owner else None, not args.no_labels,
                 args.dump, out_json=args.out, players=players)
    elif args.cmd == "rescore":
        saved = json.load(open(args.answers))
        score_results(saved["goals"], json.load(open(args.labels)), meta=saved)
        if args.players:
            person_summary(saved["goals"], load_players(args.players))
    else:
        for g in json.load(open(args.goals)):
            if g.get("type", "goal") == "goal":
                goal_frames(args.video, g, not args.no_labels, args.dump)
        print(f"Frames in {args.dump}")


if __name__ == "__main__":
    main()
