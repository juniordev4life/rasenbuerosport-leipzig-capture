"""Controller-Farbe -> Person für 2v1/2v2.

FC27 markiert jeden menschlichen Spieler mit einem farbigen Dreieck (gelb,
cyan, pink, lila). detect_scorer erkennt Tore pro Farbe; welche Person welche
Farbe hatte, wählt die App auf dem Spielplakat vor dem Anpfiff. Die API gibt
sie in /recording/timeline mit der Aufstellung zurück:

    players = [{"player_id": "...", "team": "home", "username": "Jay",
                "controller_color": "pink"}, ...]

Hier steckt nur die reine Zuordnung, ohne Video und ohne API-Aufruf.
"""

# Dieselben vier Werte wie CONTROLLER_COLORS in der API
# (src/constants/controller.constants.js) und der App
# (src/lib/utils/controllerColors.utils.js); Reihenfolge hier wie in
# detect_scorer.COLOURS, sie hat keine Bedeutung.
COLOURS = ("yellow", "purple", "cyan", "pink")


def colour_owners(players):
    """Farbe -> Spieler-Eintrag der Aufstellung.

    Ungültige Farben und Spieler ohne Farbe fallen weg. Hätten zwei Spieler
    dieselbe Farbe (die API verhindert das), wäre die Farbe mehrdeutig und
    fällt ebenfalls weg, statt still einem der beiden zu gehören.

    @param {object[]} players - Aufstellung aus /recording/timeline
    @returns {dict} {"pink": {"player_id": ..., "team": ..., "username": ...}}
    @example
    colour_owners([{"player_id": "a", "team": "home", "controller_color": "pink"}])
    # -> {"pink": {"player_id": "a", "team": "home", "controller_color": "pink"}}
    """
    owners, dupes = {}, set()
    for p in players or []:
        c = p.get("controller_color")
        if c not in COLOURS:
            continue
        if c in owners:
            dupes.add(c)
        owners[c] = p
    for c in dupes:
        del owners[c]
    return owners


def colour_sides(players):
    """Farbe -> Seite ("home"/"away"), Ersatz für das frühere --owner.

    @param {object[]} players - Aufstellung aus /recording/timeline
    @returns {dict} {"yellow": "home", "pink": "away"}
    @example
    colour_sides(players)  # -> {"yellow": "home", "purple": "home", ...}
    """
    return {c: p.get("team") for c, p in colour_owners(players).items()
            if p.get("team") in ("home", "away")}


def person_for(colour, players, side=None):
    """Spieler zur Farbe oder None.

    Mit `side` gilt die Farbe nur, wenn ihr Spieler auf dieser Seite stand:
    ein Schütze, dessen Farbe laut Lobby beim Gegner war, ist ein Widerspruch
    (falsch gewählt oder falsch erkannt) und wird nicht zugeordnet.

    @param {str} colour - Erkannte Farbe, auch "none"/"unknown"
    @param {object[]} players - Aufstellung aus /recording/timeline
    @param {str|None} side - Seite, für die das Tor zählte
    @returns {dict|None}
    @example
    person_for("pink", players, side="away")  # -> {"player_id": "c", ...}
    """
    p = colour_owners(players).get(colour)
    if p is None or (side and p.get("team") != side):
        return None
    return p


def attribute_goal(pred, players, side):
    """Ergebnis von detect_scorer_votes in Personen übersetzen.

    Der Schütze wird nur übernommen, wenn die Abstimmung ihn automatisch
    übernimmt (`auto`) und seine Farbe einer Person dieser Seite gehört; die
    Vorlage nur mit `assist_auto` und ebenfalls auf dieser Seite. Alles andere
    bleibt None, die App fragt dann nach.

    @param {dict} pred - Ausgabe von detect_scorer.detect_scorer_votes
    @param {object[]} players - Aufstellung aus /recording/timeline
    @param {str} side - Seite, für die das Tor zählte
    @returns {dict} {"scorer": player|None, "assist": player|None,
                     "scorer_color": str, "assist_color": str}
    @example
    attribute_goal({"scorer_color": "pink", "auto": True, ...}, players, "away")
    """
    scorer = person_for(pred.get("scorer_color"), players, side) if pred.get("auto") else None
    assist = None
    if scorer and pred.get("assist_auto"):
        assist = person_for(pred.get("assist_color"), players, side)
        if assist and assist.get("player_id") == scorer.get("player_id"):
            assist = None
    return {"scorer": scorer, "assist": assist,
            "scorer_color": pred.get("scorer_color"),
            "assist_color": pred.get("assist_color")}


def missing_colours(players):
    """Spieler ohne (eindeutige) Farbe, für den Hinweis im Log.

    @param {object[]} players - Aufstellung aus /recording/timeline
    @returns {object[]}
    @example
    missing_colours(players)  # -> [{"player_id": "d", ...}]
    """
    owned = {id(p) for p in colour_owners(players).values()}
    return [p for p in players or [] if id(p) not in owned]
