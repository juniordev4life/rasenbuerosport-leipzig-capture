"""Schütze und Vorlage per Controller-Farbe in die Tafel-Timeline (2v1/2v2).

build_hud_timeline liefert jedes Tor mit Seite, Minute und Tafel-Sekunde. Bei
einer Seite mit mehreren Menschen bleibt der Schütze dort offen. Hier wird er
nachgetragen:

  1. Torzeitpunkt (netTime): Wechsel der Ziffer im Spielstand-Bug oben links
     (goal_parser.digit_samples + goal_events.score_change_time) minus 2,2 s.
     Springt der Bug erst nach der Tafel um (Jubel übersprungen), gilt
     goalMoment (letzter HUD-Frame vor der Tafel) minus 2,0 s. Nur für den Skin
     cross_nation vermessen; bei anderen Skins wird kein Tor geschätzt, weil
     goalMoment bei gezeigtem Jubel ~10 s hinter dem Tor liegt (8f4eec34 0:1:
     goalMoment 64 s, Ball über der Linie 55 s).
  2. detect_scorer.detect_scorer_votes: drei Vision-Stimmen auf 15 Frames vor
     dem Tor, nur die Farben der Tor-Seite sind als Antwort erlaubt.
  3. controller_owners.attribute_goal: Farbe -> Person aus der App-Lobby. Nur
     einstimmige Schützen und Mehrheits-Vorlagen werden übernommen, alles
     andere bleibt leer.

Ergebnis: scored_by / assist_by als Spieler-ID (wie ein Tap in der App), dazu
scored_by_name / assist_by_name fürs Highlight-Banner. Die Einzelantworten
landen nur im Bericht (scorers_<base>.json), nicht in der Timeline, die an die
API geht.

Kosten: ~0,09 $ je Tor (Sonnet 5.5, drei Stimmen, Messung docs/GOALS_SPIKE.md
Abschnitt 5). SCORER_VISION=0 schaltet die Erkennung ab; ohne
ANTHROPIC_API_KEY läuft sie ebenfalls nicht.
"""
import os

from controller_owners import attribute_goal, colour_sides

# Skins, deren Spielstand-Bug vermessen ist (goal_parser.DIGITS_*).
BUG_SKINS = ("cross_nation",)
# So weit vor der Tafel wird der Bug-Wechsel gesucht (wie goal_parser.WINDOW_MAX).
WINDOW_MAX = 60.0


def vision_enabled(env=None):
    """True, wenn die Vision-Schützenerkennung laufen darf.

    @param {dict|None} env - Umgebung (Default os.environ)
    @returns {bool}
    @example
    vision_enabled({"ANTHROPIC_API_KEY": "x"})  # -> True
    """
    env = os.environ if env is None else env
    return env.get("SCORER_VISION", "1") != "0" and bool(env.get("ANTHROPIC_API_KEY"))


def team_colours(players, side):
    """Controller-Farben der Menschen einer Seite.

    @param {object[]} players - Aufstellung aus /recording/timeline
    @param {str} side - "home" oder "away"
    @returns {set} z.B. {"yellow", "purple"}
    @example
    team_colours(players, "home")  # -> {"yellow", "purple"}
    """
    return {c for c, s in colour_sides(players).items() if s == side}


def needs_attribution(entry, players):
    """Braucht dieses Tor die Vision-Zuordnung?

    Nein, wenn der Schütze schon feststeht (1v1-Seite), wenn das Tor ein
    Platzhalter aus dem Ausgangsstand ist (kein goalMoment-Feld: die Aufnahme
    begann nach mehreren Toren, die Tafel gehört keinem davon) oder wenn auf
    der Seite weniger als zwei Farben bekannt sind.

    @param {object} entry - Tor aus build_hud_timeline
    @param {object[]} players - Aufstellung
    @returns {bool}
    @example
    needs_attribution({"team": "home", "goalMoment": 50.0}, players)  # -> True
    """
    if entry.get("scored_by") or "goalMoment" not in entry:
        return False
    return len(team_colours(players, entry.get("team"))) >= 2


def net_time(entry, prev_board, skin, bug_change):
    """Geschätzter Moment, in dem der Ball die Linie überquert.

    @param {object} entry - Tor mit videoSecond (Tafel) und goalMoment
    @param {float} prev_board - Tafel-Sekunde des vorigen Tors (0 am Anfang)
    @param {str} skin - HUD-Profil
    @param {function} bug_change - (t0, t1, side) -> Sekunde des Bug-Wechsels oder None
    @returns {[float|None, str|None]} (netTime, Quelle "bug"/"board")
    @example
    net_time({"videoSecond": 82, "team": "away", "goalMoment": 64}, 0, "cross_nation", f)
    # -> (55.0, "bug")
    """
    import goal_events as gev

    if skin not in BUG_SKINS:
        return None, None
    board = float(entry["videoSecond"])
    t0 = max(prev_board + 1, board - WINDOW_MAX)
    change = bug_change(t0, board, entry["team"]) if board > t0 else None
    if change is not None:
        return round(gev.net_time(change), 1), "bug"
    if entry.get("goalMoment") is not None:
        return round(gev.board_net_time(float(entry["goalMoment"])), 1), "board"
    return None, None


def apply_attribution(entry, pred, players):
    """Ergebnis der Abstimmung in den Timeline-Eintrag schreiben.

    @param {object} entry - Tor (wird kopiert, nicht verändert)
    @param {object} pred - Ausgabe von detect_scorer_votes
    @param {object[]} players - Aufstellung
    @returns {object} neuer Eintrag, ggf. mit scored_by/assist_by und Namen
    @example
    apply_attribution({"team": "away"}, {"scorer_color": "pink", "auto": True}, players)
    """
    out = dict(entry)
    who = attribute_goal(pred, players, entry.get("team"))
    for key, person in (("scored_by", who["scorer"]), ("assist_by", who["assist"])):
        if person and person.get("player_id"):
            out[key] = person["player_id"]
            if person.get("username"):
                out[f"{key}_name"] = person["username"]
    return out


def attribute_timeline(timeline, players, skin, bug_change, predict, log=print):
    """Schütze/Vorlage für alle Tore nachtragen, die es brauchen.

    @param {object[]} timeline - Ausgabe von build_hud_timeline
    @param {object[]} players - Aufstellung mit controller_color
    @param {str} skin - HUD-Profil
    @param {function} bug_change - siehe net_time
    @param {function} predict - (entry_mit_netTime, team_colours) -> detect_scorer_votes-Ausgabe
    @param {function} log - Ausgabe (Default print)
    @returns {[object[], object[]]} (neue Timeline, Bericht je Tor)
    @example
    timeline, report = attribute_timeline(tl, players, "cross_nation", bug, predict)
    """
    out, report, prev_board = [], [], 0.0
    for entry in timeline:
        board = float(entry.get("videoSecond") or 0)
        score = f"{entry.get('home')}:{entry.get('away')}"
        if not needs_attribution(entry, players):
            out.append(entry)
            prev_board = board
            continue
        net, source = net_time(entry, prev_board, skin, bug_change)
        prev_board = board
        if net is None:
            log(f"[scorer] {score}: kein Torzeitpunkt (Skin {skin}) — Schütze offen.")
            report.append({"score": score, "netTime": None, "result": None})
            out.append(entry)
            continue
        try:
            pred = predict({**entry, "netTime": net, "score": score},
                           team_colours(players, entry["team"]))
        except Exception as e:  # API/ffmpeg-Fehler: das Tor bleibt offen, der Lauf geht weiter
            log(f"[scorer] {score}: Erkennung fehlgeschlagen ({type(e).__name__}: {e}) — Schütze offen.")
            report.append({"score": score, "netTime": net, "timeSource": source,
                           "error": str(e), "result": None})
            out.append(entry)
            continue
        new = apply_attribution(entry, pred, players)
        log(f"[scorer] {score}: {pred.get('scorer_color')} "
            f"{pred.get('scorer_votes')}/{pred.get('votes')} -> {new.get('scored_by_name', 'offen')}, "
            f"Vorlage {pred.get('assist_color')} -> {new.get('assist_by_name', 'offen')} "
            f"(netTime {net} s, {source})")
        report.append({"score": score, "netTime": net, "timeSource": source, "result": pred})
        out.append(new)
    return out, report


def video_bug_change(video):
    """bug_change-Funktion für eine Aufnahme (Skin cross_nation).

    @param {str} video - Pfad der Aufnahme
    @returns {function} (t0, t1, side) -> Sekunde oder None
    @example
    bug = video_bug_change("recordings/game_x.mov"); bug(22.0, 82.0, "away")  # -> 57.2
    """
    import goal_events as gev
    import goal_parser

    return lambda t0, t1, side: gev.score_change_time(goal_parser.digit_samples(video, t0, t1, side))


def video_predict(video):
    """predict-Funktion für eine Aufnahme: Frames ziehen, drei Stimmen.

    @param {str} video - Pfad der Aufnahme
    @returns {function} (entry, team_colours) -> detect_scorer_votes-Ausgabe
    @example
    predict = video_predict("recordings/game_x.mov")
    """
    import detect_scorer

    def predict(entry, colours):
        times, jpegs = detect_scorer.goal_frames(video, entry)
        return detect_scorer.detect_scorer_votes(jpegs, times, colours, entry["team"])

    return predict
