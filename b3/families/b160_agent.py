"""Conveyor batch B-160 (agent, 2026-12-02). Mixed: return semivariance, staircase failure, robust z fade, prior-range
anchors, VWAP slope, alternation break, floor pivots, first-hour mean fade, relative thrust, decisive VWAP slice."""
from __future__ import annotations

import numpy as np
import pandas as pd

from b3.esteira import Family


def _sgn(long, short):
    return long.astype(int) - short.astype(int)


def _semivar_share(ctx, p):
    nb = ctx.bars(p["window_min"])
    thr = p["share"]
    r = np.nan_to_num(ctx.c / ctx.prev(ctx.c, 1) - 1.0, nan=0.0)
    su = ctx.roll(np.where(r > 0, r * r, 0.0), nb, "sum")
    sd = ctx.roll(np.where(r < 0, r * r, 0.0), nb, "sum")
    tot = su + sd
    share = np.where(tot > 0, su / np.where(tot > 0, tot, 1.0), 0.5)
    ok = ~np.isnan(tot)
    return _sgn(ctx.cross(ok & (share >= thr)), ctx.cross(ok & (share <= 1 - thr)))


def _staircase_break(ctx, p):
    k = int(p["steps"])
    rising = (ctx.l > ctx.prev(ctx.l, 1)).astype(float)
    falling = (ctx.h < ctx.prev(ctx.h, 1)).astype(float)
    up_stair = ctx.roll(rising, k, "sum", include_current=False) == k
    dn_stair = ctx.roll(falling, k, "sum", include_current=False) == k
    short = up_stair & (ctx.c < ctx.prev(ctx.l, 1))
    long = dn_stair & (ctx.c > ctx.prev(ctx.h, 1))
    return _sgn(ctx.cross(long), ctx.cross(short))


def _mad_z_fade(ctx, p):
    n, k = int(p["bars"]), p["z"]
    med = pd.Series(ctx.c).groupby(ctx.day).transform(lambda z: z.rolling(n, min_periods=n).median()).to_numpy()
    dev = ctx.c - med
    mad = ctx.roll(np.abs(dev), n, "mean")
    z = np.where(mad > 0, dev / np.where(mad > 0, mad, 1.0), 0.0)
    ok = ~np.isnan(z)
    return _sgn(ctx.cross(ok & (z <= -k)), ctx.cross(ok & (z >= k)))


def _open_anchor_prev_range(ctx, p):
    f = p["frac"]
    pr = ctx.prev_session_value("high") - ctx.prev_session_value("low")
    up = ctx.cross(ctx.c > ctx.day_open + f * pr)
    dn = ctx.cross(ctx.c < ctx.day_open - f * pr)
    return _sgn(up, dn)


def _vwap_slope_turn(ctx, p):
    nb = ctx.bars(p["slope_min"])
    vw = ctx.vwap()
    slope = vw - ctx.prev(vw, nb)
    return _sgn(ctx.cross((slope > 0) & (ctx.c > vw)), ctx.cross((slope < 0) & (ctx.c < vw)))


def _alternation_break(ctx, p):
    a = int(p["alt_bars"])
    s = np.sign(ctx.c - ctx.o)
    ps = ctx.prev(s, 1)
    alt = (s * ps == -1).astype(float)
    chop = ctx.roll(alt, a, "sum", include_current=False) == a
    same = (s == ps) & (s != 0)
    return np.where(chop & same, s, 0).astype(int)


def _floor_pivot_cross(ctx, p):
    k = p["offset"]
    pdh, pdl, pdc = (ctx.prev_session_value(x) for x in ("high", "low", "close"))
    piv = (pdh + pdl + pdc) / 3.0
    rng = pdh - pdl
    return _sgn(ctx.cross(ctx.c > piv + k * rng), ctx.cross(ctx.c < piv - k * rng))


def _first_hour_mean_fade(ctx, p):
    k = p["k"]
    nb = ctx.bars(60)
    first = ctx.bar_in_day < nb
    m = pd.Series(np.where(first, ctx.c, np.nan)).groupby(ctx.day).transform("mean").to_numpy()
    typical = ctx.cached("mean_abs_dev_open", lambda: ctx.prev_sessions(np.abs(ctx.c / ctx.day_open - 1.0), "mean"))
    dev = (ctx.c - m) / m
    done = ~first
    return _sgn(ctx.cross(done & (dev <= -k * typical)), ctx.cross(done & (dev >= k * typical)))


def _relative_thrust(ctx, p):
    k = p["k"]
    h1, l1 = ctx.prev(ctx.h, 1), ctx.prev(ctx.l, 1)
    r1 = h1 - l1
    return _sgn(ctx.cross(ctx.c > h1 + k * r1), ctx.cross(ctx.c < l1 - k * r1))


def _vwap_slice_bar(ctx, p):
    k = p["body_k"]
    vw = ctx.vwap()
    body = np.abs(ctx.c - ctx.o)
    avg = ctx.roll(body, 20, "mean", include_current=False)
    long = (ctx.o < vw) & (ctx.c > vw) & (body >= k * avg)
    short = (ctx.o > vw) & (ctx.c < vw) & (body >= k * avg)
    return _sgn(ctx.cross(long), ctx.cross(short))


W = ("WIN",)
FAMILIES = [
    Family("E-1598", "Return semivariance share cross",
           "When most of the recent squared movement comes from up-bars (or down-bars), one side is doing the "
           "forcing and the other only absorbs; follow the first cross of the share.",
           {"window_min": [30, 60, 90], "share": [0.6, 0.7, 0.8]}, _semivar_share, markets=W,
           source="assistant reasoning (realized semivariance literature)", author="agent"),
    Family("E-1599", "Staircase failure",
           "After several bars of rising lows (or falling highs), stops sit under the last step; a close through "
           "it forces trend traders out and the move should keep going against the old trend.",
           {"steps": [3, 4, 5]}, _staircase_break, markets=W,
           source="assistant reasoning", author="agent"),
    Family("E-1600", "Robust z-score fade",
           "Close far from its rolling median in mean-absolute-deviation units is stretched by thin one-sided "
           "flow; liquidity providers fade it back toward the median.",
           {"bars": [30, 60, 90], "z": [1.5, 2.0, 2.5]}, _mad_z_fade, markets=W,
           source="assistant reasoning (robust statistics)", author="agent"),
    Family("E-1601", "Day-open anchor by previous range",
           "A move from the day's open of a fraction of yesterday's full range signals a day with real "
           "participation; late stop and breakout orders follow it.",
           {"frac": [0.2, 0.35, 0.5]}, _open_anchor_prev_range, markets=W,
           source="assistant reasoning", author="agent"),
    Family("E-1602", "VWAP slope turn with price confirmation",
           "When the session VWAP changes slope and price is already on that side of it, the average cost of the "
           "day's volume is migrating in that direction; buyers/sellers in profit hold.",
           {"slope_min": [10, 20, 30]}, _vwap_slope_turn, markets=W,
           source="assistant reasoning", author="agent"),
    Family("E-1603", "Alternation break",
           "A run of alternating bar colours is a balanced two-way market; the first repeated colour shows one side "
           "winning the rotation, follow it.",
           {"alt_bars": [3, 4, 6]}, _alternation_break, markets=W,
           source="assistant reasoning", author="agent"),
    Family("E-1604", "Floor-pivot offset cross",
           "Pivot levels from yesterday's high, low and close are published and watched by many desks; a close "
           "through the pivot (or a band around it) draws orders in that direction.",
           {"offset": [0.0, 0.25, 0.5]}, _floor_pivot_cross, markets=W,
           source="assistant reasoning (floor trader pivots)", author="agent"),
    Family("E-1605", "First-hour mean stretch fade",
           "After the opening hour, the average price of that hour is the day's first agreed value; when price is "
           "stretched from it by more than a typical day-open excursion, it tends to rotate back.",
           {"k": [1.0, 1.5, 2.0]}, _first_hour_mean_fade, markets=W,
           source="assistant reasoning (auction market theory)", author="agent"),
    Family("E-1606", "Range-relative thrust",
           "A close beyond the previous bar's extreme by a fraction of that bar's range is an expansion that "
           "scales with current volatility, not a fixed point size; follow it.",
           {"k": [0.25, 0.5, 1.0]}, _relative_thrust, markets=W,
           source="assistant reasoning", author="agent"),
    Family("E-1607", "Decisive VWAP slice bar",
           "A bar that opens on one side of VWAP and closes on the other with a body bigger than recent bars is "
           "a forceful change of control, unlike a drifting cross; follow it.",
           {"body_k": [1.0, 1.5, 2.0]}, _vwap_slice_bar, markets=W,
           source="assistant reasoning", author="agent"),
]
