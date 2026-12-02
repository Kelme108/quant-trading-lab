"""Conveyor batch B-157 (agent, 2026-12-02). Mixed WIN ideas: day-range midpoint, regression channel, swing breaks,
EMA turns, micro-gaps, volatility expansion, VWAP-slope pullbacks, volume records, signed-volume flips, V-turns."""
from __future__ import annotations

import numpy as np
import pandas as pd

from b3.esteira import Family


def _mid_reclaim(ctx, p):
    nb = ctx.bars(p["hold_min"])
    f = p["range_frac"]
    hi, lo = ctx.session_high(include_current=True), ctx.session_low(include_current=True)
    mid = (hi + lo) / 2.0
    wide = (hi - lo) / ctx.c >= f
    was_below = ctx.roll((ctx.c < mid).astype(float), nb, "min", include_current=False) == 1
    was_above = ctx.roll((ctx.c > mid).astype(float), nb, "min", include_current=False) == 1
    up = wide & was_below & (ctx.c > mid)
    dn = wide & was_above & (ctx.c < mid)
    return up.astype(int) - dn.astype(int)


def _reg_channel_fade(ctx, p):
    nb = max(3, ctx.bars(p["win_min"]))
    k = p["k"]
    t = ctx.bar_in_day.astype(float)
    y = ctx.c - ctx.day_open
    sy = ctx.roll(y, nb, "sum")
    sty = ctx.roll(t * y, nb, "sum")
    syy = ctx.roll(y * y, nb, "sum")
    st = ctx.roll(t, nb, "sum")
    stt = ctx.roll(t * t, nb, "sum")
    with np.errstate(all="ignore"):
        den = nb * stt - st * st
        b = (nb * sty - st * sy) / den
        a = (sy - b * st) / nb
        sse = syy - a * sy - b * sty
        sd = np.sqrt(np.maximum(sse / nb, 0.0))
        z = np.where(sd > 0, (y - (a + b * t)) / sd, np.nan)
    short = z > k
    long = z < -k
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _fractal_break(ctx, p):
    s = int(p["side_bars"])
    w = 2 * s + 1
    cand_h, cand_l = ctx.prev(ctx.h, s), ctx.prev(ctx.l, s)
    mx = ctx.roll(ctx.h, w, "max")
    mn = ctx.roll(ctx.l, w, "min")
    ph = pd.Series(np.where(cand_h == mx, cand_h, np.nan))
    pl = pd.Series(np.where(cand_l == mn, cand_l, np.nan))
    lvl_h = ph.groupby(ctx.day).ffill().to_numpy()
    lvl_l = pl.groupby(ctx.day).ffill().to_numpy()
    up = ctx.cross(ctx.c > lvl_h)
    dn = ctx.cross(ctx.c < lvl_l)
    return up.astype(int) - dn.astype(int)


def _ema_turn(ctx, p):
    n, k = int(p["ema_bars"]), int(p["run_bars"])
    ema = ctx.cached(("ema", n), lambda: ctx.ema(ctx.c, n))
    slope = ema - ctx.prev(ema, 1)
    was_dn = ctx.roll((slope < 0).astype(float), k, "min", include_current=False) == 1
    was_up = ctx.roll((slope > 0).astype(float), k, "min", include_current=False) == 1
    long = was_dn & (slope > 0) & (ctx.c > ema)
    short = was_up & (slope < 0) & (ctx.c < ema)
    return long.astype(int) - short.astype(int)


def _micro_gap_hold(ctx, p):
    g = p["gap_k"]
    typ = ctx.cached("mean_range", lambda: ctx.prev_sessions(ctx.h - ctx.l, "mean"))
    ph, pl = ctx.prev(ctx.h, 1), ctx.prev(ctx.l, 1)
    up = ((ctx.o - ph) >= g * typ) & (ctx.c > ph) & (ctx.c > ctx.o)
    dn = ((pl - ctx.o) >= g * typ) & (ctx.c < pl) & (ctx.c < ctx.o)
    return up.astype(int) - dn.astype(int)


def _vol_expansion(ctx, p):
    ns, k = ctx.bars(p["short_min"]), p["ratio"]
    nl = ctx.bars(60)
    tr = ctx.h - ctx.l
    s = ctx.roll(tr, ns, "mean")
    lg = ctx.roll(tr, nl, "mean")
    with np.errstate(all="ignore"):
        cond = (s / lg) >= k
    net = ctx.c - ctx.prev(ctx.c, ns)
    c0 = ctx.cross(cond)
    return (c0 & (net > 0)).astype(int) - (c0 & (net < 0)).astype(int)


def _vwap_slope_pullback(ctx, p):
    thr, nb = p["slope"], ctx.bars(p["win_min"])
    vw = ctx.vwap()
    with np.errstate(all="ignore"):
        slope = vw / ctx.prev(vw, nb) - 1.0
    long = (slope >= thr) & (ctx.l <= vw) & (ctx.c > vw)
    short = (slope <= -thr) & (ctx.h >= vw) & (ctx.c < vw)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _volume_record_fade(ctx, p):
    nb = ctx.bars(p["look_min"])
    vmax = pd.Series(ctx.v).groupby(ctx.day).transform(lambda z: z.cummax().shift(1)).to_numpy()
    hi = ctx.roll(ctx.h, nb, "max", include_current=False)
    lo = ctx.roll(ctx.l, nb, "min", include_current=False)
    rec = (ctx.v > vmax) & (ctx.bar_in_day >= nb)
    short = rec & (ctx.h > hi) & (ctx.c > ctx.o)
    long = rec & (ctx.l < lo) & (ctx.c < ctx.o)
    return long.astype(int) - short.astype(int)


def _delta_flip(ctx, p):
    nb, th = ctx.bars(p["win_min"]), p["th"]
    signed = np.sign(ctx.c - ctx.o) * ctx.v
    num = ctx.roll(signed, nb, "sum")
    den = ctx.roll(ctx.v, nb, "sum")
    with np.errstate(all="ignore"):
        imb = np.where(den > 0, num / den, np.nan)
    return ctx.cross(imb >= th).astype(int) - ctx.cross(imb <= -th).astype(int)


def _v_turn(ctx, p):
    nb, k = ctx.bars(p["move_min"]), p["k"]
    r1 = ctx.c / ctx.prev(ctx.c, nb) - 1.0
    r0 = ctx.prev(r1, nb)
    typ = ctx.cached(("abs_r", nb), lambda: ctx.prev_sessions(np.abs(r1), "mean"))
    long = (r1 >= k * typ) & (r0 <= -k * typ)
    short = (r1 <= -k * typ) & (r0 >= k * typ)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


FAMILIES = [
    Family("E-1568", "Day-range midpoint reclaim",
           "After the price has stayed on one side of the day's high/low midpoint for a while, the first close across "
           "it in an already wide day marks balance shifting to the other side; follow the cross.",
           {"hold_min": [10, 20, 30], "range_frac": [0.004, 0.006, 0.008]}, _mid_reclaim,
           markets=("WIN",), source="assistant reasoning", author="agent"),
    Family("E-1569", "Regression-channel residual fade",
           "A close far outside the linear-regression channel of the last window is an overshoot relative to the "
           "local trend (unlike a Bollinger band, the drift is removed); liquidity providers fade it.",
           {"win_min": [30, 60], "k": [2.0, 2.5, 3.0]}, _reg_channel_fade,
           markets=("WIN",), source="assistant reasoning", author="agent"),
    Family("E-1570", "Confirmed swing-point break",
           "The last confirmed swing high/low (fractal with s bars on each side) holds resting stops; a close through "
           "it triggers them and the move follows.",
           {"side_bars": [2, 3, 5]}, _fractal_break,
           markets=("WIN",), source="assistant reasoning", author="agent"),
    Family("E-1571", "EMA slope turn after a run",
           "When an EMA that fell for several bars turns up with the close back above it, sellers have run out; follow "
           "the turn (and the mirror for a rise).",
           {"ema_bars": [10, 20, 30], "run_bars": [3, 5, 8]}, _ema_turn,
           markets=("WIN",), source="assistant reasoning", author="agent"),
    Family("E-1572", "Micro-gap hold follow",
           "A bar that opens beyond the previous bar's whole range and still closes beyond it shows aggressive market "
           "orders skipping the book that nobody faded within the bar; follow.",
           {"gap_k": [0.25, 0.5, 1.0]}, _micro_gap_hold,
           markets=("WIN",), source="assistant reasoning", author="agent"),
    Family("E-1573", "Volatility expansion start follow",
           "When short-window average bar range jumps above its 60-minute average, information or large orders have "
           "arrived; follow the net direction of that window.",
           {"short_min": [5, 10, 15], "ratio": [1.5, 2.0]}, _vol_expansion,
           markets=("WIN",), source="assistant reasoning", author="agent"),
    Family("E-1574", "Sloping-VWAP pullback",
           "When the session VWAP itself is clearly rising/falling, institutional average cost is moving with it; a "
           "touch of VWAP that closes back on the trend side is a buy-the-dip entry.",
           {"slope": [0.0005, 0.001, 0.0015], "win_min": [30, 60]}, _vwap_slope_pullback,
           markets=("WIN",), source="assistant reasoning", author="agent"),
    Family("E-1575", "Session volume-record exhaustion fade",
           "The biggest-volume bar of the session so far that also pokes to a new extreme and closes in its own "
           "direction is a climax: late participants buy the top; fade it.",
           {"look_min": [20, 30, 60]}, _volume_record_fade,
           markets=("WIN",), source="assistant reasoning", author="agent"),
    Family("E-1576", "Signed-volume imbalance flip",
           "Volume split by candle colour over a window crossing to a lopsided buy or sell share shows one side taking "
           "the book repeatedly; follow the first crossing.",
           {"win_min": [10, 20, 30], "th": [0.2, 0.3, 0.4]}, _delta_flip,
           markets=("WIN",), source="assistant reasoning", author="agent"),
    Family("E-1577", "V-turn thrust follow",
           "A move of unusual size that fully reverses the previous equally unusual opposite move is a stop-run and "
           "reversal; the trapped side must cover, so follow the new direction.",
           {"move_min": [10, 15, 20], "k": [0.75, 1.0, 1.5]}, _v_turn,
           markets=("WIN",), source="assistant reasoning", author="agent"),
]
