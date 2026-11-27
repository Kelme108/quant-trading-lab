"""Conveyor batch B-156 (agent, 2026-11-27). New regime/shape filters on short-box breaks (box value location, wick walls, coiling, close-only breaks, CC/range variance, two-sided hours, gap-filled days, inside-IB days) plus a counter-day break fade."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from b3.esteira import Family


def _box(ctx, nb):
    hi = ctx.roll(ctx.h, nb, "max", include_current=False)
    lo = ctx.roll(ctx.l, nb, "min", include_current=False)
    return hi, lo


def _breaks(ctx, hi, lo):
    up = ctx.cross(ctx.c > hi)
    dn = ctx.cross(ctx.c < lo)
    return up, dn


def _fade(up, dn, cond_up, cond_dn=None):
    if cond_dn is None:
        cond_dn = cond_up
    long = dn & cond_dn
    short = up & cond_up
    return long.astype(int) - short.astype(int)


# E-1558 box value location
def _box_value_location(ctx, p):
    nb = ctx.bars(p["win_min"])
    q = p["q"]
    hi, lo = _box(ctx, nb)
    pv = ctx.roll(ctx.c * ctx.v, nb, "sum", include_current=False)
    vv = ctx.roll(ctx.v, nb, "sum", include_current=False)
    with np.errstate(divide="ignore", invalid="ignore"):
        bvw = pv / vv
        pos = (bvw - lo) / (hi - lo)
    up, dn = _breaks(ctx, hi, lo)
    return _fade(up, dn, pos <= q, pos >= 1.0 - q)


# E-1559 wick-walled box
def _wick_walled(ctx, p):
    nb = ctx.bars(p["win_min"])
    f = p["f"]
    hi, lo = _box(ctx, nb)
    cmax = ctx.roll(ctx.c, nb, "max", include_current=False)
    cmin = ctx.roll(ctx.c, nb, "min", include_current=False)
    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = (cmax - cmin) / (hi - lo)
    up, dn = _breaks(ctx, hi, lo)
    return _fade(up, dn, ratio <= f)


# E-1560 coiling box
def _coiling_box(ctx, p):
    nb = max(2, ctx.bars(p["win_min"]))
    half = max(1, nb // 2)
    c_ = p["c"]
    hi, lo = _box(ctx, nb)
    rh = ctx.roll(ctx.h, half, "max", include_current=False)
    rl = ctx.roll(ctx.l, half, "min", include_current=False)
    r_recent = rh - rl
    r_early = ctx.prev(r_recent, half)
    up, dn = _breaks(ctx, hi, lo)
    return _fade(up, dn, (r_early > 0) & (r_recent <= c_ * r_early))


# E-1561 counter-day break fade (trade with the day)
def _counter_day_break(ctx, p):
    nb = ctx.bars(p["win_min"])
    k = p["k"]
    r = ctx.c / ctx.day_open - 1.0
    typ = ctx.cached("b156_absret_sm", lambda: ctx.same_minute(np.abs(r), "mean"))
    hi, lo = _box(ctx, nb)
    up, dn = _breaks(ctx, hi, lo)
    up_day = r >= k * typ
    dn_day = r <= -k * typ
    return _fade(up, dn, dn_day, up_day)


# E-1562 stationary box midpoint
def _stationary_mid(ctx, p):
    nb = ctx.bars(p["win_min"])
    q = p["q"]
    hi, lo = _box(ctx, nb)
    mid = (hi + lo) / 2.0
    midp = ctx.prev(mid, nb)
    cond = np.abs(mid - midp) <= q * (hi - lo)
    up, dn = _breaks(ctx, hi, lo)
    return _fade(up, dn, cond)


# E-1563 close-only break fade
def _close_only_break(ctx, p):
    nb = ctx.bars(p["win_min"])
    hi, lo = _box(ctx, nb)
    chi = ctx.roll(ctx.c, nb, "max", include_current=False)
    clo = ctx.roll(ctx.c, nb, "min", include_current=False)
    short = ctx.cross(ctx.c > chi) & (ctx.h <= hi)
    long = ctx.cross(ctx.c < clo) & (ctx.l >= lo)
    return long.astype(int) - short.astype(int)


# E-1564 inside-initial-balance day
def _inside_ib(ctx, p):
    ib = p["ib_min"]
    nb = ctx.bars(p["win_min"])
    start = pd.Series(ctx.minute).groupby(ctx.day).transform("first").to_numpy()
    in_ib = ctx.minute < start + ib
    hh = pd.Series(np.where(in_ib, ctx.h, -np.inf)).groupby(ctx.day).cummax().to_numpy()
    ll = pd.Series(np.where(in_ib, ctx.l, np.inf)).groupby(ctx.day).cummin().to_numpy()
    sh = ctx.session_high(include_current=True)
    sl = ctx.session_low(include_current=True)
    state = (~in_ib) & (sh <= hh) & (sl >= ll)
    hi, lo = _box(ctx, nb)
    up, dn = _breaks(ctx, hi, lo)
    return _fade(up, dn, state)


# E-1565 close-to-close vs range variance
def _cc_vs_range(ctx, p):
    nb = max(3, ctx.bars(p["win_min"]))
    th = p["th"]
    lc = np.log(ctx.c)
    dc = lc - ctx.prev(lc, 1)
    cc = ctx.roll(dc * dc, nb, "mean", include_current=False)
    with np.errstate(divide="ignore", invalid="ignore"):
        hl = np.log(ctx.h / ctx.l)
    pk = ctx.roll(hl * hl, nb, "mean", include_current=False) / (4.0 * math.log(2.0))
    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = cc / pk
    hi, lo = _box(ctx, nb)
    up, dn = _breaks(ctx, hi, lo)
    return _fade(up, dn, (pk > 0) & (ratio <= th))


# E-1566 two-sided recent hour
def _two_sided_hour(ctx, p):
    L = ctx.bars(p["look_min"])
    nb = ctx.bars(p["win_min"])
    sh = ctx.session_high(include_current=False)
    sl = ctx.session_low(include_current=False)
    nh = (ctx.h > sh).astype(float)
    nl = (ctx.l < sl).astype(float)
    nh_prev = ctx.roll(nh, L, "max", include_current=False)
    nl_prev = ctx.roll(nl, L, "max", include_current=False)
    state = (nh_prev == 1) & (nl_prev == 1)
    hi, lo = _box(ctx, nb)
    up, dn = _breaks(ctx, hi, lo)
    return _fade(up, dn, state)


# E-1567 gap-filled day
def _gap_filled_day(ctx, p):
    nb = ctx.bars(p["win_min"])
    g = p["g"]
    pc = ctx.prev_session_value("close")
    gap = np.abs(ctx.day_open / pc - 1.0)
    sh = ctx.session_high(include_current=True)
    sl = ctx.session_low(include_current=True)
    state = (gap >= g) & (sl <= pc) & (sh >= pc)
    hi, lo = _box(ctx, nb)
    up, dn = _breaks(ctx, hi, lo)
    return _fade(up, dn, state)


_SRC = "assistant reasoning"

FAMILIES = [
    Family("E-1558", "Box value-location break fade",
           "When the volume-weighted average close of the last window sits in the half of the box far from the edge "
           "being broken, the box's accepted value and its resting inventory lie away from that edge; a close beyond "
           "it is an excursion away from value with no traded size behind it, and the box's two-sided traders pull it back.",
           {"win_min": [15, 30, 60], "q": [0.3, 0.4, 0.5]}, _box_value_location, markets=("WIN",), source=_SRC, author="agent"),
    Family("E-1559", "Wick-walled box break fade",
           "When the closes of the window span only a small part of its high-low range, both edges were probed many "
           "times and rejected inside each bar: resting limit orders wall both sides. A close beyond one wall is "
           "one more probe into that resting size and is leaned back into the box.",
           {"win_min": [15, 30, 60], "f": [0.5, 0.6, 0.7]}, _wick_walled, markets=("WIN",), source=_SRC, author="agent"),
    Family("E-1560", "Coiling box break fade",
           "When the second half of the window trades in a much narrower range than the first, the market is coiling "
           "into a balance point that both sides accept. The first close beyond the whole box comes from traders "
           "chasing a break with no new information, and the coil's liquidity providers fade it.",
           {"win_min": [20, 30, 60], "c": [0.4, 0.5, 0.6]}, _coiling_box, markets=("WIN",), source=_SRC, author="agent"),
    Family("E-1561", "Counter-day box break fade",
           "On a day that has already moved more than usual from its open, a short-box break AGAINST the day's "
           "direction is profit-taking or a stop run by short-term traders; the participant driving the day absorbs "
           "it and resumes, so trade the break back in the day's direction.",
           {"win_min": [15, 30, 60], "k": [0.5, 1.0, 1.5]}, _counter_day_break, markets=("WIN",), source=_SRC, author="agent"),
    Family("E-1562", "Stationary-centre box break fade",
           "When the midpoint of the last window barely moved from the midpoint of the window before it, the market "
           "has rotated around one centre for two windows (multi-window balance). A close beyond the current box in "
           "that state is one more swing around a fixed centre and returns toward it.",
           {"win_min": [15, 30, 60], "q": [0.1, 0.2, 0.3]}, _stationary_mid, markets=("WIN",), source=_SRC, author="agent"),
    Family("E-1563", "Close-only break fade",
           "A close above the window's highest CLOSE that still does not exceed the window's highest HIGH breaks a "
           "level only close-based systems see; the true extreme with its stops is untouched, so the close-breakout "
           "buyers meet the sellers who already rejected that zone intrabar; fade it (mirror at the low).",
           {"win_min": [15, 30, 60]}, _close_only_break, markets=("WIN",), source=_SRC, author="agent"),
    Family("E-1564", "Inside-initial-balance day box break fade",
           "While the session has not yet traded outside its initial balance (first 30-90 minutes), no initiative "
           "participant has accepted a new price and the day is still balancing inside the opening auction's range. "
           "Short-box breaks inside it are rotations that responsive traders fade.",
           {"ib_min": [30, 60, 90], "win_min": [10, 20, 30]}, _inside_ib, markets=("WIN",), source=_SRC, author="agent"),
    Family("E-1565", "Low close-to-close variance box break fade",
           "When close-to-close variance over the window is low relative to the Parkinson high-low variance of the "
           "same bars, prices travel inside each bar but closes keep returning to the same place: two-sided "
           "intrabar rotation absorbs every push. A box break in that tape is absorbed the same way.",
           {"win_min": [15, 30, 60], "th": [0.5, 0.75, 1.0]}, _cc_vs_range, markets=("WIN",), source=_SRC, author="agent"),
    Family("E-1566", "Two-sided-hour box break fade",
           "When the recent window has printed BOTH a new session high and a new session low, both stop pools have "
           "just been run and the day's extremes are fresh rejections on each side. The next short-box break meets "
           "traders who just saw both sides fail, so it is faded.",
           {"look_min": [30, 60, 90], "win_min": [10, 20, 30]}, _two_sided_hour, markets=("WIN",), source=_SRC, author="agent"),
    Family("E-1567", "Gap-filled day box break fade",
           "After an opening gap has been fully filled (today's range now contains yesterday's close), the gap "
           "traders' target is reached and both the gap holders and the fillers are flat. The day becomes a "
           "rotation around the prior close, so short-box breaks are faded.",
           {"win_min": [15, 30, 60], "g": [0.0, 0.002, 0.004]}, _gap_filled_day, markets=("WIN",), source=_SRC, author="agent"),
]
