"""Conveyor batch B-171 (agent, 2026-12-04). Small, frequent snap-back / short-burst ideas for WIN (and one dollar idea)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from b3.esteira import Family


def _sgn(long, short):
    return long.astype(int) - short.astype(int)


def _bollinger_reentry(ctx, p):
    n, k = int(p["n"]), p["k"]
    m = ctx.roll(ctx.c, n, "mean")
    s = ctx.roll(ctx.c, n, "std")
    pm, ps_ = ctx.prev(m, 1), ctx.prev(s, 1)
    pc = ctx.prev(ctx.c, 1)
    long = (pc < pm - k * ps_) & (ctx.c >= pm - k * ps_) & (ps_ > 0)
    short = (pc > pm + k * ps_) & (ctx.c <= pm + k * ps_) & (ps_ > 0)
    return _sgn(long, short)


def _range_floor_bounce(ctx, p):
    nb, q = ctx.bars(p["win_min"]), p["edge"]
    hi = ctx.roll(ctx.h, nb, "max", include_current=False)
    lo = ctx.roll(ctx.l, nb, "min", include_current=False)
    rng = hi - lo
    pc = ctx.prev(ctx.c, 1)
    low_zone = (pc <= lo + q * rng) & (rng > 0)
    high_zone = (pc >= hi - q * rng) & (rng > 0)
    long = low_zone & (ctx.c > ctx.o) & (ctx.c > pc)
    short = high_zone & (ctx.c < ctx.o) & (ctx.c < pc)
    return _sgn(ctx.cross(long), ctx.cross(short))


def _climax_volume_extreme(ctx, p):
    k, nb = p["vol_k"], ctx.bars(p["win_min"])
    med = ctx.cached("v_med_sm", lambda: ctx.same_minute(ctx.v, "median"))
    lo = ctx.roll(ctx.l, nb, "min", include_current=False)
    hi = ctx.roll(ctx.h, nb, "max", include_current=False)
    mid = (ctx.h + ctx.l) / 2
    heavy = ctx.v > k * med
    long = heavy & (ctx.l < lo) & (ctx.c > mid)
    short = heavy & (ctx.h > hi) & (ctx.c < mid)
    return _sgn(long, short)


def _late_vwap_stretch(ctx, p):
    k, tail = p["k"], p["tail_min"]
    vw = ctx.vwap()
    rng = ctx.cached("rng_mean", lambda: ctx.roll(ctx.h - ctx.l, ctx.bars(30), "mean"))
    late = ctx.minutes_to_close <= tail
    dist = ctx.c - vw
    pd_ = ctx.prev(dist, 1)
    prng = ctx.prev(rng, 1)
    short = late & (pd_ > k * prng) & (ctx.c < ctx.prev(ctx.c, 1))
    long = late & (pd_ < -k * prng) & (ctx.c > ctx.prev(ctx.c, 1))
    return _sgn(ctx.cross(long), ctx.cross(short))


def _first_bar_reversal(ctx, p):
    nb = ctx.bars(p["open_min"])
    first = ctx.bar_in_day < nb
    g = pd.DataFrame({"d": ctx.day, "h": np.where(first, ctx.h, np.nan), "l": np.where(first, ctx.l, np.nan)})
    h0 = g.groupby("d")["h"].transform("max").to_numpy()
    l0 = g.groupby("d")["l"].transform("min").to_numpy()
    mid0 = (h0 + l0) / 2
    done = (ctx.bar_in_day >= nb) & (ctx.bar_in_day < nb + ctx.bars(p["open_min"] * 2))
    # the opening block closed in its upper/lower quarter; a close back through the block midpoint fades it
    last_first = pd.Series(np.where(ctx.bar_in_day == nb - 1, ctx.c, np.nan)).groupby(ctx.day).transform("max").to_numpy()
    rng = h0 - l0
    up_block = last_first >= h0 - 0.25 * rng
    dn_block = last_first <= l0 + 0.25 * rng
    short = done & up_block & (ctx.c < mid0) & (rng > 0)
    long = done & dn_block & (ctx.c > mid0) & (rng > 0)
    return _sgn(ctx.cross(long), ctx.cross(short))


def _twin_wick(ctx, p):
    f = p["wick_frac"]
    rng = ctx.h - ctx.l
    up_w = ctx.h - np.maximum(ctx.o, ctx.c)
    lo_w = np.minimum(ctx.o, ctx.c) - ctx.l
    with np.errstate(divide="ignore", invalid="ignore"):
        uw = (up_w >= f * rng) & (rng > 0)
        lw = (lo_w >= f * rng) & (rng > 0)
    twin_up = uw & ctx.prev(uw.astype(float), 1).astype(bool) & (ctx.h >= ctx.prev(ctx.h, 1) * (1 - p["tol"]))
    twin_dn = lw & ctx.prev(lw.astype(float), 1).astype(bool) & (ctx.l <= ctx.prev(ctx.l, 1) * (1 + p["tol"]))
    return _sgn(twin_dn, twin_up)


def _stoch_oversold_turn(ctx, p):
    nb, th = ctx.bars(p["win_min"]), p["th"]
    hi = ctx.roll(ctx.h, nb, "max")
    lo = ctx.roll(ctx.l, nb, "min")
    rng = hi - lo
    with np.errstate(divide="ignore", invalid="ignore"):
        pos = np.where(rng > 0, (ctx.c - lo) / rng, 0.5)
    ppos = ctx.prev(pos, 1)
    long = (ppos <= th) & (pos > th)
    short = (ppos >= 1 - th) & (pos < 1 - th)
    return _sgn(long, short)


def _gap_bar_fill(ctx, p):
    k = p["k"]
    rng = ctx.cached("rng_mean20", lambda: ctx.roll(ctx.h - ctx.l, ctx.bars(20), "mean"))
    prng = ctx.prev(rng, 1)
    pc = ctx.prev(ctx.c, 1)
    up_gap = (ctx.o - pc) > k * prng
    dn_gap = (pc - ctx.o) > k * prng
    short = up_gap & (ctx.c < ctx.o) & (prng > 0)
    long = dn_gap & (ctx.c > ctx.o) & (prng > 0)
    return _sgn(long, short)


def _two_bar_exhaust(ctx, p):
    k = p["k"]
    rng = ctx.cached("rng_mean30", lambda: ctx.roll(ctx.h - ctx.l, ctx.bars(30), "mean"))
    prng = ctx.prev(rng, 2)
    move = ctx.c - ctx.prev(ctx.c, 2)
    v1, v0 = ctx.prev(ctx.v, 1), ctx.v
    fade_vol = v0 < v1
    short = (move > k * prng) & fade_vol & (ctx.c > ctx.prev(ctx.c, 1)) & (ctx.prev(ctx.c, 1) > ctx.prev(ctx.c, 2))
    long = (move < -k * prng) & fade_vol & (ctx.c < ctx.prev(ctx.c, 1)) & (ctx.prev(ctx.c, 1) < ctx.prev(ctx.c, 2))
    return _sgn(ctx.cross(long), ctx.cross(short))


def _ema_slope_dip(ctx, p):
    n, m = int(p["ema_bars"]), int(p["slope_bars"])
    ema = ctx.cached(("ema_sd", n), lambda: ctx.ema(ctx.c, n))
    slope_up = ema > ctx.prev(ema, m)
    slope_dn = ema < ctx.prev(ema, m)
    pc = ctx.prev(ctx.c, 1)
    pema = ctx.prev(ema, 1)
    long = slope_up & (pc < pema) & (ctx.c > ema)
    short = slope_dn & (pc > pema) & (ctx.c < ema)
    return _sgn(long, short)


def _dollar_stall_index(ctx, p):
    nb, k = ctx.bars(p["win_min"]), p["k"]
    ow = ctx.other_close()
    mv = ow / ctx.prev(ow, nb) - 1.0
    iv = ctx.c / ctx.prev(ctx.c, nb) - 1.0
    lagging = np.abs(iv) < np.abs(mv) * 0.25
    # dollar rose sharply, index has not fallen: index is expected to give back; fade counter bar
    short = (mv > k) & lagging & (ctx.c < ctx.o)
    long = (mv < -k) & lagging & (ctx.c > ctx.o)
    return _sgn(ctx.cross(long), ctx.cross(short))


FAMILIES = [
    Family("E-1708", "Bollinger band re-entry fade",
           "A close outside a rolling mean +- k std band is a stretch by thin flow; the first close back inside the band "
           "shows the push is exhausted and price usually settles back toward the mean a few ticks.",
           {"n": [20, 30, 40], "k": [2.0, 2.5]}, _bollinger_reentry,
           source="assistant reasoning", author="agent", markets=("WIN",)),
    Family("E-1709", "Range-floor bounce bar",
           "When price sits in the bottom (top) slice of its recent range, a close that turns up (down) over the "
           "previous close with a body in that direction means responsive buyers (sellers) defend the edge.",
           {"win_min": [30, 60], "edge": [0.1, 0.2]}, _range_floor_bounce,
           source="assistant reasoning", author="agent", markets=("WIN",)),
    Family("E-1710", "Heavy-volume extreme sweep reversal",
           "A new window low (high) on volume far above normal for the minute that closes in the upper (lower) half "
           "is a stop sweep absorbed by resting size; the sweep's sellers are done, price snaps back.",
           {"vol_k": [2.0, 3.0], "win_min": [15, 30, 60]}, _climax_volume_extreme,
           source="assistant reasoning", author="agent", markets=("WIN",)),
    Family("E-1711", "Late-session VWAP stretch fade",
           "In the last part of the session, intraday desks flatten toward the day's average price; a stretch from "
           "VWAP larger than usual bar ranges, followed by a bar back toward VWAP, continues toward it.",
           {"k": [3.0, 5.0, 8.0], "tail_min": [60, 90]}, _late_vwap_stretch,
           source="assistant reasoning", author="agent", markets=("WIN",)),
    Family("E-1712", "Opening-block close-extreme reversal",
           "When the opening block closes in the top (bottom) quarter of its own range, the early chasers are long "
           "(short) at the extreme; a later close back through the block midpoint traps them and price keeps falling back.",
           {"open_min": [10, 15, 30]}, _first_bar_reversal,
           source="assistant reasoning", author="agent", markets=("WIN",)),
    Family("E-1713", "Twin-wick rejection",
           "Two consecutive bars with long wicks on the same side, at equal extremes, show a level repeatedly "
           "rejected by passive size; trade away from the wick.",
           {"wick_frac": [0.4, 0.5, 0.6], "tol": [0.0005, 0.001]}, _twin_wick,
           source="assistant reasoning", author="agent", markets=("WIN",)),
    Family("E-1714", "Range-position oscillator turn",
           "The close's position inside the n-minute high-low range crossing back out of the bottom (top) decile "
           "marks the end of a short stretch; mean-reverting flow brings price a little back toward the middle.",
           {"win_min": [20, 30, 60], "th": [0.1, 0.2]}, _stoch_oversold_turn,
           source="stochastic oscillator, assistant reasoning", author="agent", markets=("WIN",)),
    Family("E-1715", "Bar-open gap fill in bar direction",
           "A bar opening with a jump (versus the prior close) larger than usual bar ranges that then trades back "
           "against the jump is filling an air pocket; liquidity providers keep filling it.",
           {"k": [0.5, 1.0, 1.5]}, _gap_bar_fill,
           source="assistant reasoning", author="agent", markets=("WIN",)),
    Family("E-1716", "Two-bar run exhausted on lower volume",
           "Two same-direction bars that together move more than typical, with the second on less volume than the "
           "first, show fading participation; fade the second bar.",
           {"k": [1.0, 1.5, 2.0]}, _two_bar_exhaust,
           source="assistant reasoning", author="agent", markets=("WIN",)),
    Family("E-1717", "Trend-EMA dip reclaim",
           "In a rising (falling) short EMA, a one-bar dip under it that closes back above is a shallow pullback bought "
           "(sold) by trend holders; follow the reclaim for a few ticks.",
           {"ema_bars": [10, 20, 30], "slope_bars": [3, 5]}, _ema_slope_dip,
           source="assistant reasoning", author="agent", markets=("WIN",)),
]
