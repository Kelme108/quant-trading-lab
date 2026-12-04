"""Conveyor batch B-169 (agent, 2026-12-04). Small snap-back ideas: round numbers, band re-entry, climax bars, gaps, cross-market lag."""
from __future__ import annotations

import numpy as np
import pandas as pd

from b3.esteira import Family


def _sgn(long, short):
    return np.asarray(long, bool).astype(int) - np.asarray(short, bool).astype(int)


def _avg_range(ctx):
    return ctx.cached("avg_rng", lambda: ctx.prev_sessions(ctx.h - ctx.l, "mean"))


def _round_number(ctx, p):
    step, pull = float(p["step"]), float(p["pull"])
    up = np.ceil(ctx.o / step) * step
    dn = np.floor(ctx.o / step) * step
    short = (ctx.h >= up) & (ctx.c <= up - pull)
    long = (ctx.l <= dn) & (ctx.c >= dn + pull)
    return _sgn(ctx.cross(long), ctx.cross(short))


def _band_reentry(ctx, p):
    nb, k = ctx.bars(p["n_min"]), p["k"]
    ma = ctx.roll(ctx.c, nb, "mean")
    sd = ctx.roll(ctx.c, nb, "std")
    hi, lo = ma + k * sd, ma - k * sd
    pc = ctx.prev(ctx.c, 1)
    short = (pc > ctx.prev(hi, 1)) & (ctx.c < hi) & (sd > 0)
    long = (pc < ctx.prev(lo, 1)) & (ctx.c > lo) & (sd > 0)
    return _sgn(long, short)


def _climax_fade(ctx, p):
    k = p["vol_k"]
    med = ctx.cached("vol_med", lambda: ctx.same_minute(ctx.v, "median"))
    big = (ctx.v > k * med) & ((ctx.h - ctx.l) > _avg_range(ctx))
    short = big & (ctx.c > ctx.o)
    long = big & (ctx.c < ctx.o)
    return _sgn(ctx.cross(long), ctx.cross(short))


def _late_vwap_gravity(ctx, p):
    w, k = p["window_min"], p["k"]
    vw = ctx.vwap()
    dev = ctx.c / vw - 1.0
    typ = ctx.cached("vw_dev", lambda: ctx.same_minute(np.abs(dev), "mean"))
    late = ctx.minutes_to_close <= w
    short = late & (dev >= k * typ)
    long = late & (dev <= -k * typ)
    return _sgn(ctx.cross(long), ctx.cross(short))


def _bar_gap_fill(ctx, p):
    k = p["k"]
    pc = ctx.prev(ctx.c, 1)
    gap = ctx.o - pc
    thr = k * _avg_range(ctx)
    short = (gap >= thr) & (ctx.c > pc)
    long = (gap <= -thr) & (ctx.c < pc)
    return _sgn(long, short)


def _cross_market_lag(ctx, p):
    nb, k = ctx.bars(p["n_min"]), p["k"]
    oc = ctx.other_close()
    wr = ctx.c / ctx.prev(ctx.c, nb) - 1.0
    xr = oc / ctx.prev(oc, nb) - 1.0
    resid = wr + xr          # index and dollar normally move in opposite directions
    typ = ctx.cached(("resid", nb), lambda: ctx.prev_sessions(np.abs(resid), "mean"))
    short = (resid >= k * typ) & (wr > 0)
    long = (resid <= -k * typ) & (wr < 0)
    return _sgn(ctx.cross(long), ctx.cross(short))


def _day_open_revert(ctx, p):
    k = p["k"]
    r = ctx.c / ctx.day_open - 1.0
    typ = ctx.cached("abs_r", lambda: ctx.same_minute(np.abs(r), "mean"))
    short = (r >= k * typ) & (ctx.c < ctx.o)
    long = (r <= -k * typ) & (ctx.c > ctx.o)
    return _sgn(ctx.cross(long), ctx.cross(short))


def _midday_overshoot(ctx, p):
    nb, k = ctx.bars(p["n_min"]), p["k"]
    ret = ctx.c / ctx.prev(ctx.c, nb) - 1.0
    sd = ctx.cached(("ret_sd", nb), lambda: ctx.prev_sessions(ret, "sd"))
    mid = (ctx.minute >= 11 * 60 + 30) & (ctx.minute < 14 * 60 + 30)
    short = mid & (ret >= k * sd)
    long = mid & (ret <= -k * sd)
    return _sgn(ctx.cross(long), ctx.cross(short))


def _shrinking_run_fade(ctx, p):
    n = int(p["run"])
    rng = ctx.h - ctx.l
    up = np.ones(ctx.n, bool)
    dn = np.ones(ctx.n, bool)
    for i in range(n):
        ci, cj = ctx.prev(ctx.c, i), ctx.prev(ctx.c, i + 1)
        up &= ci > cj
        dn &= ci < cj
    shrink = np.ones(ctx.n, bool)
    for i in range(n - 1):
        shrink &= ctx.prev(rng, i) < ctx.prev(rng, i + 1)
    return _sgn(ctx.cross(dn & shrink), ctx.cross(up & shrink))


def _dry_extreme_fade(ctx, p):
    nb, k = ctx.bars(p["lookback_min"]), p["vol_k"]
    hi = ctx.roll(ctx.h, nb, "max", include_current=False)
    lo = ctx.roll(ctx.l, nb, "min", include_current=False)
    med = ctx.cached("vol_med", lambda: ctx.same_minute(ctx.v, "median"))
    quiet = ctx.v < k * med
    short = quiet & (ctx.h > hi)
    long = quiet & (ctx.l < lo)
    return _sgn(ctx.cross(long), ctx.cross(short))


FAMILIES = [
    Family("E-1688", "Round-number touch snap-back",
           "Resting orders and option hedges cluster at round index levels; a bar that touches one and closes well "
           "back away from it shows the level absorbed the flow, so price tends to keep moving off it a little.",
           {"step": [500, 1000], "pull": [50, 100, 150]}, _round_number, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1689", "Bollinger band re-entry",
           "A close outside the n-bar mean +/- k sd band followed by a close back inside is an overshoot that "
           "fades back toward the mean; small frequent snap-backs.",
           {"n_min": [20, 40, 60], "k": [2.0, 2.5, 3.0]}, _band_reentry, source="assistant reasoning", author="agent"),
    Family("E-1690", "Volume-climax bar fade",
           "A wide bar on several times the usual volume for that minute is a burst of urgent market orders; "
           "liquidity providers then usually push price back a little against it.",
           {"vol_k": [2.0, 3.0, 4.0]}, _climax_fade, source="assistant reasoning", author="agent"),
    Family("E-1691", "Late-session VWAP gravity",
           "In the last hours funds benchmarked to VWAP execute toward it, so a stretched price near the close "
           "drifts back to VWAP.",
           {"window_min": [60, 90, 120], "k": [1.0, 1.5, 2.0]}, _late_vwap_gravity, source="assistant reasoning",
           author="agent"),
    Family("E-1692", "Bar-to-bar gap fill",
           "A bar that opens a sizeable gap from the previous close (fast market, thin book) and has not filled it "
           "tends to retrace toward the previous close.",
           {"k": [0.3, 0.5, 0.8]}, _bar_gap_fill, source="assistant reasoning", author="agent"),
    Family("E-1693", "Index move without dollar support",
           "Index and dollar normally move oppositely; an index move that the dollar did not confirm is flow-driven "
           "and tends to revert.",
           {"n_min": [10, 20, 30], "k": [1.0, 1.5, 2.0]}, _cross_market_lag, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1694", "Day-open stretch revert",
           "Price far from the day's open for that time of day, with a bar turning back toward it, shows stretched "
           "positioning snapping back to the opening reference.",
           {"k": [1.0, 1.5, 2.0]}, _day_open_revert, source="assistant reasoning", author="agent"),
    Family("E-1695", "Midday overshoot fade",
           "In the thin 11:30-14:30 period a short-horizon return beyond k usual sd is an overshoot by few "
           "participants and reverts.",
           {"n_min": [10, 20, 30], "k": [1.5, 2.0, 2.5]}, _midday_overshoot, source="assistant reasoning",
           author="agent"),
    Family("E-1696", "Shrinking-range run fade",
           "A run of same-direction closes with each bar's range smaller than the last shows the push fading; "
           "the last buyers or sellers are exhausted and price ticks back.",
           {"run": [3, 4, 5]}, _shrinking_run_fade, source="assistant reasoning", author="agent"),
    Family("E-1697", "Dry-volume extreme fade",
           "A new n-minute high or low printed on below-normal volume lacks participation, so the poke fails and "
           "price returns inside the range.",
           {"lookback_min": [30, 60, 90], "vol_k": [0.5, 0.75, 1.0]}, _dry_extreme_fade, source="assistant reasoning",
           author="agent"),
]
