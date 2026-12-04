"""Conveyor batch B-170 (agent, 2026-12-04). Small, frequent snap-back or short-burst setups: seasonality, bar shape, volume, levels."""
from __future__ import annotations

import numpy as np

from b3.esteira import Family


def _loc(ctx):
    rng = ctx.h - ctx.l
    return np.where(rng > 0, (ctx.c - ctx.l) / np.where(rng > 0, rng, 1.0), np.nan)


def _seasonal_drift(ctx, p):
    th = p["th"]
    s = ctx.cached("sgn_same_min", lambda: ctx.same_minute(np.sign(ctx.c - ctx.o), "mean"))
    return ctx.cross(s >= th).astype(int) - ctx.cross(s <= -th).astype(int)


def _nr_break(ctx, p):
    n = int(p["n"])
    rng = ctx.h - ctx.l
    minr = ctx.roll(rng, n, "min")
    nr = (ctx.prev(minr, 1) == ctx.prev(rng, 1)) & (ctx.prev(rng, 1) > 0)
    up = nr & (ctx.c > ctx.prev(ctx.h, 1))
    dn = nr & (ctx.c < ctx.prev(ctx.l, 1))
    return up.astype(int) - dn.astype(int)


def _mid_cross(ctx, p):
    age = ctx.bars(p["age_min"])
    mid = (ctx.session_high(True) + ctx.session_low(True)) / 2.0
    ok = ctx.bar_in_day >= age
    return (ctx.cross(ok & (ctx.c > mid)).astype(int) - ctx.cross(ok & (ctx.c < mid)).astype(int))


def _stoch_exit(ctx, p):
    n = ctx.bars(p["win_min"])
    lo_th = p["lo"]
    hh = ctx.roll(ctx.h, n, "max")
    ll = ctx.roll(ctx.l, n, "min")
    k = np.where(hh > ll, (ctx.c - ll) / np.where(hh > ll, hh - ll, 1.0) * 100.0, np.nan)
    kp = ctx.prev(k, 1)
    long = (kp < lo_th) & (k >= lo_th)
    short = (kp > 100 - lo_th) & (k <= 100 - lo_th)
    return long.astype(int) - short.astype(int)


def _dry_pullback(ctx, p):
    nb = ctx.bars(p["trend_min"])
    m = int(p["counter"])
    trend = ctx.c - ctx.prev(ctx.c, nb)
    dn = np.ones(ctx.n, bool)
    up = np.ones(ctx.n, bool)
    for i in range(m):
        dn &= ctx.prev(ctx.c, i) < ctx.prev(ctx.o, i)
        up &= ctx.prev(ctx.c, i) > ctx.prev(ctx.o, i)
    dry = np.ones(ctx.n, bool)
    for i in range(m):
        dry &= ctx.prev(ctx.v, i) < ctx.prev(ctx.v, i + 1)
    long = (trend > 0) & dn & dry
    short = (trend < 0) & up & dry
    return long.astype(int) - short.astype(int)


def _extreme_close_streak_fade(ctx, p):
    n, fr = int(p["n"]), p["frac"]
    loc = _loc(ctx)
    top = (loc >= fr).astype(float)
    bot = (loc <= 1 - fr).astype(float)
    st = ctx.roll(top, n, "sum") == n
    sb = ctx.roll(bot, n, "sum") == n
    return ctx.cross(sb).astype(int) - ctx.cross(st).astype(int)


def _last_hour_vwap_pullback(ctx, p):
    w = p["window_min"]
    vw = ctx.vwap()
    inwin = (ctx.minutes_to_close <= w) & (ctx.minutes_to_close > 10)
    long = inwin & (ctx.c > ctx.day_open) & (ctx.l <= vw) & (ctx.c > vw)
    short = inwin & (ctx.c < ctx.day_open) & (ctx.h >= vw) & (ctx.c < vw)
    return long.astype(int) - short.astype(int)


def _climax_fade(ctx, p):
    k = p["vol_k"]
    rng = ctx.h - ctx.l
    avg = ctx.prev(ctx.roll(rng, 20, "mean"), 1)
    med = ctx.cached("vol_med_same", lambda: ctx.same_minute(ctx.v, "median"))
    big = (ctx.v >= k * med) & (rng >= 1.5 * avg)
    short = big & (ctx.c > ctx.o)
    long = big & (ctx.c < ctx.o)
    return long.astype(int) - short.astype(int)


def _outside_bar_follow(ctx, p):
    k = p["range_k"]
    rng = ctx.h - ctx.l
    avg = ctx.prev(ctx.roll(rng, 20, "mean"), 1)
    out = (ctx.h > ctx.prev(ctx.h, 1)) & (ctx.l < ctx.prev(ctx.l, 1)) & (rng >= k * avg)
    loc = _loc(ctx)
    return (out & (loc >= 0.75)).astype(int) - (out & (loc <= 0.25)).astype(int)


def _tie_extreme(ctx, p):
    n = ctx.bars(p["lookback_min"])
    lo = ctx.roll(ctx.l, n, "min", include_current=False)
    hi = ctx.roll(ctx.h, n, "max", include_current=False)
    long = (ctx.l == lo) & (ctx.c > ctx.o)
    short = (ctx.h == hi) & (ctx.c < ctx.o)
    return long.astype(int) - short.astype(int)


def _lunch_vwap_snap(ctx, p):
    k = p["k"]
    vw = ctx.vwap()
    rng = ctx.h - ctx.l
    avg = ctx.cached("rng_avg20", lambda: ctx.roll(rng, 20, "mean"))
    mid = (ctx.minute >= 12 * 60) & (ctx.minute < 15 * 60)
    dist = (ctx.c - vw) / np.where(avg > 0, avg, np.nan)
    long = mid & (dist <= -k) & (ctx.c > ctx.o)
    short = mid & (dist >= k) & (ctx.c < ctx.o)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


FAMILIES = [
    Family("E-1698", "Minute-of-day sign seasonality",
           "If at this minute of day the bar has closed the same way on most of the last 20 sessions, flow tied to the clock "
           "(index rebalancing, fixings, routine orders) repeats and the bar tends to go the same way.",
           {"th": [0.4, 0.5, 0.6]}, _seasonal_drift, markets=("WIN",), source="assistant reasoning", author="agent"),
    Family("E-1699", "Narrowest-range bar break",
           "A bar with the smallest range of the last n bars is a pause; a close beyond its high/low is a short burst "
           "from resting orders in that direction.",
           {"n": [4, 7, 10]}, _nr_break, markets=("WIN",), source="assistant reasoning (NR4/NR7 idea, Crabel)", author="agent"),
    Family("E-1700", "Day-range midpoint cross follow",
           "Crossing the midpoint of the developing day range shifts which side holds the average; the next minutes tend "
           "to keep going a little in the new direction.",
           {"age_min": [30, 60, 90]}, _mid_cross, markets=("WIN",), source="assistant reasoning", author="agent"),
    Family("E-1701", "Stochastic oversold exit fade",
           "When the price leaves the bottom (top) zone of its recent range, the stretched side has run out of "
           "sellers (buyers) and a small snap back follows.",
           {"win_min": [15, 30, 60], "lo": [10, 20]}, _stoch_exit, markets=("WIN",), source="assistant reasoning (stochastic oscillator)", author="agent"),
    Family("E-1702", "Dry-volume pullback bounce",
           "In a rising (falling) 30-minute move, counter-trend bars with shrinking volume are profit-taking, not new "
           "supply; the trend resumes briefly.",
           {"trend_min": [15, 30, 60], "counter": [2, 3]}, _dry_pullback, markets=("WIN",), source="volume-price analysis (assistant reasoning)", author="agent"),
    Family("E-1703", "Repeated extreme-close streak fade",
           "Several bars in a row closing at their extreme exhausts the aggressive side; the next minutes give back "
           "a little.",
           {"n": [2, 3, 4], "frac": [0.8, 0.9]}, _extreme_close_streak_fade, markets=("WIN",), source="assistant reasoning", author="agent"),
    Family("E-1704", "Late-session VWAP pullback with the day",
           "In the last hour, a day that sits above (below) its open and dips to VWAP and closes back is held up by "
           "closing flows; ride a short bounce.",
           {"window_min": [45, 60, 90]}, _last_hour_vwap_pullback, markets=("WIN",), source="assistant reasoning", author="agent"),
    Family("E-1705", "High-volume wide-bar climax fade",
           "A wide bar on very heavy volume for the minute of day often ends a push (stops and market orders spent); "
           "the price snaps back part of the bar.",
           {"vol_k": [2.0, 3.0, 4.0]}, _climax_fade, markets=("WIN",), source="volume-price analysis (climactic action)", author="agent"),
    Family("E-1706", "Outside-bar close follow",
           "A bar that engulfs the previous bar's range and closes in the top (bottom) quarter shows the last "
           "aggressor won; short continuation follows.",
           {"range_k": [1.0, 1.5, 2.0]}, _outside_bar_follow, markets=("WIN",), source="price-action literature", author="agent"),
    Family("E-1707", "Exact-tie extreme rejection",
           "When a bar prints exactly the same low (high) as the lowest (highest) of the last n bars and closes "
           "back in the opposite direction, resting orders at that tick held; buy (sell) the bounce.",
           {"lookback_min": [10, 20, 30]}, _tie_extreme, markets=("WIN",), source="assistant reasoning (double bottom/top)", author="agent"),
]
