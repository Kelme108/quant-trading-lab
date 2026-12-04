"""Conveyor batch B-172 (agent, 2026-12-04). Short-horizon snap-back and short-burst ideas: skew, structure
mismatch, close-location flips, composite candles, volume pairs, late-day fades."""
from __future__ import annotations

import numpy as np

from b3.esteira import Family


def _out(long, short):
    return long.astype(int) - short.astype(int)


def _skew_fade(ctx, p):
    nb = max(3, ctx.bars(p["win_min"]))
    r = ctx.c - ctx.prev(ctx.c, 1)
    m3 = ctx.roll(r ** 3, nb, "mean")
    sd = ctx.roll(r, nb, "std")
    sk = np.where(sd > 0, m3 / np.where(sd > 0, sd, 1.0) ** 3, 0.0)
    k = p["k"]
    long = (sk < -k) & (ctx.c > ctx.o)
    short = (sk > k) & (ctx.c < ctx.o)
    return _out(ctx.cross(long), ctx.cross(short))


def _capitulation_count(ctx, p):
    nb = ctx.bars(p["lookback_min"])
    lo = ctx.roll(ctx.l, nb, "min", include_current=False)
    hi = ctx.roll(ctx.h, nb, "max", include_current=False)
    nl = (ctx.l < lo).astype(float)
    nh = (ctx.h > hi).astype(float)
    cl = ctx.roll(nl, 5, "sum")
    ch = ctx.roll(nh, 5, "sum")
    m = p["m"]
    long = (cl >= m) & (ctx.c > ctx.o) & (ctx.c > ctx.prev(ctx.h, 1))
    short = (ch >= m) & (ctx.c < ctx.o) & (ctx.c < ctx.prev(ctx.l, 1))
    return _out(ctx.cross(long), ctx.cross(short))


def _colour_structure(ctx, p):
    nb = ctx.bars(p["avg_min"])
    rng = ctx.h - ctx.l
    avg = ctx.roll(rng, nb, "mean", include_current=False)
    big = rng >= p["k"] * avg
    ph, pl = ctx.prev(ctx.h, 1), ctx.prev(ctx.l, 1)
    short = big & (ctx.c > ctx.o) & (ctx.h < ph) & (ctx.l < pl)
    long = big & (ctx.c < ctx.o) & (ctx.h > ph) & (ctx.l > pl)
    return _out(ctx.cross(long), ctx.cross(short))


def _loc_flip(ctx, p):
    rng = ctx.h - ctx.l
    loc = np.where(rng > 0, (ctx.c - ctx.l) / np.where(rng > 0, rng, 1.0), 0.5)
    pl = ctx.prev(loc, 1)
    prng = ctx.prev(rng, 1)
    th = p["th"]
    ok = (prng > 0) & (rng > 0)
    long = ok & (pl <= th) & (loc >= 1 - th)
    short = ok & (pl >= 1 - th) & (loc <= th)
    return _out(long, short)


def _shallow_retrace(ctx, p):
    nb = ctx.bars(30)
    rng = ctx.h - ctx.l
    avg = ctx.roll(rng, nb, "mean", include_current=False)
    pr, pc, po = ctx.prev(rng, 1), ctx.prev(ctx.c, 1), ctx.prev(ctx.o, 1)
    pavg = ctx.prev(avg, 1)
    wide = pr >= p["k"] * pavg
    f = p["frac"]
    long = wide & (pc > po) & (ctx.l >= pc - f * pr) & (ctx.c > pc)
    short = wide & (pc < po) & (ctx.h <= pc + f * pr) & (ctx.c < pc)
    return _out(ctx.cross(long), ctx.cross(short))


def _composite_hammer(ctx, p):
    n = max(2, ctx.bars(p["win_min"]))
    lo = ctx.roll(ctx.l, n, "min")
    hi = ctx.roll(ctx.h, n, "max")
    op = ctx.prev(ctx.o, n - 1)
    rng = hi - lo
    ok = rng > 0
    safe = np.where(ok, rng, 1.0)
    w = p["w"]
    lower = (np.minimum(op, ctx.c) - lo) / safe
    upper = (hi - np.maximum(op, ctx.c)) / safe
    long = ok & (lower >= w) & ((ctx.c - lo) / safe >= 0.7)
    short = ok & (upper >= w) & ((hi - ctx.c) / safe >= 0.7)
    return _out(ctx.cross(long), ctx.cross(short))


def _volume_pair(ctx, p):
    rng = ctx.h - ctx.l
    safe = np.where(rng > 0, rng, 1.0)
    body = np.abs(ctx.c - ctx.o) / safe
    up = (ctx.c > ctx.o) & (body >= p["body"])
    dn = (ctx.c < ctx.o) & (body >= p["body"])
    pv = ctx.prev(ctx.v, 1)
    pup, pdn = ctx.prev(up.astype(float), 1) == 1, ctx.prev(dn.astype(float), 1) == 1
    big = ctx.v >= p["k"] * pv
    long = up & pup & big
    short = dn & pdn & big
    return _out(long, short)


def _open_at_extreme(ctx, p):
    nb = ctx.bars(30)
    avg = ctx.roll(ctx.h - ctx.l, nb, "mean", include_current=False)
    sh = ctx.session_high(False)
    sl = ctx.session_low(False)
    t = p["tol"] * avg
    late = ctx.bar_in_day * ctx.tf >= p["min_min"]
    long = late & (ctx.o >= sh - t) & (ctx.c > ctx.o)
    short = late & (ctx.o <= sl + t) & (ctx.c < ctx.o)
    return _out(ctx.cross(long), ctx.cross(short))


def _mad_stretch(ctx, p):
    nb = max(3, ctx.bars(p["win_min"]))
    mean = ctx.roll(ctx.c, nb, "mean")
    step = np.abs(ctx.c - ctx.prev(ctx.c, 1))
    mad = ctx.roll(step, nb, "mean")
    z = np.where(mad > 0, (ctx.c - mean) / np.where(mad > 0, mad, 1.0), 0.0)
    k = p["k"]
    long = (z <= -k) & (ctx.c > ctx.o)
    short = (z >= k) & (ctx.c < ctx.o)
    return _out(ctx.cross(long), ctx.cross(short))


def _preclose_fade(ctx, p):
    nb = ctx.bars(30)
    move = ctx.c / ctx.prev(ctx.c, nb) - 1.0
    typical = ctx.cached(("abs_move_pc", nb), lambda: ctx.prev_sessions(np.abs(move), "mean"))
    win = (ctx.minutes_to_close <= p["start_min"]) & (ctx.minutes_to_close >= 10)
    k = p["k"]
    short = win & (move >= k * typical) & (ctx.c < ctx.o)
    long = win & (move <= -k * typical) & (ctx.c > ctx.o)
    return _out(ctx.cross(long), ctx.cross(short))


FAMILIES = [
    Family("E-1718", "Return-skew capitulation fade",
           "A strongly negative short-window skew of bar changes means one violent flush amid small moves; the "
           "forced sellers are done and price usually recovers a little once a bar turns up (mirror for rallies).",
           {"win_min": [20, 30, 60], "k": [1.0, 1.5, 2.0]}, _skew_fade, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1719", "Repeated new-low capitulation bounce",
           "Several fresh window lows within five bars mark a stop-run cascade; the first bar that closes up and "
           "above the previous high shows the cascade is over, and a small bounce usually follows.",
           {"lookback_min": [30, 60, 120], "m": [2, 3, 4]}, _capitulation_count, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1720", "Colour-structure mismatch follow",
           "A green bar that still makes a lower high and lower low was bought only weakly; sellers control the "
           "structure, so the next small move tends to follow the structure, not the colour.",
           {"avg_min": [20, 30, 60], "k": [0.5, 0.8, 1.0]}, _colour_structure, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1721", "Close-location flip",
           "When a bar closes at the top of its range right after a bar that closed at the bottom, aggressive "
           "buyers have overrun the previous seller close; follow the flip for a few ticks.",
           {"th": [0.2, 0.3, 0.4]}, _loc_flip, markets=("WIN",), source="assistant reasoning", author="agent"),
    Family("E-1722", "Shallow retrace after a wide bar",
           "After a wide bar, a next bar that gives back only a small fraction of it and then closes beyond its "
           "close shows no one fading the move; short-burst continuation.",
           {"k": [1.5, 2.0, 2.5], "frac": [0.25, 0.38, 0.5]}, _shallow_retrace, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1723", "Rolling composite hammer",
           "Merging the last N bars into one candle, a long lower wick with a close near the top means the dip was "
           "bought across several bars; price tends to keep rising briefly (mirror for the shooting star).",
           {"win_min": [15, 30, 60], "w": [0.5, 0.6, 0.7]}, _composite_hammer, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1724", "Volume-doubling same-direction pair",
           "Two consecutive strong-body bars in one direction where the second has clearly more volume show new "
           "participants joining the move; follow a little further.",
           {"k": [1.5, 2.0, 3.0], "body": [0.5, 0.7]}, _volume_pair, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1725", "Bar opening at the session extreme",
           "A bar that opens at or beside the session high/low and moves further away means the extreme is being "
           "accepted rather than rejected; follow the short burst.",
           {"tol": [0.0, 0.25, 0.5], "min_min": [30, 60, 120]}, _open_at_extreme, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1726", "Mean-absolute-step stretch fade",
           "Distance from the window mean measured in average bar steps flags an over-extended close; once a bar "
           "turns back, price usually snaps part of the way to the mean.",
           {"win_min": [20, 30, 60], "k": [3.0, 4.5, 6.0]}, _mad_stretch, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1727", "Pre-close position-squaring fade",
           "In the last 10 to 60 minutes day traders square positions; a 30-minute move larger than usual is "
           "partly reversed once a bar turns against it.",
           {"start_min": [30, 45, 60], "k": [1.0, 1.5, 2.0]}, _preclose_fade, markets=("WIN",),
           source="assistant reasoning", author="agent"),
]
