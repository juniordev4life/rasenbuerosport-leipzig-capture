"""Spike: join marker switches (marker_parser.py --out) with radar possession
(radar_parser.py --out) and print attack/defence counts per controller colour.

Usage: venv/bin/python src/marker_join.py radar.json markers.json
"""
import collections
import json
import sys

POSS_WINDOW = 2.0        # s before a switch to look for the last owning team
PASS_LEAD = 0.3          # s before the radar release a switch still counts
PASS_TAIL = 1.0          # s after the radar receive a switch still counts


def last_possession(poss: str, fps: float, t: float, window: float = POSS_WINDOW):
    """Last team ("A"/"B") in possession within `window` s before t, else None."""
    i1 = int(t * fps)
    i0 = max(0, int((t - window) * fps))
    seg = [c for c in poss[i0:i1] if c in "AB"]
    return seg[-1] if seg else None


def main() -> None:
    radar = json.load(open(sys.argv[1]))
    markers = json.load(open(sys.argv[2]))
    poss, fps = radar["possession"], radar["fps"]
    owner = radar["summary"]["team_model"]["controllers"]["owner"]  # colour -> team

    classes = collections.Counter()
    per = collections.Counter()
    by_team = collections.defaultdict(list)
    for s in markers["switches"]:
        team = owner.get(s["colour"])
        lp = last_possession(poss, fps, s["t"])
        k = "unknown" if lp is None else ("attack" if lp == team else "defence")
        classes[k] += 1
        per[(team, s["colour"], k)] += 1
        by_team[team].append((s["t"], s["colour"]))

    print("owner", owner)
    print("switch classes", dict(classes))
    for k in sorted(per, key=str):
        print(k, per[k])

    total, hit, agree = collections.Counter(), collections.Counter(), collections.Counter()
    for e in radar["events"]:
        if e["kind"] != "pass":
            continue
        total[e["team"]] += 1
        end = (e["t_receive"] or e["t_release"]) + PASS_TAIL
        cand = [c for t, c in by_team[e["team"]] if e["t_release"] - PASS_LEAD <= t <= end]
        if cand:
            hit[e["team"]] += 1
            if e["controller"] in cand:
                agree[e["team"]] += 1
    print("radar passes", dict(total), "with same-team switch", dict(hit),
          "radar controller among switching colours", dict(agree))


if __name__ == "__main__":
    main()
