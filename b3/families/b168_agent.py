"""Conveyor batch B-168 (agent, 2026-12-04). Small snap-back and short-burst ideas: path-vs-yesterday, creeping breaks,
liquidity-thin moves, volume-fading streaks, handle pokes, leg retracements and yesterday-close carry."""
from __future__ import annotations

import numpy as np
import pandas as pd

from b3.esteira import Family


def _ret1(ctx):
    return ctx.c / ctx.prev(ctx.c, 1) - 1.0


def _yday_path_fade(ctx, p):
    k = p["k"]
    r = ctx.c / ctx.day_open - 1.0
    y = ctx.cached("y3path", lambda: ctx.same_minute(r, "mean", 3))
    typ = ctx.cached("abs_r_same", lambda: ctx.same_minute(np.abs(r), "mean"))
    st = r - y
    short = st > k * typ
    long = st < -k * typ
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _creeping_break(ctx, p):
    n, rk = int(p["n_bars"]), p["range_k"]
    rng = ctx.h - ctx.l
    hi = ctx.roll(ctx.h, n, "max", include_current=False)
    lo = ctx.roll(ctx.l, n, "min", include_current=False)
    avg_rng = ctx.roll(rng, 20, "mean", include_current=False)
    avg_v = ctx.roll(ctx.v, 20, "mean", include_current=False)
    small = (rng <= rk * avg_rng) & (ctx.v <= avg_v)
    up = small & (ctx.c > hi)
    dn = small & (ctx.c < lo)
    return up.astype(int) - dn.astype(int)


def _yday_dir_vwap_dip(ctx, p):
    t, m = p["touch_frac"], ctx.bars(p["after_min"])
    pc, po = ctx.prev_session_value("close"), ctx.prev_session_value("open")
    vw = ctx.vwap()
    late = ctx.bar_in_day >= m
    long = (pc > po) & late & (ctx.l <= vw * (1 + t)) & (ctx.c > vw)
    short = (pc < po) & late & (ctx.h >= vw * (1 - t)) & (ctx.c < vw)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _thin_move_fade(ctx, p):
    k, rk = p["ill_k"], p["ret_k"]
    ret = _ret1(ctx)
    ill = np.abs(ret) / (ctx.v + 1.0)
    typ_ill = ctx.cached("ill_med", lambda: ctx.same_minute(ill, "median"))
    typ_ret = ctx.cached("absret_mean", lambda: ctx.same_minute(np.abs(ret), "mean"))
    big = (ill > k * typ_ill) & (np.abs(ret) > rk * typ_ret)
    short = big & (ret > 0)
    long = big & (ret < 0)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _fading_volume_streak(ctx, p):
    n = int(p["n"])
    down = np.ones(ctx.n, bool)
    up = np.ones(ctx.n, bool)
    for j in range(n):
        c0, c1 = ctx.prev(ctx.c, j), ctx.prev(ctx.c, j + 1)
        v0, v1 = ctx.prev(ctx.v, j), ctx.prev(ctx.v, j + 1)
        down &= (c0 < c1) & (v0 < v1)
        up &= (c0 > c1) & (v0 < v1)
    return ctx.cross(down).astype(int) - ctx.cross(up).astype(int)


def _clock_shock_fade(ctx, p):
    k = p["k"]
    ret = _ret1(ctx)
    typ = ctx.cached("absret_mean", lambda: ctx.same_minute(np.abs(ret), "mean"))
    big = np.abs(ret) > k * typ
    return (big & (ret < 0)).astype(int) - (big & (ret > 0)).astype(int)


def _handle_poke_fade(ctx, p):
    base = p["step"]
    step = base * np.where(ctx.c > 50000, 20.0, 1.0)
    pc = ctx.prev(ctx.c, 1)
    level = np.round(pc / step) * step
    short = (pc < level) & (ctx.h > level) & (ctx.c < level)
    long = (pc > level) & (ctx.l < level) & (ctx.c > level)
    return long.astype(int) - short.astype(int)


def _leg_retrace_hold(ctx, p):
    nb, f = ctx.bars(p["leg_min"]), p["frac"]
    hi = ctx.roll(ctx.h, nb, "max")
    lo = ctx.roll(ctx.l, nb, "min")
    first = ctx.prev(ctx.c, nb - 1) if nb > 1 else ctx.o
    span = hi - lo
    up_leg = first < lo + 0.25 * span
    dn_leg = first > hi - 0.25 * span
    lv_l = hi - f * span
    lv_s = lo + f * span
    long = up_leg & (ctx.l <= lv_l) & (ctx.c > lv_l)
    short = dn_leg & (ctx.h >= lv_s) & (ctx.c < lv_s)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _cum_rsi2(ctx, p):
    th = p["th"]
    r = ctx.rsi(2)
    cum = r + ctx.prev(r, 1)
    return ctx.cross(cum < th).astype(int) - ctx.cross(cum > 200 - th).astype(int)


def _yday_close_carry(ctx, p):
    m, w = p["close_min"], ctx.bars(p["window_min"])
    ref = pd.Series(np.where(ctx.minutes_to_close <= m, ctx.c, np.nan)).groupby(ctx.day).first()
    last = pd.Series(ctx.c).groupby(ctx.day).last()
    per = (last / ref - 1.0).reindex(range(int(ctx.day.max()) + 1)).shift(1)
    yr = per.to_numpy()[ctx.day]
    early = ctx.bar_in_day < w
    long = early & (yr > 0) & (ctx.c > ctx.day_open)
    short = early & (yr < 0) & (ctx.c < ctx.day_open)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


FAMILIES = [
    Family("E-1678", "Yesterday-path stretch fade",
           "The intraday path (return since open) averaged over the last 3 sessions at the same minute is a crude "
           "expected path; price stretched far from it versus typical size is usually an overshoot by short-term "
           "flow and snaps back a little.",
           {"k": [1.0, 1.5, 2.0]}, _yday_path_fade, source="assistant reasoning", author="agent"),
    Family("E-1679", "Creeping break on small quiet bars",
           "A close beyond the last few bars' extreme on a small bar and below-average volume is a slow grind that "
           "nobody defends; it tends to carry a few ticks further.",
           {"n_bars": [3, 5, 8], "range_k": [0.8, 1.0, 1.2]}, _creeping_break, source="assistant reasoning", author="agent"),
    Family("E-1680", "Yesterday's direction VWAP dip",
           "After an up (down) session, dips to the VWAP that close back above (below) it are bought (sold) by "
           "participants carrying the prior day's bias; a small bounce follows.",
           {"touch_frac": [0.0, 0.0003, 0.0006], "after_min": [30, 60]}, _yday_dir_vwap_dip,
           source="assistant reasoning", author="agent"),
    Family("E-1681", "Thin-liquidity move fade",
           "A bar whose price change per unit of volume is far above the typical for that time of day, and that moved "
           "more than usual, was pushed by few contracts and reverts when liquidity returns.",
           {"ill_k": [2.0, 3.0, 5.0], "ret_k": [1.0, 1.5]}, _thin_move_fade, source="Amihud illiquidity ratio, assistant adaptation",
           author="agent"),
    Family("E-1682", "Volume-fading streak exhaustion",
           "A run of closes in one direction in which every bar trades less volume than the one before shows the "
           "move losing participation; fade it.",
           {"n": [3, 4, 5]}, _fading_volume_streak, source="volume-price analysis, assistant reasoning", author="agent"),
    Family("E-1683", "Clock-relative shock bar fade",
           "A bar whose return exceeds a multiple of the typical absolute return at the same minute of day over the "
           "last 20 sessions is a liquidity shock that is partly retraced.",
           {"k": [3.0, 4.0, 6.0]}, _clock_shock_fade, source="assistant reasoning", author="agent"),
    Family("E-1684", "Handle poke fade",
           "Round price handles hold resting orders; a bar that pokes through a handle but closes back on the side "
           "it came from has met those orders and snaps back.",
           {"step": [25, 50, 100]}, _handle_poke_fade, source="assistant reasoning", author="agent"),
    Family("E-1685", "Rolling-leg retracement hold",
           "After a leg off the window's low (high), a pullback that closes back above (below) the 38/50/62% "
           "retracement level is where trend buyers (sellers) re-enter.",
           {"leg_min": [30, 60, 90], "frac": [0.382, 0.5, 0.618]}, _leg_retrace_hold, source="Fibonacci retracement practice",
           author="agent"),
    Family("E-1686", "Cumulative RSI(2) fade",
           "The sum of two consecutive RSI(2) readings at an extreme marks a very short-term over-extension that "
           "mean-reverts within a few bars.",
           {"th": [10, 20, 30]}, _cum_rsi2, source="Connors cumulative RSI idea, assistant adaptation", author="agent"),
    Family("E-1687", "Yesterday's closing drift carry",
           "Inventory built in the last minutes of the prior session carries into the open: if the final stretch of "
           "yesterday rose (fell), crossing the day open upward (downward) early today continues a little.",
           {"close_min": [15, 30, 60], "window_min": [60, 90]}, _yday_close_carry, source="assistant reasoning",
           author="agent"),
]
