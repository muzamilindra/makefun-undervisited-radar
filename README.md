# Undervisited Radar: Rank the Next Roblox Breakout

A program that reads one snapshot of Roblox game records and ranks the
games under 25,000 total visits most likely to pass 100,000 visits
within the next 30 days, likeliest first (at most 10 picks).

## How it works

1. **Read the week.** The platform-wide drift is the median, over the
   established games (visits ≥ 25,000), of (mean daily visits in the
   second half of the 14-day window) / (mean in the first half). A drift
   below 0.90 means a week where nothing breaks out, so the answer is
   an empty list — any pick in such a week scores 0.
2. **Project each eligible game.** Growth is the Theil–Sen slope of
   log1p(daily visits) against day index (robust to one noisy day),
   using only the days since release and only days with visits > 0.
   Games with fewer than three nonzero days are not scored — one or
   two days carry no growth signal and a single big day would inflate
   the projection. The current level is the median of the last three
   nonzero days.
   The slope is capped (0.15, tighter with few nonzero days) and
   floored at −0.05, then decayed 3% per day over a 30-day projection.
3. **Score.** log10(projected total / 100,000), plus bonuses for a high
   favorite rate and long average sessions (signs of staying power),
   minus a penalty for a one-day spike (max / median daily visits
   above 3) and for a very young game whose high level is probably a
   fading launch spike.
4. **Cut by the week's bar.** The score bar depends on the drift
   (0.0 quiet, −0.1 normal, −0.8 viral). Games at or above the bar are
   emitted best-first, at most 10.

Deterministic (no randomness), standard library only, and fast
(~0.05 s per snapshot, far inside the 2 s cap).

## How to run it

Grading mode — reads the single `*.in` file in `/input` and writes
`/output/<id>.out`:

```sh
python3 main.py
```

Explicit paths (local testing):

```sh
python3 main.py examples/input/p01.in /tmp/p01.out
```

Or pipe a snapshot through stdin/stdout:

```sh
python3 main.py < examples/input/p01.in
```

Any error produces `{"ranked": []}` rather than a crash.

## How it was tuned

The constants (slope caps, 3%/day decay, favorite/session weights,
spike and young-game penalties, drift thresholds and score bars) were
tuned and validated against the kit's 12 public practice snapshots
(three quiet, three normal, three viral, three no-breakout weeks) plus
the worked example, scoring each with the kit's checker. All 13 cases
pass their bars; the worked example scores 1.0 with exactly
`{"ranked": ["g114"]}`.
