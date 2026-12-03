"""Conveyor batch B-161 (agent, 2026-12-02). Mixed theme: reference-line crosses, efficiency, compression/expansion, shocks."""
from __future__ import annotations

import numpy as np
from b3.esteira import Family


def _side(ctx, long, short):
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _prev_close_cross(ctx, p):
    nb = ctx.bars(p["away_min"])
    pc = ctx.prev_session_value("close")
    below = ctx.roll((ctx.c < pc).astype(float), nb, "min", include_current=False) == 1
    above = ctx.roll((ctx.c > pc).astype(float), nb, "min", include_current=False) == 1
    return _side(ctx, below & (ctx.c > pc), above & (ctx.c < pc))


def _efficiency(ctx, p):
    nb = ctx.bars(p["n_min"])
    th = p["th"]
    step = np.abs(ctx.c - ctx.prev(ctx.c, 1))
    path = ctx.roll(step, nb, "sum")
    net = ctx.c - ctx.prev(ctx.c, nb)
    with np.errstate(divide="ignore", invalid="ignore"):
        er = np.abs(net) / path
    ok = er > th
    return _side(ctx, ok & (net > 0), ok & (net < 0))


def _staircase(ctx, p):
    k = int(p["k"])
    rng = ctx.h - ctx.l
    up = np.ones(ctx.n, bool)
    dn = np.ones(ctx.n, bool)
    for j in range(k):
        cj, cj1 = ctx.prev(ctx.c, j), ctx.prev(ctx.c, j + 1)
        rj, rj1 = ctx.prev(rng, j), ctx.prev(rng, j + 1)
        up &= (cj > cj1) & (rj > rj1)
        dn &= (cj < cj1) & (rj > rj1)
    return _side(ctx, up, dn)


def _nr_break(ctx, p):
    n = int(p["n"])
    rng = ctx.h - ctx.l
    rmin = ctx.roll(rng, n, "min")
    r1 = ctx.prev(rng, 1)
    nr = (ctx.prev(rmin, 1) == r1) & (r1 > 0)
    return np.where(nr & (ctx.c > ctx.prev(ctx.h, 1)), 1, 0) - np.where(nr & (ctx.c < ctx.prev(ctx.l, 1)), 1, 0)


def _shock_fade(ctx, p):
    k = p["k"]
    r = ctx.c / ctx.prev(ctx.c, 1) - 1.0
    typ = ctx.cached("abs_bar_ret", lambda: ctx.prev_sessions(np.abs(r), "mean"))
    return _side(ctx, r <= -k * typ, r >= k * typ)


def _dryup_expand(ctx, p):
    nb, k = ctx.bars(p["dry_min"]), p["k"]
    med = ctx.cached("vol_med", lambda: ctx.same_minute(ctx.v, "median"))
    dry = ctx.roll((ctx.v < 0.7 * med).astype(float), nb, "min", include_current=False) == 1
    big = ctx.v > k * med
    bar = np.sign(ctx.c - ctx.o)
    go = dry & big
    return np.where(go & (bar > 0), 1, 0) - np.where(go & (bar < 0), 1, 0)


def _kijun_cross(ctx, p):
    nb = ctx.bars(p["n_min"])
    mid = (ctx.roll(ctx.h, nb, "max") + ctx.roll(ctx.l, nb, "min")) / 2.0
    return _side(ctx, ctx.c > mid, ctx.c < mid)


def _day_open_cross(ctx, p):
    nb = ctx.bars(p["away_min"])
    do = ctx.day_open
    below = ctx.roll((ctx.c < do).astype(float), nb, "min", include_current=False) == 1
    above = ctx.roll((ctx.c > do).astype(float), nb, "min", include_current=False) == 1
    return _side(ctx, below & (ctx.c > do), above & (ctx.c < do))


def _atr_stretch_fade(ctx, p):
    k = p["k"]
    ema = ctx.cached(("ema", 30), lambda: ctx.ema(ctx.c, 30))
    atr = ctx.cached(("atr", 30), lambda: ctx.roll(ctx.h - ctx.l, 30, "mean"))
    z = (ctx.c - ema) / atr
    return _side(ctx, z <= -k, z >= k)


def _range_expansion(ctx, p):
    nb, ratio = ctx.bars(p["n_min"]), p["ratio"]
    hi, lo = ctx.roll(ctx.h, nb, "max"), ctx.roll(ctx.l, nb, "min")
    rng = hi - lo
    prior = ctx.prev(rng, nb)
    with np.errstate(divide="ignore", invalid="ignore"):
        loc = (ctx.c - lo) / rng
        exp = rng >= ratio * prior
    return _side(ctx, exp & (loc >= 0.8), exp & (loc <= 0.2))


W = ("WIN",)
FAMILIES = [
    Family("E-1608", "Previous-close line cross after time away",
           "The previous settlement/close is the reference for overnight positions; after a spell on one side, a close "
           "back across it shifts the day's bias and holders of the other side cover; follow.",
           {"away_min": [10, 20, 30]}, _prev_close_cross, markets=W, source="assistant reasoning", author="agent"),
    Family("E-1609", "Kaufman efficiency-ratio trend onset",
           "When net displacement is a large share of the path travelled, flow is one-sided rather than noisy; "
           "the first bar where efficiency passes the threshold marks a directed move that tends to continue.",
           {"n_min": [15, 30, 60], "th": [0.5, 0.6, 0.7]}, _efficiency, markets=W, source="assistant reasoning", author="agent"),
    Family("E-1610", "Expanding-range staircase follow",
           "Consecutive bars closing in one direction with each range larger than the last show participants chasing "
           "with growing urgency; follow the acceleration.",
           {"k": [2, 3, 4]}, _staircase, markets=W, source="assistant reasoning", author="agent"),
    Family("E-1611", "Narrowest-range bar breakout",
           "A bar with the smallest range of the last n bars marks balance of orders; the next close beyond its "
           "extreme releases stored pressure in that direction.",
           {"n": [4, 7, 10]}, _nr_break, markets=W, source="Crabel, Day Trading with Short Term Price Patterns (NR4/NR7)", author="agent"),
    Family("E-1612", "Single-bar shock fade",
           "A one-bar move several times the typical bar move is often a liquidity sweep by one aggressive order; "
           "liquidity providers pay back part of it, so fade it.",
           {"k": [3.0, 4.0, 5.0]}, _shock_fade, markets=W, source="assistant reasoning", author="agent"),
    Family("E-1613", "Volume dry-up then expansion follow",
           "After a stretch of unusually thin volume, a bar with a surge in volume signals new participants entering "
           "with intent; follow the bar's direction.",
           {"dry_min": [5, 10, 15], "k": [1.5, 2.0, 3.0]}, _dryup_expand, markets=W, source="volume-price analysis (Wyckoff-style effort)", author="agent"),
    Family("E-1614", "Range-midpoint (Kijun) cross follow",
           "The midpoint of the n-minute high-low range is an equilibrium price; a close crossing it signals the "
           "balance shifting to the other side; follow.",
           {"n_min": [30, 60, 120]}, _kijun_cross, markets=W, source="Ichimoku Kijun-sen description", author="agent"),
    Family("E-1615", "Day-open line cross after time away",
           "The session open is the anchor of the day's inventory; a close back across it after a spell on one side "
           "marks trapped late participants; follow the cross.",
           {"away_min": [15, 30, 60]}, _day_open_cross, markets=W, source="assistant reasoning", author="agent"),
    Family("E-1616", "ATR-stretch from EMA fade",
           "Price more than k average bar ranges away from its 30-bar EMA is stretched beyond what flow supports; "
           "mean reversion toward the EMA pays the liquidity provider.",
           {"k": [3.0, 4.0, 5.0]}, _atr_stretch_fade, markets=W, source="assistant reasoning", author="agent"),
    Family("E-1617", "Window range expansion closing at the edge",
           "When the n-minute range suddenly becomes much wider than the previous n-minute range and price closes at "
           "its edge, a new volatility regime has started with a directional push; follow.",
           {"n_min": [10, 20, 30], "ratio": [1.3, 1.6, 2.0]}, _range_expansion, markets=W, source="assistant reasoning", author="agent"),
]
