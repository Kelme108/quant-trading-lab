"""Conveyor batch B-159 (agent, 2026-12-02). Mixed WIN ideas: wick absorption, nested compression, clock-hour checks, NR-n, midpoints, climaxes, bar-body growth, hour-open and EMA/VWAP anchors."""
from __future__ import annotations

import numpy as np
import pandas as pd

from b3.esteira import Family


def _d(long, short):
    return np.asarray(long).astype(int) - np.asarray(short).astype(int)


def _wick_imbalance(ctx, p):
    nb, k = ctx.bars(p["win_min"]), p["k"]
    rng = ctx.h - ctx.l
    safe = np.where(rng > 0, rng, np.nan)
    lw = np.minimum(ctx.o, ctx.c) - ctx.l
    uw = ctx.h - np.maximum(ctx.o, ctx.c)
    imb = np.nan_to_num((lw - uw) / safe)
    m = ctx.roll(imb, nb, "mean")
    return _d(ctx.cross(m >= k), ctx.cross(m <= -k))


def _nested_compression(ctx, p):
    ns = ctx.bars(p["short_min"])
    nl = ctx.bars(p["short_min"] * p["long_mult"])
    hs = ctx.roll(ctx.h, ns, "max", include_current=False)
    ls = ctx.roll(ctx.l, ns, "min", include_current=False)
    hl = ctx.roll(ctx.h, nl, "max", include_current=False)
    ll = ctx.roll(ctx.l, nl, "min", include_current=False)
    comp = (hs - ls) <= 0.35 * (hl - ll)
    return _d(comp & (ctx.c > hs), comp & (ctx.c < ls))


def _hourly_vwap_side(ctx, p):
    k = p["k"]
    vw = ctx.vwap()
    dev = ctx.c / vw - 1.0
    typ = ctx.cached("abs_dev_same_minute", lambda: ctx.same_minute(np.abs(dev), "mean"))
    hourly = (ctx.minute % 60 == 0) & (ctx.minute >= 600) & (ctx.minute <= 960)
    return _d(hourly & (dev >= k * typ), hourly & (dev <= -k * typ))


def _nr_break(ctx, p):
    n = int(p["n"])
    rng = ctx.h - ctx.l
    rmin = ctx.roll(rng, n, "min")
    pr, prm = ctx.prev(rng, 1), ctx.prev(rmin, 1)
    nr = (pr <= prm) & (pr > 0)
    return _d(nr & (ctx.c > ctx.prev(ctx.h, 1)), nr & (ctx.c < ctx.prev(ctx.l, 1)))


def _midpoint_cross(ctx, p):
    nb = ctx.bars(p["stay_min"])
    mid = (ctx.session_high() + ctx.session_low()) / 2.0
    was_below = ctx.roll((ctx.c < mid).astype(float), nb, "min", include_current=False) == 1
    was_above = ctx.roll((ctx.c > mid).astype(float), nb, "min", include_current=False) == 1
    return _d(was_below & (ctx.c > mid), was_above & (ctx.c < mid))


def _volume_climax_fade(ctx, p):
    nb, k = ctx.bars(p["lookback_min"]), p["k"]
    hi = ctx.roll(ctx.h, nb, "max", include_current=False)
    lo = ctx.roll(ctx.l, nb, "min", include_current=False)
    med = ctx.cached("vol_med20", lambda: ctx.same_minute(ctx.v, "median"))
    heavy = ctx.v >= k * med
    mid = (ctx.h + ctx.l) / 2.0
    short = heavy & (ctx.h > hi) & (ctx.c < mid)
    long = heavy & (ctx.l < lo) & (ctx.c > mid)
    return _d(long, short)


def _wide_bar_midpoint_fail(ctx, p):
    k = p["k"]
    rng = ctx.h - ctx.l
    avg = ctx.cached("rng_avg20", lambda: ctx.prev_sessions(rng, "mean"))
    wide = ctx.prev(rng, 1) >= k * avg
    po, pc = ctx.prev(ctx.o, 1), ctx.prev(ctx.c, 1)
    mid1 = (ctx.prev(ctx.h, 1) + ctx.prev(ctx.l, 1)) / 2.0
    short = wide & (pc > po) & (ctx.c < mid1)
    long = wide & (pc < po) & (ctx.c > mid1)
    return _d(long, short)


def _growing_bodies(ctx, p):
    k = p["k"]
    b = ctx.c - ctx.o
    ab = np.abs(b)
    typ = ctx.cached("body_avg20", lambda: ctx.prev_sessions(ab, "mean"))
    b1, b2 = ctx.prev(b, 1), ctx.prev(b, 2)
    a1, a2 = np.abs(b1), np.abs(b2)
    grow = (ab > a1) & (a1 > a2) & (ab >= k * typ)
    up = grow & (b > 0) & (b1 > 0) & (b2 > 0)
    dn = grow & (b < 0) & (b1 < 0) & (b2 < 0)
    return _d(ctx.cross(up), ctx.cross(dn))


def _hour_open_cross(ctx, p):
    m = p["into_min"]
    key = ctx.day.astype(np.int64) * 24 + (ctx.minute // 60).astype(np.int64)
    ho = pd.Series(ctx.o).groupby(key).transform("first").to_numpy()
    ok = (ctx.minute % 60) >= m
    pc = ctx.prev(ctx.c, 1)
    up = ok & (ctx.c > ho) & (pc <= ho)
    dn = ok & (ctx.c < ho) & (pc >= ho)
    return _d(up, dn)


def _ema_vwap_cross(ctx, p):
    n = ctx.bars(p["ema_min"])
    e = ctx.cached(("ema_c", n), lambda: ctx.ema(ctx.c, max(2, n)))
    vw = ctx.vwap()
    return _d(ctx.cross(e > vw), ctx.cross(e < vw))


W = ("WIN",)

FAMILIES = [
    Family("E-1588", "Cumulative wick-imbalance follow",
           "When lower wicks dominate upper wicks over a window, passive buyers are absorbing sell orders at the bar lows; the "
           "sellers run out and price follows up (and the mirror for upper wicks).",
           {"win_min": [10, 20, 30], "k": [0.2, 0.3, 0.4]}, _wick_imbalance,
           source="assistant reasoning", author="agent", markets=W),
    Family("E-1589", "Nested range contraction break",
           "A short recent box much narrower than the longer box means volatility is coiled; a close beyond the short box "
           "releases stops resting on both sides, follow it.",
           {"short_min": [10, 15, 20], "long_mult": [3, 4, 6]}, _nested_compression,
           source="assistant reasoning", author="agent", markets=W),
    Family("E-1590", "Clock-hour VWAP side follow",
           "On the hour, institutions rebalance and flow desks check against VWAP; when price is stretched from VWAP by more "
           "than usual for that time the side holds into the next minutes.",
           {"k": [0.5, 1.0, 1.5]}, _hourly_vwap_side,
           source="assistant reasoning", author="agent", markets=W),
    Family("E-1591", "NR-n narrowest-bar break",
           "The narrowest bar of the last n marks the lowest-effort pause (Crabel NR4/NR7); the next close beyond it "
           "starts the expansion.",
           {"n": [4, 7, 10]}, _nr_break,
           source="Crabel NR4/NR7 narrow-range idea, assistant reasoning", author="agent", markets=W),
    Family("E-1592", "Session-midpoint cross after a stay",
           "After price lives on one side of the session's range midpoint, a close across it shows the other side taking "
           "control of the auction; follow the cross.",
           {"stay_min": [20, 40, 60]}, _midpoint_cross,
           source="assistant reasoning", author="agent", markets=W),
    Family("E-1593", "Volume-climax extreme fade",
           "A new window extreme on heavy volume that closes in the opposite half of the bar is a climax where aggressive "
           "late traders are trapped; fade it.",
           {"lookback_min": [20, 40, 60], "k": [2.0, 3.0]}, _volume_climax_fade,
           source="volume-price analysis climax concept, assistant reasoning", author="agent", markets=W),
    Family("E-1594", "Wide-bar midpoint failure fade",
           "After an unusually wide bar, a next bar closing back through its midpoint shows the impulse was absorbed; "
           "fade the wide bar.",
           {"k": [1.5, 2.0, 3.0]}, _wide_bar_midpoint_fail,
           source="assistant reasoning", author="agent", markets=W),
    Family("E-1595", "Growing-body three-bar follow",
           "Three same-direction bars with each body larger than the last show participation increasing, not fading; "
           "follow when the latest body is not small versus usual.",
           {"k": [0.5, 1.0, 1.5]}, _growing_bodies,
           source="assistant reasoning", author="agent", markets=W),
    Family("E-1596", "Clock-hour open cross follow",
           "The open of each clock hour is a reference for hourly algorithms and desks; a cross of it a few minutes into "
           "the hour shows the hour's direction being chosen; follow.",
           {"into_min": [10, 20, 30]}, _hour_open_cross,
           source="assistant reasoning", author="agent", markets=W),
    Family("E-1597", "EMA-VWAP cross follow",
           "When a short EMA crosses the session VWAP, recent trade is moving to the other side of the day's average "
           "cost basis, a change in who is in profit; follow.",
           {"ema_min": [10, 20, 40]}, _ema_vwap_cross,
           source="assistant reasoning", author="agent", markets=W),
]
