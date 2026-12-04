"""Conveyor batch B-163 (agent, 2026-12-03). Small snap-back / short-burst ideas: seasonality, cross-market lag, VWAP magnet, regimes."""
from __future__ import annotations

import numpy as np
import pandas as pd

from b3.esteira import Family


def _safe(x):
    return np.nan_to_num(np.asarray(x, float), nan=0.0)


def _seasonal_drift(ctx, p):
    H = ctx.bars(p["horizon_min"])
    q = p["q"]
    idx = np.arange(ctx.n) + H
    idc = np.minimum(idx, ctx.n - 1)
    ok = (idx < ctx.n) & (ctx.day[idc] == ctx.day)
    fwd = np.where(ok, ctx.c[idc] / ctx.c - 1.0, 0.0)
    m = ctx.same_minute(np.sign(fwd), "mean")       # only earlier sessions are read at bar t
    long = m >= q
    short = m <= -q
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _dollar_lag(ctx, p):
    nb, k = ctx.bars(p["move_min"]), p["k"]
    oc = ctx.other_close()
    rw = oc / ctx.prev(oc, nb) - 1.0
    ri = ctx.c / ctx.prev(ctx.c, nb) - 1.0
    tw = ctx.cached(("tw", nb), lambda: ctx.prev_sessions(_safe(np.abs(rw)), "mean"))
    ti = ctx.cached(("ti", nb), lambda: ctx.prev_sessions(_safe(np.abs(ri)), "mean"))
    still = np.abs(ri) <= 0.5 * ti
    long = (rw <= -k * tw) & still
    short = (rw >= k * tw) & still
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _late_vwap_magnet(ctx, p):
    win, k = p["window_min"], p["k"]
    vw = ctx.vwap()
    dev = (ctx.c - vw) / vw
    typ = ctx.cached("vwdev", lambda: ctx.prev_sessions(_safe(np.abs(dev)), "mean"))
    late = (ctx.minutes_to_close <= win) & (ctx.minutes_to_close >= 10)
    long = late & (dev <= -k * typ)
    short = late & (dev >= k * typ)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _autocorr_regime(ctx, p):
    nb, thr = ctx.bars(p["win_min"]), p["thr"]
    r = _safe(ctx.c / ctx.prev(ctx.c, 1) - 1.0)
    r1 = _safe(ctx.prev(r, 1))
    num = ctx.roll(r * r1, nb, "sum")
    den = ctx.roll(r * r, nb, "sum")
    rho = np.where(den > 0, num / np.where(den > 0, den, 1.0), 0.0)
    typ = ctx.cached("absr", lambda: ctx.prev_sessions(np.abs(r), "mean"))
    big_up, big_dn = r >= typ, r <= -typ
    long = ((rho <= -thr) & big_dn) | ((rho >= thr) & big_up)
    short = ((rho <= -thr) & big_up) | ((rho >= thr) & big_dn)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _stoch_hook(ctx, p):
    nb, lo = ctx.bars(p["win_min"]), p["lo"]
    hh = ctx.roll(ctx.h, nb, "max")
    ll = ctx.roll(ctx.l, nb, "min")
    span = hh - ll
    kk = np.where(span > 0, (ctx.c - ll) / np.where(span > 0, span, 1.0), 0.5)
    pk = ctx.prev(kk, 1)
    long = (pk <= lo) & (kk > lo)
    short = (pk >= 1 - lo) & (kk < 1 - lo)
    return long.astype(int) - short.astype(int)


def _decoupled_fade(ctx, p):
    k, after = p["k"], p["after_min"]
    oc = ctx.other_close()
    first = pd.Series(oc).groupby(ctx.day).transform("first").to_numpy()
    ri = ctx.c / ctx.day_open - 1.0
    rw = oc / first - 1.0
    ti = ctx.cached("ti_open", lambda: ctx.same_minute(_safe(np.abs(ri)), "mean"))
    tw = ctx.cached("tw_open", lambda: ctx.same_minute(_safe(np.abs(rw)), "mean"))
    old = ctx.bar_in_day * ctx.tf >= after
    up = old & (ri >= k * ti) & (rw >= k * tw)
    dn = old & (ri <= -k * ti) & (rw <= -k * tw)
    return ctx.cross(dn).astype(int) - ctx.cross(up).astype(int)


def _decel_fade(ctx, p):
    nb, k = ctx.bars(p["move_min"]), p["k"]
    move = ctx.c / ctx.prev(ctx.c, nb) - 1.0
    typ = ctx.cached(("mv", nb), lambda: ctx.prev_sessions(_safe(np.abs(move)), "mean"))
    rng = ctx.h - ctx.l
    avg = ctx.roll(rng, nb, "mean")
    small = rng <= 0.5 * avg
    short = (move >= k * typ) & small & (ctx.c < ctx.o)
    long = (move <= -k * typ) & small & (ctx.c > ctx.o)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _renko_reversal(ctx, p):
    k = p["brick_k"]
    rng = ctx.cached("brk_rng", lambda: ctx.prev_sessions(_safe(ctx.h - ctx.l), "mean"))
    brick = k * rng
    c, day = ctx.c, ctx.day
    out = np.zeros(ctx.n)
    cur, base, d = -1, 0.0, 0
    for i in range(ctx.n):
        if day[i] != cur:
            cur, base, d = day[i], c[i], 0
        b = brick[i]
        if not b > 0:
            continue
        if d == 0:
            if c[i] >= base + b:
                d, base = 1, base + b
            elif c[i] <= base - b:
                d, base = -1, base - b
        elif d == 1:
            if c[i] >= base + b:
                base += b * np.floor((c[i] - base) / b)
            elif c[i] <= base - 2 * b:
                d, base = -1, base - 2 * b
                out[i] = -1
        else:
            if c[i] <= base - b:
                base -= b * np.floor((base - c[i]) / b)
            elif c[i] >= base + 2 * b:
                d, base = 1, base + 2 * b
                out[i] = 1
    return out


def _band_reentry(ctx, p):
    nb, k = ctx.bars(p["win_min"]), p["k"]
    mid = ctx.roll(ctx.c, nb, "mean")
    sd = ctx.roll(ctx.c, nb, "std")
    up, lo = mid + k * sd, mid - k * sd
    short = (ctx.prev(ctx.c, 1) > ctx.prev(up, 1)) & (ctx.c <= up) & (sd > 0)
    long = (ctx.prev(ctx.c, 1) < ctx.prev(lo, 1)) & (ctx.c >= lo) & (sd > 0)
    return long.astype(int) - short.astype(int)


def _hh_hl_streak(ctx, p):
    n = int(p["n"])
    up = (ctx.h > ctx.prev(ctx.h, 1)) & (ctx.l > ctx.prev(ctx.l, 1))
    dn = (ctx.h < ctx.prev(ctx.h, 1)) & (ctx.l < ctx.prev(ctx.l, 1))
    su = ctx.roll(up.astype(float), n, "sum") == n
    sdn = ctx.roll(dn.astype(float), n, "sum") == n
    return ctx.cross(su).astype(int) - ctx.cross(sdn).astype(int)


FAMILIES = [
    Family("E-1628", "Same-minute seasonal drift",
           "If over the last 20 sessions the price at this minute of day drifted the same way over the next few minutes "
           "most of the time (scheduled flows, auctions, repeat order slicing), the drift tends to repeat; follow it.",
           {"horizon_min": [10, 15, 30], "q": [0.3, 0.4, 0.5]}, _seasonal_drift,
           source="assistant reasoning", author="agent"),
    Family("E-1629", "Cross-market impulse the other leg has not followed",
           "Index and dollar move inversely; when the other market makes an unusually large move and this one has stood "
           "still, arbitrageurs and hedgers close the gap within minutes; trade the catch-up.",
           {"move_min": [5, 10, 15], "k": [1.0, 1.5, 2.0]}, _dollar_lag,
           source="assistant reasoning", author="agent"),
    Family("E-1630", "Late-day VWAP magnet",
           "In the last hour funds benchmarked to VWAP and day traders closing out pull stretched prices back toward "
           "the session VWAP; fade a large deviation late in the session.",
           {"window_min": [45, 60, 90], "k": [1.0, 1.5, 2.0]}, _late_vwap_magnet, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1631", "Autocorrelation-regime bar trade",
           "When the recent bars alternate (negative lag-1 autocorrelation) a big bar is likely to be partly undone; "
           "when they persist (positive) it is likely to extend a little. Trade the bar according to the regime.",
           {"win_min": [30, 60, 90], "thr": [0.2, 0.3]}, _autocorr_regime,
           source="assistant reasoning", author="agent"),
    Family("E-1632", "Stochastic hook from the window extreme",
           "When the close sits at the very bottom (top) of the window range and then ticks back inside, the last "
           "aggressive sellers (buyers) are exhausted and a small bounce usually follows.",
           {"win_min": [30, 60, 120], "lo": [0.05, 0.1, 0.2]}, _stoch_hook,
           source="assistant reasoning", author="agent"),
    Family("E-1633", "Decoupled-day fade",
           "Index and dollar normally move in opposite directions; when both are far from their opens in the same "
           "direction the pair is out of line and the index leg tends to snap back.",
           {"k": [0.5, 1.0, 1.5], "after_min": [30, 60, 90]}, _decoupled_fade, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1634", "Decelerating run fade",
           "After a larger-than-usual run, a small-range bar that closes against it shows the aggressors have stopped "
           "pushing; the run tends to give back a little.",
           {"move_min": [10, 15, 20], "k": [1.0, 1.5, 2.0]}, _decel_fade, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1635", "Renko two-brick reversal",
           "A Renko brick sized to a multiple of the usual bar range filters noise; a reversal of two bricks means the "
           "side in control changed, and short bursts follow the first reversal.",
           {"brick_k": [4, 6, 8]}, _renko_reversal, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1636", "Bollinger band re-entry",
           "A close outside the band followed by a close back inside it is an overshoot that stopped; the price tends "
           "to drift back toward the mean a little.",
           {"win_min": [20, 30, 60], "k": [1.5, 2.0, 2.5]}, _band_reentry, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1637", "Higher-high higher-low streak follow",
           "When every one of the last n bars makes both a higher high and a higher low (lower for down), the order "
           "flow is one-sided and tends to carry a few more ticks.",
           {"n": [3, 4, 5]}, _hh_hl_streak, markets=("WIN",),
           source="assistant reasoning", author="agent"),
]
