"""Conveyor batch B-155 (agent, 2026-11-26). WIN: short-box breaks read through new trigger details (clock-hour start, VWAP inside the break bar, day-extreme bounce, second close, shrinking bar, dollar confirmation, RSI divergence, volume crescendo, weak approach) plus a previous-hour pivot level."""
from __future__ import annotations

import numpy as np
import pandas as pd

from b3.esteira import Family


# ----------------------------------------------------------------------------------------------- helpers

def _box(ctx, win_min):
    """Box of the previous `win_min` minutes (current bar excluded) and its first close-breaks."""
    def make():
        nb = ctx.bars(win_min)
        hi = ctx.roll(ctx.h, nb, "max", include_current=False)
        lo = ctx.roll(ctx.l, nb, "min", include_current=False)
        up = ctx.cross(ctx.c > hi)
        dn = ctx.cross(ctx.c < lo)
        return up, dn, hi, lo
    return ctx.cached(("b155_box", win_min), make)


def _fade(up, dn, cond):
    cond = np.asarray(cond, bool)
    return (dn & cond).astype(int) - (up & cond).astype(int)


def _follow(up, dn, cond):
    cond = np.asarray(cond, bool)
    return (up & cond).astype(int) - (dn & cond).astype(int)


def _safe(x):
    x = np.asarray(x, float)
    return np.where(x > 0, x, np.nan)


# ----------------------------------------------------------------------------------------------- families

def _top_of_hour_fade(ctx, p):
    m = int(p["m"])
    up, dn, _, _ = _box(ctx, int(p["win_min"]))
    early = (np.asarray(ctx.minute) % 60) < m
    return _fade(up, dn, early)


def _vwap_inside_break_fade(ctx, p):
    up, dn, _, _ = _box(ctx, int(p["win_min"]))
    vw = ctx.vwap()
    inside = (ctx.l <= vw) & (ctx.h >= vw)
    return _fade(up, dn, inside)


def _day_extreme_bounce_fade(ctx, p):
    up, dn, hi, lo = _box(ctx, int(p["win_min"]))
    slo = ctx.session_low(include_current=False)
    shi = ctx.session_high(include_current=False)
    sell = up & (lo <= slo)
    buy = dn & (hi >= shi)
    return buy.astype(int) - sell.astype(int)


def _second_close_fade(ctx, p):
    up, dn, hi, lo = _box(ctx, int(p["win_min"]))
    pu = ctx.prev(up.astype(float)) > 0
    pd_ = ctx.prev(dn.astype(float)) > 0
    sell = pu & (ctx.c > ctx.prev(hi))
    buy = pd_ & (ctx.c < ctx.prev(lo))
    return buy.astype(int) - sell.astype(int)


def _shrinking_break_bar_fade(ctx, p):
    k = float(p["k"])
    up, dn, _, _ = _box(ctx, int(p["win_min"]))
    rng = ctx.h - ctx.l
    small = rng < k * ctx.prev(rng)
    return _fade(up, dn, small)


def _dollar_confirmed_follow(ctx, p):
    win = int(p["win_min"])

    def make():
        nb = ctx.bars(win)
        oc = ctx.other_close()
        omin = ctx.roll(oc, nb, "min", include_current=True)
        omax = ctx.roll(oc, nb, "max", include_current=True)
        return (oc <= omin) & (omax > omin), (oc >= omax) & (omax > omin)
    d_low, d_high = ctx.cached(("b155_dollar", win), make)
    up, dn, _, _ = _box(ctx, win)
    buy = up & d_low
    sell = dn & d_high
    return buy.astype(int) - sell.astype(int)


def _rsi_divergent_break_fade(ctx, p):
    d = float(p["d"])
    win = int(p["win_min"])
    nb = ctx.bars(win)
    up, dn, _, _ = _box(ctx, win)
    r = ctx.rsi(14)
    rmax = ctx.roll(r, nb, "max", include_current=False)
    rmin = ctx.roll(r, nb, "min", include_current=False)
    sell = up & (r < rmax - d)
    buy = dn & (r > rmin + d)
    return buy.astype(int) - sell.astype(int)


def _volume_crescendo_fade(ctx, p):
    m = int(p["m"])
    up, dn, _, _ = _box(ctx, int(p["win_min"]))
    rising = np.ones(ctx.n, bool)
    for j in range(m):
        rising &= ctx.prev(ctx.v, j) > ctx.prev(ctx.v, j + 1) if j > 0 else ctx.v > ctx.prev(ctx.v, 1)
    return _fade(up, dn, rising)


def _prev_hour_pivot_rejection(ctx, p):
    k = float(p["k"])

    def make():
        hour = np.asarray(ctx.minute) // 60
        df = pd.DataFrame({"d": ctx.day, "hr": hour, "h": ctx.h, "l": ctx.l, "c": ctx.c})
        agg = df.groupby(["d", "hr"]).agg(h=("h", "max"), l=("l", "min"), c=("c", "last"))
        piv = (agg["h"] + agg["l"] + agg["c"]) / 3.0
        prevp = piv.groupby(level=0).shift(1)
        idx = pd.MultiIndex.from_arrays([ctx.day, hour])
        return prevp.reindex(idx).to_numpy(float)
    P = ctx.cached("b155_hpiv", make)
    atr = ctx.roll(ctx.h - ctx.l, ctx.bars(20), "mean", include_current=False)
    from_above = ctx.prev(ctx.l) > P
    from_below = ctx.prev(ctx.h) < P
    buy = from_above & (ctx.l <= P) & (ctx.c >= P + k * atr) & (ctx.c > ctx.o)
    sell = from_below & (ctx.h >= P) & (ctx.c <= P - k * atr) & (ctx.c < ctx.o)
    return buy.astype(int) - sell.astype(int)


def _weak_approach_fade(ctx, p):
    q = float(p["q"])
    up, dn, _, _ = _box(ctx, int(p["win_min"]))
    loc = (ctx.c - ctx.l) / _safe(ctx.h - ctx.l)
    loc = np.where(np.isnan(loc), 0.5, loc)
    avg = ctx.roll(loc, 3, "mean", include_current=False)
    sell = up & (avg < q)
    buy = dn & (avg > 1.0 - q)
    return buy.astype(int) - sell.astype(int)


FAMILIES = [
    Family("E-1548", "Top-of-hour box-break fade",
           "Execution algos and desks that slice orders by the clock hour restart their schedules in the first "
           "minutes of each hour, and those prints are slice starts rather than information; a short box break "
           "made in that window is pushed by schedule restarts that the liquidity providers lean against, so fade it.",
           {"m": [5, 10, 15], "win_min": [15, 30]}, _top_of_hour_fade, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1549", "VWAP-inside break-bar fade",
           "A break bar whose range also spans the session VWAP fires the stops parked behind the box edge and "
           "the benchmark orders resting at VWAP in a single bar; both pools of liquidity are spent at once and no "
           "initiator is left to extend the move, so the break is faded.",
           {"win_min": [10, 15, 30]}, _vwap_inside_break_fade, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1550", "Day-extreme bounce box-break fade",
           "When the short box holds the day's low and price breaks its top, the break is the bounce off the low: "
           "short sellers covering, not new buyers; once covering is done the day's sellers are still above, "
           "so fade the break (mirror when the box holds the day's high).",
           {"win_min": [15, 30, 60]}, _day_extreme_bounce_fade, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1551", "Second-close confirmed break fade",
           "Traders who wait for a second close beyond the box before entering buy from the early breakout "
           "traders, who use that confirmation to take profit; the confirmation bar is where late demand meets "
           "early supply, so fade the second close beyond the edge.",
           {"win_min": [10, 15, 30]}, _second_close_fade, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1552", "Shrinking break-bar fade",
           "A break made by a bar narrower than the bar before it means the push is losing range as it reaches the "
           "edge: aggressors are lifting fewer levels per minute; the close beyond the box is a tired drift into "
           "resting orders, so fade it.",
           {"k": [0.5, 0.75, 1.0], "win_min": [15, 30]}, _shrinking_break_bar_fade, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1553", "Dollar-confirmed index break follow",
           "Foreign flow buys the index and sells the dollar together; a WIN box break up while WDO closes at its own "
           "window low (mirror down) carries a macro initiator working both legs, who keeps working the order "
           "after the break, so follow it.",
           {"win_min": [10, 15, 30]}, _dollar_confirmed_follow, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1554", "RSI-divergent box-break fade",
           "A close above the box with a 14-bar RSI below its peak inside the box means the price edge was reached "
           "with less net up-movement per bar than earlier: the push is weaker than the one that set the edge, "
           "so the break is faded (mirror for lows).",
           {"d": [0.0, 5.0, 10.0], "win_min": [15, 30]}, _rsi_divergent_break_fade, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1555", "Volume-crescendo break fade",
           "Volume rising bar after bar into a box break shows latecomers piling in as the edge gives; the "
           "crescendo is the climax of that crowd, liquidity providers fill it and the move gives back once the "
           "late flow is exhausted, so fade the break.",
           {"m": [2, 3], "win_min": [15, 30]}, _volume_crescendo_fade, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1556", "Previous-hour pivot rejection",
           "The typical price (H+L+C)/3 of the previous clock hour is the hour's fair value used by hourly-marking "
           "desks; a bar that reaches it from one side and closes back clearly away shows that value defended, "
           "so trade away from the level.",
           {"k": [0.0, 0.25, 0.5]}, _prev_hour_pivot_rejection, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1557", "Weak-approach break fade",
           "When the bars right before an up-break closed near their lows, sellers were hitting every rally into "
           "the edge; the break that follows is a stop sweep through that supply, not demand winning, and the "
           "sellers return once the stops are filled, so fade it (mirror for down-breaks).",
           {"q": [0.3, 0.4, 0.5], "win_min": [15, 30]}, _weak_approach_fade, markets=("WIN",),
           source="assistant reasoning", author="agent"),
]
