"""Conveyor batch B-176 (agent, 2026-12-04). Small snap-back and short-burst ideas: round numbers, shocks, absorption,
traps, hour opens, end-of-day VWAP pull, day-open and VWAP-slope bounces."""
from __future__ import annotations

import numpy as np
import pandas as pd

from b3.esteira import Family


def _round_number(ctx, p):
    step = float(p["step"])
    up = np.floor(ctx.o / step) * step + step
    dn = np.floor(ctx.o / step) * step
    short = (ctx.h >= up) & (ctx.c < up)
    long = (ctx.l <= dn) & (ctx.c > dn)
    return long.astype(int) - short.astype(int)


def _shock_snapback(ctx, p):
    k, n = p["k"], ctx.bars(p["win_min"])
    ret = ctx.c / ctx.prev(ctx.c, 1) - 1.0
    sd = ctx.roll(ret, n, "std", include_current=False)
    short = ret > k * sd
    long = ret < -k * sd
    return long.astype(int) - short.astype(int)


def _wide_bar_fade(ctx, p):
    k = p["k"]
    rng = ctx.h - ctx.l
    med = ctx.cached("rng_med", lambda: ctx.same_minute(rng, "median"))
    loc = (ctx.c - ctx.l) / np.where(rng > 0, rng, np.nan)
    wide = rng > k * med
    short = wide & (loc >= 0.75)
    long = wide & (loc <= 0.25)
    return long.astype(int) - short.astype(int)


def _run_exhaustion(ctx, p):
    nr = int(p["run"])
    dn_run = np.ones(ctx.n, bool)
    up_run = np.ones(ctx.n, bool)
    for i in range(1, nr + 1):
        dn_run &= ctx.prev(ctx.c, i) < ctx.prev(ctx.o, i)
        up_run &= ctx.prev(ctx.c, i) > ctx.prev(ctx.o, i)
    long = dn_run & (ctx.c > ctx.o) & (ctx.c > ctx.prev(ctx.h, 1))
    short = up_run & (ctx.c < ctx.o) & (ctx.c < ctx.prev(ctx.l, 1))
    return long.astype(int) - short.astype(int)


def _hour_open_revert(ctx, p):
    k = p["k"]
    hour = ctx.minute // 60
    ho = pd.Series(ctx.o).groupby([ctx.day, hour]).transform("first").to_numpy()
    dev = ctx.c / ho - 1.0
    typ = ctx.cached("hour_dev", lambda: ctx.same_minute(np.abs(dev), "mean"))
    short = dev > k * typ
    long = dev < -k * typ
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _absorption(ctx, p):
    k, n = p["vol_k"], ctx.bars(p["lookback_min"])
    rng = ctx.h - ctx.l
    vmed = ctx.cached("v_med", lambda: ctx.same_minute(ctx.v, "median"))
    rmed = ctx.cached("rng_med", lambda: ctx.same_minute(rng, "median"))
    hi = ctx.roll(ctx.h, n, "max", include_current=False)
    lo = ctx.roll(ctx.l, n, "min", include_current=False)
    heavy = (ctx.v > k * vmed) & (rng < rmed)
    long = heavy & (ctx.l <= lo)
    short = heavy & (ctx.h >= hi)
    return long.astype(int) - short.astype(int)


def _failed_follow(ctx, p):
    n = ctx.bars(p["lookback_min"])
    hi = ctx.roll(ctx.h, n, "max", include_current=False)
    lo = ctx.roll(ctx.l, n, "min", include_current=False)
    h1, l1, c1 = ctx.prev(ctx.h, 1), ctx.prev(ctx.l, 1), ctx.prev(ctx.c, 1)
    hi1, lo1 = ctx.prev(hi, 1), ctx.prev(lo, 1)
    broke_up = (c1 > hi1)
    broke_dn = (c1 < lo1)
    short = broke_up & (ctx.c < l1)
    long = broke_dn & (ctx.c > h1)
    return long.astype(int) - short.astype(int)


def _eod_vwap_pull(ctx, p):
    k, w = p["k"], p["window_min"]
    vw = ctx.vwap()
    dev = ctx.c / vw - 1.0
    typ = ctx.cached("vw_dev", lambda: ctx.same_minute(np.abs(dev), "mean"))
    inwin = (ctx.minutes_to_close <= w) & (ctx.minutes_to_close > 5)
    short = inwin & (dev > k * typ)
    long = inwin & (dev < -k * typ)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _day_open_bounce(ctx, p):
    n = ctx.bars(p["away_min"])
    above = (ctx.c > ctx.day_open).astype(float)
    below = (ctx.c < ctx.day_open).astype(float)
    was_above = ctx.roll(above, n, "min", include_current=False) == 1
    was_below = ctx.roll(below, n, "min", include_current=False) == 1
    long = was_above & (ctx.l <= ctx.day_open) & (ctx.c > ctx.day_open)
    short = was_below & (ctx.h >= ctx.day_open) & (ctx.c < ctx.day_open)
    return long.astype(int) - short.astype(int)


def _vwap_slope_bounce(ctx, p):
    n = ctx.bars(p["slope_min"])
    vw = ctx.vwap()
    slope = vw - ctx.prev(vw, n)
    long = (slope > 0) & (ctx.l <= vw) & (ctx.c > vw)
    short = (slope < 0) & (ctx.h >= vw) & (ctx.c < vw)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


FAMILIES = [
    Family("E-1758", "Round-number rejection",
           "Index points cluster resting orders at round numbers; a bar that touches the next round level and closes "
           "back below it (or the lower one and closes above) snaps back a little.",
           {"step": [250, 500, 1000]}, _round_number, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1759", "One-bar shock snap-back",
           "A bar return far beyond the recent bar-to-bar volatility is mostly a liquidity sweep by one aggressor; "
           "the next minutes retrace part of it.",
           {"k": [2.5, 3.0, 4.0], "win_min": [30, 60]}, _shock_snapback, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1760", "Wide bar closing at its extreme: fade",
           "A bar much wider than usual for that minute that closes at its edge is an exhausted burst; liquidity "
           "providers lean against it and price gives back part of the bar.",
           {"k": [1.5, 2.0, 3.0]}, _wide_bar_fade, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1761", "Run exhaustion reversal bar",
           "After several same-colour bars, a bar of the opposite colour that engulfs the prior bar's extreme shows "
           "the aggressors stopped; a small bounce follows.",
           {"run": [3, 4, 5]}, _run_exhaustion, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1762", "Hourly-open reversion",
           "Many desks and algorithms benchmark against the hour's open; a stretch away from it beyond the usual "
           "size for that time tends to revert toward it.",
           {"k": [1.5, 2.0, 3.0]}, _hour_open_revert,
           source="assistant reasoning", author="agent"),
    Family("E-1763", "Absorption at a short-term extreme",
           "Heavy volume with a small range at a fresh local low (high) means passive orders absorbed the "
           "aggression; the pressure is spent and price ticks back.",
           {"vol_k": [1.5, 2.0, 3.0], "lookback_min": [20, 30]}, _absorption, markets=("WIN",),
           source="volume-price analysis (absorption)", author="agent"),
    Family("E-1764", "Failed breakout follow-through trap",
           "A close beyond the recent range followed at once by a bar that closes past the breakout bar's opposite "
           "extreme traps breakout traders, whose stops feed the move back.",
           {"lookback_min": [10, 20, 30]}, _failed_follow, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1765", "Late-session VWAP pull",
           "Into the last hour, institutional benchmark flow pulls price toward the day's VWAP; fade stretches "
           "beyond the usual deviation.",
           {"k": [1.0, 1.5, 2.0], "window_min": [45, 90]}, _eod_vwap_pull,
           source="VWAP benchmark execution", author="agent"),
    Family("E-1766", "Day-open retest bounce",
           "After trading on one side of the session open for a while, a retest of the open that closes back on that "
           "side finds support/resistance from the day's positioned traders.",
           {"away_min": [10, 20, 30]}, _day_open_bounce,
           source="assistant reasoning", author="agent"),
    Family("E-1767", "Sloped-VWAP touch bounce",
           "When VWAP is rising (falling), a dip to it that closes back above (below) is bought (sold) by "
           "benchmark-driven buyers, giving a short continuation.",
           {"slope_min": [15, 30, 60]}, _vwap_slope_bounce, markets=("WIN",),
           source="assistant reasoning", author="agent"),
]
