"""Conveyor batch B-164 (agent, 2026-12-03). Short snap-back and short-burst ideas built on single-bar and two-bar shapes."""
from __future__ import annotations

import numpy as np
import pandas as pd

from b3.esteira import Family


def _ar(ctx, n=14):
    rng = ctx.h - ctx.l
    return ctx.cached(("ar", n), lambda: ctx.roll(rng, n, "mean", include_current=False))


def _outside_fade(ctx, p):
    k = p["k"]
    rng = ctx.h - ctx.l
    ph, pl = ctx.prev(ctx.h, 1), ctx.prev(ctx.l, 1)
    out = (ctx.h > ph) & (ctx.l < pl) & (rng >= k * _ar(ctx))
    up = out & (ctx.c > ph)
    dn = out & (ctx.c < pl)
    return ctx.cross(dn).astype(int) - ctx.cross(up).astype(int)


def _block_open_cross(ctx, p):
    bm = int(p["block_min"])
    g = pd.DataFrame({"d": ctx.day, "b": ctx.minute // bm, "o": ctx.o})
    grp = g.groupby(["d", "b"])
    bo = grp["o"].transform("first").to_numpy()
    idx = grp.cumcount().to_numpy()
    up = ctx.cross(ctx.c > bo) & (idx >= 1)
    dn = ctx.cross(ctx.c < bo) & (idx >= 1)
    return up.astype(int) - dn.astype(int)


def _stale_extreme_fade(ctx, p):
    stale = p["stale_min"]
    bid = ctx.bar_in_day.astype(float)
    newh = ctx.h > ctx.session_high(False)
    newl = ctx.l < ctx.session_low(False)
    lh = pd.Series(np.where(newh, bid, np.nan)).groupby(ctx.day).ffill().to_numpy()
    ll = pd.Series(np.where(newl, bid, np.nan)).groupby(ctx.day).ffill().to_numpy()
    age_h = (bid - ctx.prev(lh, 1)) * ctx.tf
    age_l = (bid - ctx.prev(ll, 1)) * ctx.tf
    short = newh & (age_h >= stale) & (ctx.c < ctx.o)
    long = newl & (age_l >= stale) & (ctx.c > ctx.o)
    return long.astype(int) - short.astype(int)


def _tweezer(ctx, p):
    tol = p["tol"]
    ar = _ar(ctx)
    nb = ctx.bars(30)
    lo = ctx.roll(ctx.l, nb, "min")
    hi = ctx.roll(ctx.h, nb, "max")
    l1, h1 = ctx.prev(ctx.l, 1), ctx.prev(ctx.h, 1)
    o1, c1 = ctx.prev(ctx.o, 1), ctx.prev(ctx.c, 1)
    long = (np.abs(ctx.l - l1) <= tol * ar) & (c1 < o1) & (ctx.c > ctx.o) & (ctx.l <= lo + tol * ar)
    short = (np.abs(ctx.h - h1) <= tol * ar) & (c1 > o1) & (ctx.c < ctx.o) & (ctx.h >= hi - tol * ar)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _close_location_streak(ctx, p):
    n, thr = int(p["n"]), p["thr"]
    rng = ctx.h - ctx.l
    clv = np.where(rng > 0, (ctx.c - ctx.l) / np.where(rng > 0, rng, 1.0), 0.5)
    top = ctx.roll((clv >= 1 - thr).astype(float), n, "min") == 1
    bot = ctx.roll((clv <= thr).astype(float), n, "min") == 1
    return ctx.cross(top).astype(int) - ctx.cross(bot).astype(int)


def _breakout_retest(ctx, p):
    nb = ctx.bars(p["lookback_min"])
    hi = ctx.roll(ctx.h, nb, "max", include_current=False)
    lo = ctx.roll(ctx.l, nb, "min", include_current=False)
    hi1, lo1 = ctx.prev(hi, 1), ctx.prev(lo, 1)
    c1 = ctx.prev(ctx.c, 1)
    long = (c1 > hi1) & (ctx.l <= hi1) & (ctx.c > hi1)
    short = (c1 < lo1) & (ctx.h >= lo1) & (ctx.c < lo1)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _pin_bar(ctx, p):
    frac, nb = p["wick_frac"], ctx.bars(p["lookback_min"])
    rng = ctx.h - ctx.l
    safe = np.where(rng > 0, rng, 1.0)
    lw = (np.minimum(ctx.o, ctx.c) - ctx.l) / safe
    uw = (ctx.h - np.maximum(ctx.o, ctx.c)) / safe
    lo = ctx.roll(ctx.l, nb, "min")
    hi = ctx.roll(ctx.h, nb, "max")
    big = rng >= 0.8 * _ar(ctx)
    long = big & (lw >= frac) & (ctx.l <= lo)
    short = big & (uw >= frac) & (ctx.h >= hi)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _streak_exhaust(ctx, p):
    n, k = int(p["n"]), p["k"]
    d = ctx.c - ctx.prev(ctx.c, 1)
    dn = ctx.roll((d < 0).astype(float), n, "min") == 1
    up = ctx.roll((d > 0).astype(float), n, "min") == 1
    move = ctx.prev(ctx.c, n) - ctx.c
    ar = _ar(ctx)
    long = dn & (move >= k * ar)
    short = up & (-move >= k * ar)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _micro_gap_fill(ctx, p):
    g = p["gap_frac"]
    pc = ctx.prev(ctx.c, 1)
    ar = _ar(ctx)
    long = (ctx.o <= pc - g * ar) & (ctx.c > pc)
    short = (ctx.o >= pc + g * ar) & (ctx.c < pc)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _failed_higher_high(ctx, p):
    nb = ctx.bars(p["lookback_min"])
    hi = ctx.roll(ctx.h, nb, "max", include_current=False)
    lo = ctx.roll(ctx.l, nb, "min", include_current=False)
    pc = ctx.prev(ctx.c, 1)
    short = (ctx.h > hi) & (ctx.c < pc)
    long = (ctx.l < lo) & (ctx.c > pc)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


FAMILIES = [
    Family("E-1638", "Outside-bar sweep fade",
           "A bar whose range engulfs the previous bar and is wide for the moment, closing beyond one side, has swept the stops on both sides; "
           "the sweeper is done and liquidity providers give part of it back, so fade the close.",
           {"k": [1.0, 1.5, 2.0]}, _outside_fade, source="assistant reasoning", author="agent"),
    Family("E-1639", "Block-open reclaim",
           "Algos slicing in 10-30 minute blocks anchor on the block's opening price; a close across it after the block's first bar "
           "shows the block's side is chosen and a small burst follows.",
           {"block_min": [10, 15, 30]}, _block_open_cross, source="assistant reasoning", author="agent"),
    Family("E-1640", "Stale-extreme re-poke fade",
           "A new session high after a long quiet stretch since the last one is a stop poke at an old level; if the bar closes red "
           "the pokers are trapped and the price slips back (mirror at lows).",
           {"stale_min": [30, 60, 90]}, _stale_extreme_fade, source="assistant reasoning", author="agent"),
    Family("E-1641", "Tweezer bottom/top at the window extreme",
           "Two consecutive bars of opposite colour with almost equal lows (highs) at the 30-minute extreme show the same level defended twice; "
           "a small bounce follows.",
           {"tol": [0.1, 0.2, 0.3]}, _tweezer, source="assistant reasoning", author="agent"),
    Family("E-1642", "Close-location streak follow",
           "Several bars in a row closing near their highs (lows) mean buyers (sellers) win the last seconds of every bar, taking the book; "
           "the next few ticks tend to continue.",
           {"n": [2, 3, 4], "thr": [0.25, 0.35]}, _close_location_streak, source="assistant reasoning", author="agent"),
    Family("E-1643", "Breakout retest hold",
           "After a close above the prior-window high, a next bar that dips back to the level and closes above it shows the broken level "
           "now holds as support; the follow-up burst is small and frequent.",
           {"lookback_min": [20, 30, 60]}, _breakout_retest, source="assistant reasoning", author="agent"),
    Family("E-1644", "Pin bar at the window extreme",
           "A bar with a long wick into the window low (high) closing away from it shows the probe was absorbed by passive orders; "
           "price usually bounces a few ticks.",
           {"wick_frac": [0.5, 0.6, 0.7], "lookback_min": [20, 30]}, _pin_bar, source="assistant reasoning", author="agent"),
    Family("E-1645", "Streak exhaustion with size",
           "Several consecutive lower (higher) closes covering a large distance for the current bar size mean urgent sellers (buyers) "
           "have spent themselves; liquidity providers see a small snap-back.",
           {"n": [4, 5, 6], "k": [1.5, 2.5, 3.5]}, _streak_exhaust, source="assistant reasoning", author="agent"),
    Family("E-1646", "Micro-gap fill",
           "A bar that opens clearly below (above) the previous close and closes back above (below) it shows the gap orders were absorbed "
           "within the minute; the fill buyers (sellers) carry a little further.",
           {"gap_frac": [0.2, 0.35, 0.5]}, _micro_gap_fill, source="assistant reasoning", author="agent"),
    Family("E-1647", "Failed new-high close",
           "A bar that prints a new window high but closes below the previous close shows buyers could not hold the poke; "
           "the trapped late buyers sell and the price slips back (mirror at lows).",
           {"lookback_min": [10, 20, 30]}, _failed_higher_high, source="assistant reasoning", author="agent"),
]
