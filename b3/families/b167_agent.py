"""Conveyor batch B-167 (agent, 2026-12-04). Small snap-back / short-burst ideas: half-hour boundary fade, stair
bursts, retests, close-location runs, open-price failures, late VWAP fade, dollar lead, weak-volume extremes,
big-bar midpoint reversal, calm-band fade."""
from __future__ import annotations

import numpy as np

from b3.esteira import Family


def _half_hour_fade(ctx, p):
    nb = ctx.bars(p["window_min"])
    k = p["k"]
    move = ctx.c / ctx.prev(ctx.c, nb) - 1.0
    typ = ctx.cached(("hh_abs", nb), lambda: ctx.prev_sessions(np.abs(move), "mean"))
    edge = ((ctx.minute + ctx.tf) % 30) == 0
    long = edge & (move <= -k * typ)
    short = edge & (move >= k * typ)
    return long.astype(int) - short.astype(int)


def _stair_burst(ctx, p):
    n = int(p["n"])
    c1, l1, h1 = ctx.prev(ctx.c, 1), ctx.prev(ctx.l, 1), ctx.prev(ctx.h, 1)
    up = ((ctx.c > c1) & (ctx.l > l1)).astype(float)
    dn = ((ctx.c < c1) & (ctx.h < h1)).astype(float)
    ups = ctx.roll(up, n, "sum") == n
    dns = ctx.roll(dn, n, "sum") == n
    return ctx.cross(ups).astype(int) - ctx.cross(dns).astype(int)


def _retest(ctx, p):
    L = ctx.bars(p["lookback_min"])
    m = ctx.bars(p["retest_min"])
    hi = ctx.roll(ctx.h, L, "max", include_current=False)
    lo = ctx.roll(ctx.l, L, "min", include_current=False)
    lvl_h, lvl_l = ctx.prev(hi, m), ctx.prev(lo, m)
    cmax = ctx.roll(ctx.c, m, "max", include_current=False)
    cmin = ctx.roll(ctx.c, m, "min", include_current=False)
    long = (cmax > lvl_h) & (ctx.l <= lvl_h) & (ctx.c > lvl_h)
    short = (cmin < lvl_l) & (ctx.h >= lvl_l) & (ctx.c < lvl_l)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _close_location_run(ctx, p):
    n, f = int(p["n"]), p["frac"]
    rng = ctx.h - ctx.l
    with np.errstate(divide="ignore", invalid="ignore"):
        loc = np.where(rng > 0, (ctx.c - ctx.l) / rng, np.nan)
    low = (loc <= f).astype(float)
    high = (loc >= 1 - f).astype(float)
    lows = ctx.roll(low, n, "sum") == n
    highs = ctx.roll(high, n, "sum") == n
    return ctx.cross(lows).astype(int) - ctx.cross(highs).astype(int)


def _open_failure(ctx, p):
    n, k = ctx.bars(p["window_min"]), p["k"]
    r = ctx.c / ctx.day_open - 1.0
    typ = ctx.cached("abs_ret_same_minute", lambda: ctx.same_minute(np.abs(r), "mean"))
    rmax = ctx.roll(r, n, "max", include_current=False)
    rmin = ctx.roll(r, n, "min", include_current=False)
    c1 = ctx.prev(ctx.c, 1)
    short = (rmax >= k * typ) & (ctx.c < ctx.day_open) & (c1 >= ctx.day_open)
    long = (rmin <= -k * typ) & (ctx.c > ctx.day_open) & (c1 <= ctx.day_open)
    return long.astype(int) - short.astype(int)


def _late_vwap_fade(ctx, p):
    w, k = p["last_min"], p["k"]
    vw = ctx.vwap()
    dev = ctx.c / vw - 1.0
    typ = ctx.cached("dev_abs", lambda: ctx.prev_sessions(np.abs(dev), "mean"))
    late = (ctx.minutes_to_close <= w) & (ctx.minutes_to_close >= 15)
    short = late & (dev >= k * typ)
    long = late & (dev <= -k * typ)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _dollar_lead(ctx, p):
    nb, k = ctx.bars(p["window_min"]), p["k"]
    oc = ctx.other_close()
    ro = oc / ctx.prev(oc, nb) - 1.0
    rs = ctx.c / ctx.prev(ctx.c, nb) - 1.0
    to = ctx.cached(("oabs", nb), lambda: ctx.prev_sessions(np.abs(ro), "mean"))
    ts = ctx.cached(("sabs", nb), lambda: ctx.prev_sessions(np.abs(rs), "mean"))
    lagging_long = (-rs) < 0.25 * ts      # WIN has not already risen
    lagging_short = rs < 0.25 * ts and False if False else (rs < 0.25 * ts)
    long = (ro <= -k * to) & (rs < 0.25 * ts)
    short = (ro >= k * to) & (-rs < 0.25 * ts)
    del lagging_long, lagging_short
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _weak_volume_extreme(ctx, p):
    k = p["vol_k"]
    sh, sl = ctx.session_high(), ctx.session_low()
    med = ctx.cached("vol_med", lambda: ctx.same_minute(ctx.v, "median"))
    weak = ctx.v < k * med
    short = (ctx.h > sh) & weak & (ctx.c < ctx.o)
    long = (ctx.l < sl) & weak & (ctx.c > ctx.o)
    return long.astype(int) - short.astype(int)


def _bigbar_midpoint(ctx, p):
    k = p["k"]
    nb = ctx.bars(20)
    rng = ctx.h - ctx.l
    avg = ctx.roll(rng, nb, "mean", include_current=False)
    big = ctx.prev(rng, 1) >= k * ctx.prev(avg, 1)
    h1, l1, o1, c1 = (ctx.prev(x, 1) for x in (ctx.h, ctx.l, ctx.o, ctx.c))
    mid = (h1 + l1) / 2.0
    short = big & (c1 > o1) & (ctx.c < mid) & (ctx.c < ctx.o)
    long = big & (c1 < o1) & (ctx.c > mid) & (ctx.c > ctx.o)
    return long.astype(int) - short.astype(int)


def _calm_band_fade(ctx, p):
    n, zk = ctx.bars(p["window_min"]), p["z"]
    m = ctx.roll(ctx.c, n, "mean")
    sd = ctx.roll(ctx.c, n, "std")
    rel = sd / m
    typ = ctx.cached(("relsd", n), lambda: ctx.prev_sessions(rel, "mean"))
    calm = rel < 0.8 * typ
    with np.errstate(divide="ignore", invalid="ignore"):
        z = np.where(sd > 0, (ctx.c - m) / sd, np.nan)
    short = calm & (z >= zk)
    long = calm & (z <= -zk)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


FAMILIES = [
    Family("E-1668", "Half-hour boundary fade",
           "Many participants and algos rebalance at the half-hour; a move over the last 30-60 min that is large for "
           "the market, judged exactly at the xx:00/xx:30 close, tends to give back a little afterwards.",
           {"window_min": [30, 60], "k": [1.0, 1.5, 2.0]}, _half_hour_fade,
           markets=("WIN",), source="assistant reasoning", author="agent"),
    Family("E-1669", "Stair burst follow",
           "A run of bars each with higher close and higher low (or lower close and lower high) shows one-sided "
           "aggression with no pullback; the burst usually extends a little more.",
           {"n": [3, 4, 5]}, _stair_burst, markets=("WIN",), source="assistant reasoning", author="agent"),
    Family("E-1670", "Breakout retest hold",
           "After a close beyond the recent range, the first dip back to the broken level that closes on the "
           "breakout side shows the level flipped; stops sit just behind it and the bounce is quick.",
           {"lookback_min": [30, 60], "retest_min": [5, 10, 15]}, _retest, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1671", "Close-location run fade",
           "Several consecutive bars closing at the bottom (top) of their own range look like panic; the last "
           "sellers (buyers) are exhausted and the next bars bounce back.",
           {"n": [2, 3, 4], "frac": [0.2, 0.3]}, _close_location_run, source="assistant reasoning", author="agent"),
    Family("E-1672", "Day-open failure",
           "After a push away from the session open that is large for the time of day, a close back through the "
           "open means the move failed to hold; participants who entered the push exit, and the break extends.",
           {"window_min": [30, 60, 90], "k": [0.75, 1.0, 1.5]}, _open_failure, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1673", "Late-session VWAP fade",
           "In the last 15-120 minutes, intraday positions are closed rather than opened; stretched prices relative "
           "to VWAP drift back toward it as flows square.",
           {"last_min": [60, 90, 120], "k": [1.0, 1.5, 2.0]}, _late_vwap_fade, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1674", "Dollar lead on the index",
           "WIN and WDO are inversely linked through foreign flow; when the dollar moves sharply and the index has "
           "not yet moved with it, the index catches up shortly after.",
           {"window_min": [5, 10, 15], "k": [1.0, 1.5]}, _dollar_lead, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1675", "Weak-volume new extreme fade",
           "A poke to a new session high/low on volume below the usual for that minute, in a bar that closes "
           "against the poke, has no real participation; it snaps back.",
           {"vol_k": [0.6, 0.8, 1.0]}, _weak_volume_extreme, markets=("WIN",), source="assistant reasoning",
           author="agent"),
    Family("E-1676", "Big-bar midpoint reversal",
           "After an unusually large bar, a next bar that closes beyond its midpoint in the opposite direction "
           "shows the big move was absorbed; the retracement continues a little.",
           {"k": [1.5, 2.0, 3.0]}, _bigbar_midpoint, markets=("WIN",), source="assistant reasoning", author="agent"),
    Family("E-1677", "Calm-band extreme fade",
           "When recent price dispersion is below its usual level, price is range-bound by liquidity providers; "
           "a touch of the outer band is likely to revert to the mean.",
           {"window_min": [20, 30, 60], "z": [1.5, 2.0, 2.5]}, _calm_band_fade, markets=("WIN",),
           source="assistant reasoning", author="agent"),
]
