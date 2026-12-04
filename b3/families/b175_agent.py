"""Conveyor batch B-175 (agent, 2026-12-04). Regime-filtered snap-backs and short bursts: efficiency ratio,
median deviation, autocorrelation regimes, block-open stretch, no-demand bars, small continuation patterns."""
from __future__ import annotations

import numpy as np
import pandas as pd

from b3.esteira import Family


def _sig(ctx, long, short):
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _er_extreme_fade(ctx, p):
    n, th = ctx.bars(p["win_min"]), p["er"]
    step = np.abs(ctx.c - ctx.prev(ctx.c, 1))
    path = ctx.roll(step, n, "sum")
    net = np.abs(ctx.c - ctx.prev(ctx.c, n))
    er = net / np.where(path > 0, path, np.nan)
    hi, lo = ctx.roll(ctx.h, n, "max"), ctx.roll(ctx.l, n, "min")
    pos = (ctx.c - lo) / np.where(hi > lo, hi - lo, np.nan)
    chop = er < th
    return _sig(ctx, chop & (pos <= 0.1), chop & (pos >= 0.9))


def _median_dev_fade(ctx, p):
    n, k = ctx.bars(p["win_min"]), p["k"]
    s = pd.Series(ctx.c)
    g = s.groupby(ctx.day)
    med = g.transform(lambda z: z.rolling(n, min_periods=n).median()).to_numpy()
    ad = pd.Series(np.abs(ctx.c - med))
    mad = ad.groupby(ctx.day).transform(lambda z: z.rolling(n, min_periods=n).median()).to_numpy()
    dev = (ctx.c - med) / np.where(mad > 0, mad, np.nan)
    return _sig(ctx, dev <= -k, dev >= k)


def _day_open_recross(ctx, p):
    nb = ctx.bars(p["away_min"])
    below = (ctx.c < ctx.day_open).astype(float)
    above = (ctx.c > ctx.day_open).astype(float)
    was_below = ctx.roll(below, nb, "min", include_current=False) == 1
    was_above = ctx.roll(above, nb, "min", include_current=False) == 1
    return (was_below & (ctx.c > ctx.day_open)).astype(int) - (was_above & (ctx.c < ctx.day_open)).astype(int)


def _staircase(ctx, p):
    m = int(p["steps"])
    up = ((ctx.l > ctx.prev(ctx.l, 1)) & (ctx.c > ctx.prev(ctx.c, 1))).astype(float)
    dn = ((ctx.h < ctx.prev(ctx.h, 1)) & (ctx.c < ctx.prev(ctx.c, 1))).astype(float)
    return _sig(ctx, ctx.roll(up, m, "min") == 1, ctx.roll(dn, m, "min") == 1)


def _piercing(ctx, p):
    f = p["frac"]
    h1, l1, o1, c1 = (ctx.prev(x, 1) for x in (ctx.h, ctx.l, ctx.o, ctx.c))
    rng = ctx.h - ctx.l
    r1 = h1 - l1
    avg = ctx.roll(rng, ctx.bars(30), "mean")
    big = r1 >= avg
    long = big & (c1 < o1) & (ctx.l < l1) & (ctx.c > ctx.o) & (ctx.c > l1 + f * r1)
    short = big & (c1 > o1) & (ctx.h > h1) & (ctx.c < ctx.o) & (ctx.c < h1 - f * r1)
    return long.astype(int) - short.astype(int)


def _drive_pullback(ctx, p):
    nb = ctx.bars(p["drive_min"])
    k = p["k"]
    first = ctx.bar_in_day < nb
    g = pd.DataFrame({"d": ctx.day, "h": np.where(first, ctx.h, np.nan), "l": np.where(first, ctx.l, np.nan)})
    hi0 = g.groupby("d")["h"].transform("max").to_numpy()
    lo0 = g.groupby("d")["l"].transform("min").to_numpy()
    typ = ctx.cached("abs_open_ret", lambda: ctx.prev_sessions(np.abs(ctx.c / ctx.day_open - 1.0), "mean"))
    up_drive = (hi0 / ctx.day_open - 1.0) >= k * typ
    dn_drive = (1.0 - lo0 / ctx.day_open) >= k * typ
    inwin = (ctx.bar_in_day >= nb) & (ctx.bar_in_day < nb + ctx.bars(60))
    mid_up = ctx.day_open + 0.5 * (hi0 - ctx.day_open)
    mid_dn = ctx.day_open - 0.5 * (ctx.day_open - lo0)
    long = inwin & up_drive & (ctx.l <= mid_up) & (ctx.c > mid_up)
    short = inwin & dn_drive & (ctx.h >= mid_dn) & (ctx.c < mid_dn)
    return _sig(ctx, long, short)


def _autocorr(ctx, n):
    r = ctx.c / ctx.prev(ctx.c, 1) - 1.0
    prod = r * ctx.prev(r, 1)
    ac = ctx.roll(prod, n, "sum") / np.where(ctx.roll(r * r, n, "sum") > 0, ctx.roll(r * r, n, "sum"), np.nan)
    avg = ctx.roll(np.abs(r), n, "mean")
    return r, ac, avg


def _neg_ac_fade(ctx, p):
    n, th, k = ctx.bars(p["win_min"]), p["th"], p["k"]
    r, ac, avg = _autocorr(ctx, n)
    reg = ac < -th
    return _sig(ctx, reg & (r <= -k * avg), reg & (r >= k * avg))


def _pos_ac_follow(ctx, p):
    n, th, k = ctx.bars(p["win_min"]), p["th"], p["k"]
    r, ac, avg = _autocorr(ctx, n)
    reg = ac > th
    return _sig(ctx, reg & (r >= k * avg), reg & (r <= -k * avg))


def _block_open_fade(ctx, p):
    bm, k = int(p["block_min"]), p["k"]
    blk = (ctx.minute // bm).astype(int)
    bo = pd.Series(ctx.o).groupby([ctx.day, blk]).transform("first").to_numpy()
    st = ctx.c / bo - 1.0
    typ = ctx.cached(("blk_typ", bm), lambda: ctx.prev_sessions(np.abs(st), "mean"))
    long = (st <= -k * typ) & (ctx.c > ctx.o)
    short = (st >= k * typ) & (ctx.c < ctx.o)
    return _sig(ctx, long, short)


def _no_demand(ctx, p):
    k = p["k"]
    rng = ctx.h - ctx.l
    avg = ctx.roll(rng, ctx.bars(30), "mean")
    quiet = ctx.v < np.minimum(ctx.prev(ctx.v, 1), ctx.prev(ctx.v, 2))
    narrow = rng <= k * avg
    short = quiet & narrow & (ctx.c > ctx.o) & (ctx.c > ctx.prev(ctx.c, 1)) & (ctx.h > ctx.prev(ctx.h, 1))
    long = quiet & narrow & (ctx.c < ctx.o) & (ctx.c < ctx.prev(ctx.c, 1)) & (ctx.l < ctx.prev(ctx.l, 1))
    return long.astype(int) - short.astype(int)


FAMILIES = [
    Family("E-1748", "Choppy-regime range-extreme fade",
           "When the net move over the window is small against the distance travelled (low efficiency ratio) price is "
           "rotating; a close at the window's edge gets sold or bought back by the rotation.",
           {"win_min": [20, 30, 60], "er": [0.2, 0.3, 0.4]}, _er_extreme_fade,
           source="assistant reasoning (Kaufman efficiency ratio as a regime filter)", author="agent"),
    Family("E-1749", "Median-deviation stretch fade",
           "A close far from the rolling median in units of the median absolute deviation is a robust outlier "
           "that market makers lean against.",
           {"win_min": [20, 30, 45], "k": [2.0, 3.0, 4.0]}, _median_dev_fade,
           source="assistant reasoning (robust z-score)", author="agent"),
    Family("E-1750", "Day-open recross follow",
           "After trading on one side of the session open for a while, a close back across it shifts the day's "
           "participants into the other side and gives a short burst.",
           {"away_min": [10, 20, 30]}, _day_open_recross, source="assistant reasoning", author="agent"),
    Family("E-1751", "Higher-low staircase follow",
           "A run of bars each with higher low and higher close shows steady passive bids; the drift usually "
           "carries a little further.",
           {"steps": [3, 4, 5]}, _staircase, source="assistant reasoning", author="agent"),
    Family("E-1752", "Piercing reversal of a sizeable bar",
           "A bar that sweeps the previous (large) bar's extreme and closes back beyond a share of its range "
           "traps the stops it just took.",
           {"frac": [0.5, 0.6, 0.7]}, _piercing, source="candlestick piercing / dark-cloud pattern", author="agent"),
    Family("E-1753", "Opening-drive half pullback",
           "After an opening drive larger than usual, the first pullback to the half of the drive that holds is "
           "entered by those who missed the open.",
           {"drive_min": [10, 15, 30], "k": [0.5, 1.0, 1.5]}, _drive_pullback,
           source="assistant reasoning (opening-drive playbooks)", author="agent"),
    Family("E-1754", "Negative-autocorrelation regime bar fade",
           "When recent bar returns alternate in sign (negative lag-1 autocorrelation), bid-ask bounce dominates and "
           "a large bar tends to be partly reversed.",
           {"win_min": [30, 60], "th": [0.1, 0.2, 0.3], "k": [1.0, 1.5]}, _neg_ac_fade,
           source="assistant reasoning (Roll bid-ask bounce)", author="agent"),
    Family("E-1755", "Positive-autocorrelation regime bar follow",
           "When recent bar returns share a sign (positive lag-1 autocorrelation) execution is being sliced "
           "and a large bar is followed by another in the same direction.",
           {"win_min": [30, 60], "th": [0.1, 0.2, 0.3], "k": [1.0, 1.5]}, _pos_ac_follow,
           source="assistant reasoning (order-splitting persistence)", author="agent"),
    Family("E-1756", "Block-open stretch fade",
           "Within a short clock block price stretched far from the block's open and turning back is pulled back "
           "toward it by block-based algorithmic benchmarks.",
           {"block_min": [15, 30], "k": [1.5, 2.0, 3.0]}, _block_open_fade,
           source="assistant reasoning", author="agent"),
    Family("E-1757", "No-demand / no-supply narrow bar fade",
           "A narrow bar moving with the trend on lower volume than the two before shows no real participation, "
           "so the small move gets given back.",
           {"k": [0.6, 0.8, 1.0]}, _no_demand, source="Wyckoff / volume spread analysis (no demand bar)",
           author="agent"),
]
