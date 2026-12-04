"""Undervisited Radar: rank the next Roblox breakout.

Method
------
The snapshot is one simulated week of one of four kinds (quiet, normal,
viral, or a week where nothing breaks out).  The kind is not labelled, so
it is inferred from the platform-wide drift of the established games
(visits >= 25,000): the median, over those games, of (mean daily visits
in the second half of the 14-day window) / (mean daily visits in the
first half).  A drift below 0.90 means a no-breakout week, so the program
emits an empty list -- any pick in such a week scores 0.

Otherwise each eligible game (visits < 25,000) is scored by projecting
its next 30 days:

* Only the days since release are used, and only days with visits > 0.
  A game needs at least three nonzero days to be scored at all: with
  one or two days there is no growth signal, and a single big day
  otherwise inflates the projection and crowds out real breakouts.
  The growth rate is the Theil-Sen slope (median pairwise slope) of
  log1p(daily visits) against day index, which is robust to one noisy
  day.  The current level is the median of the last three nonzero days.
* The slope is capped (0.15 normally, tighter when very few nonzero
  days were observed) and floored at -0.05, then decayed 3% per day
  over the 30-day projection, so growth compounds but fades:
  total = visits + sum over 30 days of level * prod exp(slope * 0.97**t).
* The score is log10(projected total / 100,000) -- the breakout bar --
  plus bonuses for a high favorite rate and long sessions (both noisy
  signs of staying power), minus a penalty for a one-day spike
  (max / median daily visits above 3) and a penalty for a very young
  game whose high level is probably a launch spike that fades.

A score bar that depends on the week's drift keeps quiet weeks picky
and lets viral weeks pick more freely.  Games scoring at or above the
bar are emitted best-first, at most ten.  The program is deterministic
(no randomness anywhere) and uses only the Python standard library.
"""

import json
import math
import os
import statistics
import sys

ELIGIBLE_MAX_VISITS = 25000
BREAKOUT_VISITS = 100000
HORIZON_DAYS = 30
DECAY = 0.97
SLOPE_CAP = 0.15
SLOPE_CAP_SOME = 0.12       # 3-4 nonzero days observed
SLOPE_FLOOR = -0.05
MIN_NONZERO_DAYS = 3       # fewer nonzero days: no growth signal, skip
NO_BREAKOUT_DRIFT = 0.90
QUIET_DRIFT = 0.99
VIRAL_DRIFT = 1.10
BAR_QUIET = 0.0
BAR_NORMAL = -0.1
BAR_VIRAL = -0.8
FAVORITE_BASE = 0.07
SESSION_BASE = 15.0
WEIGHT_FAVORITES = 0.30
WEIGHT_SESSION = 0.45
WEIGHT_SPIKE = 0.70
SPIKE_THRESHOLD = 3.0
YOUNG_AGE = 5
YOUNG_LEVEL = 1500
YOUNG_PENALTY = 0.6
MAX_PICKS = 10


def _median(values):
    return statistics.median(values)


def _theil_sen_slope(xs, ys):
    """Median pairwise slope of ys against xs; 0.0 with < 2 points."""
    if len(xs) < 2:
        return 0.0
    slopes = []
    for i in range(len(xs)):
        for j in range(i + 1, len(xs)):
            slopes.append((ys[j] - ys[i]) / (xs[j] - xs[i]))
    return _median(slopes)


def _week_drift(games):
    """Median second-half / first-half daily-visits ratio of big games.

    Falls back to all games when no game has >= 25,000 visits, and to
    1.0 (flat) when no usable ratio exists at all.
    """
    for pool in ([g for g in games if g.get("visits", 0) >= ELIGIBLE_MAX_VISITS],
                 games):
        ratios = []
        for game in pool:
            daily = game.get("daily_visits") or []
            half = len(daily) // 2
            if half == 0:
                continue
            first = sum(daily[:half]) / float(half)
            second = sum(daily[half:]) / float(len(daily) - half)
            if first > 0:
                ratios.append(second / first)
        if ratios:
            return _median(ratios)
    return 1.0


def _score_game(game):
    """Projected-breakout score for one eligible game, or None to skip."""
    daily = game.get("daily_visits") or []
    age = game.get("days_since_release", 0)
    if 0 < age < len(daily):
        window = daily[-age:]
    else:
        window = daily
    nonzero = [(i, v) for i, v in enumerate(window) if v > 0]
    if len(nonzero) < MIN_NONZERO_DAYS:
        return None
    count = len(nonzero)
    values = [v for _, v in nonzero]

    raw_slope = _theil_sen_slope(
        [i for i, _ in nonzero], [math.log1p(v) for _, v in nonzero])
    if count <= 4:
        cap = SLOPE_CAP_SOME
    else:
        cap = SLOPE_CAP
    slope = max(SLOPE_FLOOR, min(cap, raw_slope))

    level = _median(values[-3:])
    typical = _median(values)
    spike = max(values) / max(1.0, typical)

    visits = game.get("visits", 0)
    total = float(visits)
    multiplier = 1.0
    for t in range(HORIZON_DAYS):
        multiplier *= math.exp(slope * (DECAY ** t))
        total += level * multiplier
        if total > 1e12:
            break

    favorite_rate = game.get("favorites", 0) / max(1, visits)
    session = game.get("avg_session_min", 0) or 0
    score = math.log10(max(1.0, total) / BREAKOUT_VISITS)
    score += WEIGHT_FAVORITES * math.log10(
        max(0.005, favorite_rate) / FAVORITE_BASE)
    score += WEIGHT_SESSION * math.log10(max(1.0, session) / SESSION_BASE)
    if spike > SPIKE_THRESHOLD:
        score -= WEIGHT_SPIKE * math.log10(spike / SPIKE_THRESHOLD)
    if age <= YOUNG_AGE and level > YOUNG_LEVEL:
        score -= YOUNG_PENALTY
    return score


def rank_snapshot(snapshot):
    """Return the ranked list of game ids for one snapshot dict."""
    games = snapshot.get("games") or []
    drift = _week_drift(games)
    if drift < NO_BREAKOUT_DRIFT:
        return []
    if drift < QUIET_DRIFT:
        bar = BAR_QUIET
    elif drift < VIRAL_DRIFT:
        bar = BAR_NORMAL
    else:
        bar = BAR_VIRAL

    scored = []
    for game in games:
        if game.get("visits", 0) >= ELIGIBLE_MAX_VISITS:
            continue
        score = _score_game(game)
        if score is not None and score >= bar:
            scored.append((score, game["id"]))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [gid for _, gid in scored[:MAX_PICKS]]


def _resolve_paths(argv):
    """Work out (input_path, output_path) from argv or the /input mount.

    argv: [input] or [input, output].  Without argv, scan /input for the
    single *.in file and write /output/<id>.out.  With neither, fall
    back to stdin/stdout (None, None).
    """
    if len(argv) >= 3:
        return argv[1], argv[2]
    if len(argv) == 2:
        return argv[1], None
    input_dir = "/input"
    output_dir = "/output"
    if os.path.isdir(input_dir):
        inputs = sorted(
            name for name in os.listdir(input_dir) if name.endswith(".in"))
        if inputs:
            name = inputs[0]
            return (os.path.join(input_dir, name),
                    os.path.join(output_dir, name[:-3] + ".out"))
    return None, None


def main(argv):
    input_path, output_path = _resolve_paths(argv)
    ranked = []
    try:
        if input_path is not None:
            with open(input_path, "r", encoding="utf-8-sig") as handle:
                snapshot = json.load(handle)
        else:
            snapshot = json.load(sys.stdin)
        ranked = rank_snapshot(snapshot)
    except Exception:
        ranked = []
    payload = json.dumps({"ranked": ranked}) + "\n"
    try:
        if output_path is not None:
            parent = os.path.dirname(output_path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(output_path, "w", encoding="utf-8") as handle:
                handle.write(payload)
        else:
            sys.stdout.write(payload)
    except Exception:
        # Last resort: never crash without an answer on stdout.
        try:
            sys.stdout.write(json.dumps({"ranked": []}) + "\n")
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
