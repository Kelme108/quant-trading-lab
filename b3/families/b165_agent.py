"""Conveyor batch B-165 (agent, 2026-12-04). Small, frequent snap-back / short-burst ideas for a high win rate."""
from __future__ import annotations

import numpy as np
import pandas as pd

from b3.esteira import Family


def _gap_fill_start(ctx, p):
    thr = p["gap_frac"]
    win = p["window_min"]
    pc = ctx.prev_session_value("close")
    gap = ctx.day_open / pc - 1.0
    early = (ctx.bar_in_day * ctx.tf) < win
    short = early & (gap > thr) & (ctx.c < ctx.day_open)
    long = early & (gap < -thr) & (ctx.c > ctx.day_open)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _stoch_exit(ctx, p):
    nb = ctx.bars(p["window_min"])
    t = p["level"]
    hi = ctx.roll(ctx.h, nb, "max")
    lo = ctx.roll(ctx.l, nb, "min")
    rng = np.where(hi - lo > 0, hi - lo, np.nan)
    k = (ctx.c - lo) / rng
    long = k > t
    short = k < 1 - t
    prev_k = ctx.prev(k, 1)
    long = long & (prev_k <= t) & (prev_k > -1)
    short = short & (prev_k >= 1 - t)
    # only leave an extreme: previous bar was inside the extreme zone
    return long.astype(int) - short.astype(int)


def _lowvol_overshoot(ctx, p):
    k, vk = p["k"], p["vol_k"]
    ret = ctx.c / ctx.prev(ctx.c, 1) - 1.0
    typ = ctx.cached("abs_bar_ret", lambda: ctx.same_minute(np.nan_to_num(np.abs(ret)), "mean"))
    med = ctx.cached("vol_med2", lambda: ctx.same_minute(ctx.v, "median"))
    big = np.abs(ret) >= k * typ
    quiet = ctx.v < vk * med
    short = big & quiet & (ret > 0)
    long = big & quiet & (ret < 0)
    return long.astype(int) - short.astype(int)


def _halfhour_first_fade(ctx, p):
    w = p["first_min"]
    inwin = (ctx.minute % 30) < w
    key = ctx.day.astype(np.int64) * 100 + (ctx.minute // 30).astype(np.int64)
    g = pd.DataFrame({"k": key, "h": np.where(inwin, ctx.h, np.nan), "l": np.where(inwin, ctx.l, np.nan)})
    fh = g.groupby("k")["h"].transform("max").to_numpy()
    fl = g.groupby("k")["l"].transform("min").to_numpy()
    post = ~inwin
    short = post & (ctx.h > fh) & (ctx.c < fh)
    long = post & (ctx.l < fl) & (ctx.c > fl)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _ema_snapback(ctx, p):
    k = p["k"]
    n = ctx.bars(p["ema_min"])
    ema = ctx.cached(("ema2", n), lambda: ctx.ema(ctx.c, n))
    d = ctx.c / ema - 1.0
    scale = ctx.cached(("emadist", n), lambda: ctx.prev_sessions(np.nan_to_num(np.abs(d)), "mean"))
    long = d < -k * scale
    short = d > k * scale
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _morning_drift_fade(ctx, p):
    k = p["k"]
    trig = p["trigger_minute"]
    r = ctx.c / ctx.day_open - 1.0
    typ = ctx.cached("abs_ret_sm2", lambda: ctx.same_minute(np.abs(r), "mean"))
    first = (ctx.minute >= trig) & (ctx.prev(ctx.minute, 1) < trig)
    short = first & (r >= k * typ) & (typ > 0)
    long = first & (r <= -k * typ) & (typ > 0)
    return long.astype(int) - short.astype(int)


def _prev_close_stretch(ctx, p):
    k = p["k"]
    pc = ctx.prev_session_value("close")
    dist = ctx.c / pc - 1.0
    scale = ctx.cached("pc_dist", lambda: ctx.prev_sessions(np.nan_to_num(np.abs(dist)), "mean"))
    short = dist > k * scale
    long = dist < -k * scale
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _vwap_side_pullback(ctx, p):
    n = int(p["down_closes"])
    vw = ctx.vwap()
    down = (ctx.c < ctx.prev(ctx.c, 1)).astype(float)
    up = (ctx.c > ctx.prev(ctx.c, 1)).astype(float)
    was_down = ctx.roll(down, n, "min", include_current=False) == 1
    was_up = ctx.roll(up, n, "min", include_current=False) == 1
    long = was_down & (ctx.c > ctx.prev(ctx.h, 1)) & (ctx.c > vw)
    short = was_up & (ctx.c < ctx.prev(ctx.l, 1)) & (ctx.c < vw)
    return long.astype(int) - short.astype(int)


def _vwap_touch_bounce(ctx, p):
    k = p["k"]
    lag = ctx.bars(p["lookback_min"])
    vw = ctx.vwap()
    dev = ctx.c / vw - 1.0
    scale = ctx.cached("vw_dev", lambda: ctx.prev_sessions(np.nan_to_num(np.abs(dev)), "mean"))
    was_above = ctx.roll(dev, lag, "max", include_current=False) > k * scale
    was_below = ctx.roll(dev, lag, "min", include_current=False) < -k * scale
    long = was_above & (ctx.l <= vw) & (ctx.c > vw)
    short = was_below & (ctx.h >= vw) & (ctx.c < vw)
    return long.astype(int) - short.astype(int)


def _absorption_bar(ctx, p):
    vk = p["vol_k"]
    rng = ctx.h - ctx.l
    typ = ctx.cached("rng_typ", lambda: ctx.same_minute(rng, "mean"))
    med = ctx.cached("vol_med3", lambda: ctx.same_minute(ctx.v, "median"))
    heavy = (ctx.v > vk * med) & (rng < 0.8 * typ) & (rng > 0)
    loc = (ctx.c - ctx.l) / np.where(rng > 0, rng, np.nan)
    long = heavy & (loc >= 0.67)
    short = heavy & (loc <= 0.33)
    return long.astype(int) - short.astype(int)


def _pullback_close_streak(ctx, p):
    n = int(p["streak"])
    nb = ctx.bars(p["trend_min"])
    mv = ctx.c - ctx.prev(ctx.c, nb)
    up = (ctx.c > ctx.prev(ctx.c, 1)).astype(float)
    dn = (ctx.c < ctx.prev(ctx.c, 1)).astype(float)
    ups = ctx.roll(up, n, "min") == 1
    dns = ctx.roll(dn, n, "min") == 1
    # a short counter-streak inside a larger opposite move: fade the streak (snap back to the trend)
    long = dns & (ctx.prev(mv, n) > 0)
    short = ups & (ctx.prev(mv, n) < 0)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


FAMILIES = [
    Family("E-1648", "Opening gap fill start",
           "After a gap the early session often trades back through the open toward yesterday's close as gap "
           "holders take profit; the first close through the day open against the gap follows that fill.",
           {"gap_frac": [0.001, 0.002, 0.003], "window_min": [60, 120]}, _gap_fill_start,
           source="assistant reasoning", author="agent"),
    Family("E-1649", "Stochastic exit from an extreme",
           "When the close leaves the bottom (top) of its window range, the last sellers (buyers) are spent and "
           "the book snaps back a little.",
           {"window_min": [30, 60, 90], "level": [0.1, 0.2]}, _stoch_exit,
           source="assistant reasoning", author="agent"),
    Family("E-1650", "Low-volume overshoot fade",
           "A bar move far larger than typical but on below-normal volume is small orders in a thin book, not "
           "information; liquidity providers pull it back.",
           {"k": [2.0, 3.0, 4.0], "vol_k": [0.8, 1.0, 1.2]}, _lowvol_overshoot,
           source="assistant reasoning", author="agent"),
    Family("E-1651", "Half-hour first-range fade",
           "Many desks re-quote on the half-hour; a poke beyond the first minutes' range of the half-hour that "
           "closes back inside is a failed break that reverts.",
           {"first_min": [5, 10, 15]}, _halfhour_first_fade,
           source="assistant reasoning", author="agent"),
    Family("E-1652", "EMA stretch snap-back",
           "A close stretched from its EMA by more than the usual stretch of recent sessions is short-term "
           "liquidity demand; it reverts toward the mean.",
           {"k": [1.5, 2.0, 3.0], "ema_min": [30, 60]}, _ema_snapback,
           source="assistant reasoning", author="agent"),
    Family("E-1653", "Late-morning drift fade",
           "A morning drift from the open larger than typical for the minute, measured at a fixed clock time, "
           "tends to be partly given back as early-day momentum chasers take profit.",
           {"k": [0.75, 1.0, 1.5], "trigger_minute": [630, 660, 690]}, _morning_drift_fade,
           source="assistant reasoning", author="agent"),
    Family("E-1654", "Previous-close stretch fade",
           "Yesterday's close is the reference for gap and index-fund flows; when price stretches from it by more "
           "than usual it is pulled back toward it.",
           {"k": [1.0, 1.5, 2.0]}, _prev_close_stretch,
           source="assistant reasoning", author="agent"),
    Family("E-1655", "VWAP-side pullback resume",
           "On the buy side of VWAP, a few down closes are profit-taking; a close above the prior bar's high "
           "ends it and the burst resumes a little.",
           {"down_closes": [2, 3, 4]}, _vwap_side_pullback,
           source="assistant reasoning", author="agent"),
    Family("E-1656", "VWAP touch bounce after stretch",
           "After price was stretched from VWAP and returns to touch it, the many VWAP-benchmarked orders resting "
           "there absorb the move; a close back on the original side bounces.",
           {"k": [1.0, 1.5, 2.0], "lookback_min": [15, 30]}, _vwap_touch_bounce,
           source="assistant reasoning", author="agent"),
    Family("E-1657", "Heavy-volume small-range absorption",
           "A bar with high volume but small range means one side absorbed the other's market orders; the close "
           "location shows who won, and price drifts that way.",
           {"vol_k": [1.5, 2.0, 3.0]}, _absorption_bar,
           source="assistant reasoning", author="agent"),
]
