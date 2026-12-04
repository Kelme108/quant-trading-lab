"""Conveyor batch B-166 (agent, 2026-12-04). Small snap-back / short-burst ideas: VWAP z-band, bar-colour skew,
median line, sqrt-time day move, falling-volume runs, seasonal path deviation, volume-peak magnet, choppy extremes,
leg retracement, calm-market VWAP stretch."""
from __future__ import annotations

import numpy as np
import pandas as pd

from b3.esteira import Family


def _windows(ctx, nb):
    """Per-bar sliding-window stats over the last nb bars of the same session (causal)."""
    def f():
        n = ctx.n
        hi = np.full(n, np.nan)
        lo = np.full(n, np.nan)
        ih = np.full(n, -1)
        il = np.full(n, -1)
        pc = np.full(n, np.nan)
        starts = np.flatnonzero(np.r_[True, ctx.day[1:] != ctx.day[:-1]])
        ends = np.r_[starts[1:], n]
        swv = np.lib.stride_tricks.sliding_window_view
        for s, e in zip(starts, ends):
            if e - s < nb:
                continue
            hv = swv(ctx.h[s:e], nb)
            lv = swv(ctx.l[s:e], nb)
            vv = swv(ctx.v[s:e], nb)
            cv = swv(ctx.c[s:e], nb)
            sl = slice(s + nb - 1, e)
            hi[sl] = hv.max(1)
            lo[sl] = lv.min(1)
            ih[sl] = hv.argmax(1)
            il[sl] = lv.argmin(1)
            am = vv.argmax(1)
            pc[sl] = cv[np.arange(len(am)), am]
        return hi, lo, ih, il, pc
    return ctx.cached(("win166", nb), f)


def _vwap_z(ctx, p):
    nb = ctx.bars(p["win_min"])
    k = p["k"]
    vw = ctx.vwap()
    dev = ctx.c - vw
    sd = ctx.roll(dev, nb, "std")
    z = np.where(sd > 0, dev / np.where(sd > 0, sd, 1.0), np.nan)
    zp = ctx.prev(z, 1)
    long = (zp < -k) & (z >= -k)
    short = (zp > k) & (z <= k)
    return long.astype(int) - short.astype(int)


def _colour_skew(ctx, p):
    nb = ctx.bars(p["win_min"])
    thr = p["thr"]
    s = ctx.roll(np.sign(ctx.c - ctx.o), nb, "mean")
    short = ctx.cross(s >= thr)
    long = ctx.cross(s <= -thr)
    return long.astype(int) - short.astype(int)


def _median_cross(ctx, p):
    nm = ctx.bars(p["median_min"])
    na = ctx.bars(p["away_min"])

    def med_f():
        return pd.Series(ctx.c).groupby(ctx.day).transform(lambda z: z.rolling(nm, min_periods=nm).median()).to_numpy()
    med = ctx.cached(("med166", nm), med_f)
    below = (ctx.c < med).astype(float)
    above = (ctx.c > med).astype(float)
    wb = ctx.roll(below, na, "min", include_current=False) == 1
    wa = ctx.roll(above, na, "min", include_current=False) == 1
    up = wb & (ctx.c > med)
    dn = wa & (ctx.c < med)
    return up.astype(int) - dn.astype(int)


def _sqrt_time_fade(ctx, p):
    k = p["k"]
    first = ctx.bars(p["min_min"])
    r = np.log(ctx.c / ctx.day_open)
    ret1 = np.log(ctx.c / ctx.prev(ctx.c, 1))
    var1 = ctx.cached("var1_166", lambda: ctx.prev_sessions(ret1 ** 2, "mean"))
    sd = np.sqrt(var1) * np.sqrt(ctx.bar_in_day + 1.0)
    z = np.where(sd > 0, r / np.where(sd > 0, sd, 1.0), np.nan)
    ok = ctx.bar_in_day >= first
    short = ok & (z >= k)
    long = ok & (z <= -k)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _falling_volume_run(ctx, p):
    m = int(p["m"])
    k = p["move_k"]
    dc = ctx.c - ctx.prev(ctx.c, 1)
    dv = ctx.v - ctx.prev(ctx.v, 1)
    up = ((dc > 0) & (dv < 0)).astype(float)
    dn = ((dc < 0) & (dv < 0)).astype(float)
    up_run = ctx.roll(up, m, "min") == 1
    dn_run = ctx.roll(dn, m, "min") == 1
    rng = ctx.cached("rng20_166", lambda: ctx.roll(ctx.h - ctx.l, 20, "mean"))
    net = ctx.c - ctx.prev(ctx.c, m)
    short = up_run & (net >= k * rng * m ** 0.5) & (rng > 0)
    long = dn_run & (-net >= k * rng * m ** 0.5) & (rng > 0)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _seasonal_path_fade(ctx, p):
    k = p["k"]
    first = ctx.bars(p["min_min"])
    r = ctx.c / ctx.day_open - 1.0
    exp = ctx.cached("exp_r_166", lambda: ctx.same_minute(r, "mean"))
    dev = r - exp
    sc = ctx.cached("sc_r_166", lambda: ctx.same_minute(np.abs(r - exp), "mean"))
    ok = ctx.bar_in_day >= first
    short = ok & (sc > 0) & (dev >= k * sc)
    long = ok & (sc > 0) & (dev <= -k * sc)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _volume_peak_magnet(ctx, p):
    nb = ctx.bars(p["win_min"])
    k = p["k"]
    _, _, _, _, pc = _windows(ctx, nb)
    rng = ctx.roll(ctx.h - ctx.l, nb, "mean")
    dev = np.where(rng > 0, (ctx.c - pc) / np.where(rng > 0, rng, 1.0), np.nan)
    short = ctx.cross(dev >= k)
    long = ctx.cross(dev <= -k)
    return long.astype(int) - short.astype(int)


def _choppy_extreme(ctx, p):
    nb = ctx.bars(p["win_min"])
    thr = p["er_max"]
    path = ctx.roll(np.abs(ctx.c - ctx.prev(ctx.c, 1)), nb, "sum")
    net = np.abs(ctx.c - ctx.prev(ctx.c, nb))
    er = np.where(path > 0, net / np.where(path > 0, path, 1.0), np.nan)
    hi = ctx.roll(ctx.h, nb, "max")
    lo = ctx.roll(ctx.l, nb, "min")
    w = hi - lo
    pos = np.where(w > 0, (ctx.c - lo) / np.where(w > 0, w, 1.0), np.nan)
    chop = er <= thr
    short = ctx.cross(chop & (pos >= 0.9))
    long = ctx.cross(chop & (pos <= 0.1))
    return long.astype(int) - short.astype(int)


def _leg_retrace(ctx, p):
    nb = ctx.bars(p["win_min"])
    frac = p["frac"]
    hi, lo, ih, il, _ = _windows(ctx, nb)
    rng = ctx.roll(ctx.h - ctx.l, nb, "mean")
    leg = hi - lo
    big = leg >= 3.0 * rng
    lvl_up = hi - frac * leg
    lvl_dn = lo + frac * leg
    long = big & (il < ih) & (ctx.l <= lvl_up) & (ctx.c > lvl_up) & (ctx.c > ctx.o)
    short = big & (ih < il) & (ctx.h >= lvl_dn) & (ctx.c < lvl_dn) & (ctx.c < ctx.o)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _calm_vwap_stretch(ctx, p):
    k, ratio = p["k"], p["ratio"]
    ns, nf = ctx.bars(30), ctx.bars(10)
    ar = np.abs(ctx.c / ctx.prev(ctx.c, 1) - 1.0)
    slow = ctx.cached(("slow166", ns), lambda: ctx.roll(ar, ns, "mean"))
    fast = ctx.cached(("fast166", nf), lambda: ctx.roll(ar, nf, "mean"))
    vw = ctx.vwap()
    dev = (ctx.c - vw) / ctx.c
    z = np.where(slow > 0, dev / np.where(slow > 0, slow, 1.0), np.nan)
    calm = fast <= ratio * slow
    short = ctx.cross(calm & (z >= k))
    long = ctx.cross(calm & (z <= -k))
    return long.astype(int) - short.astype(int)


FAMILIES = [
    Family("E-1658", "VWAP z-band re-entry",
           "When the close stretches beyond k standard deviations of its own distance to VWAP and then steps back "
           "inside the band, the stretch was liquidity-driven and price usually drifts back a little toward VWAP.",
           {"k": [1.5, 2.0, 2.5], "win_min": [30, 60, 90]}, _vwap_z,
           source="assistant reasoning", author="agent"),
    Family("E-1659", "Bar-colour skew fade",
           "When nearly all recent bars have the same colour, aggressive one-sided flow is stretched and the "
           "liquidity providers on the other side usually earn a small snap-back.",
           {"win_min": [20, 30, 45], "thr": [0.5, 0.65, 0.8]}, _colour_skew,
           source="assistant reasoning", author="agent"),
    Family("E-1660", "Rolling-median line cross after a stay",
           "The rolling median of closes ignores spikes; after staying on one side of it for a while, the first "
           "close across it shows the typical price level has shifted, and a short burst follows.",
           {"away_min": [10, 20, 30], "median_min": [30, 60]}, _median_cross,
           source="assistant reasoning", author="agent"),
    Family("E-1661", "Square-root-time day-move fade",
           "Day moves normally grow with the square root of elapsed bars; a move beyond k such standard deviations "
           "from the open is over-extended for the time elapsed and tends to retrace a little.",
           {"k": [1.5, 2.0, 2.5], "min_min": [30, 60]}, _sqrt_time_fade,
           source="assistant reasoning", author="agent"),
    Family("E-1662", "Falling-volume run fade",
           "A run of closes in one direction while each bar trades less volume than the last shows the move is "
           "losing participation; fade the run for a small snap-back.",
           {"m": [2, 3, 4], "move_k": [0.5, 1.0, 1.5]}, _falling_volume_run,
           source="assistant reasoning", author="agent"),
    Family("E-1663", "Seasonal path deviation fade",
           "Compared with the average path of the day at this minute over 20 sessions, a day return far above or "
           "below the usual path is an excess that mean-reverts toward the seasonal path.",
           {"k": [1.0, 1.5, 2.0], "min_min": [30, 60]}, _seasonal_path_fade,
           source="assistant reasoning", author="agent"),
    Family("E-1664", "Volume-peak bar close magnet",
           "The close of the heaviest-volume bar of the last window is where most contracts changed hands; price "
           "that wandered far away from it tends to be pulled back toward it.",
           {"win_min": [30, 60, 90], "k": [1.5, 2.0, 3.0]}, _volume_peak_magnet,
           source="assistant reasoning", author="agent"),
    Family("E-1665", "Choppy-window extreme fade",
           "In a window with low path efficiency (lots of back-and-forth, little net move) a close at the very top or "
           "bottom of the window is an edge of a rotation, and price usually returns inside.",
           {"win_min": [30, 45, 60], "er_max": [0.15, 0.25, 0.35]}, _choppy_extreme,
           source="assistant reasoning", author="agent"),
    Family("E-1666", "Leg retracement hold",
           "After a clear leg up or down inside the window, a pullback to the 38-62% retracement that closes back "
           "with the leg shows dip buyers/sellers defending it; take the continuation burst.",
           {"win_min": [30, 60, 90], "frac": [0.382, 0.5, 0.618]}, _leg_retrace,
           source="Fibonacci retracement practice (assistant reasoning)", author="agent"),
    Family("E-1667", "Calm-market VWAP stretch reversion",
           "When short-term volatility is below its slower level (calm) but price sits far from VWAP, no news-like "
           "flow justifies the gap and price drifts back toward VWAP.",
           {"k": [5, 8, 12], "ratio": [0.5, 0.7, 0.9]}, _calm_vwap_stretch,
           source="assistant reasoning", author="agent"),
]
