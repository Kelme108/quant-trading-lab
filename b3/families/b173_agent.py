"""Conveyor batch B-173 (agent, 2026-12-04). Snap-back and short-burst ideas: cross-market divergence, RSI(2), hourly open,
round numbers, gap fill, narrow-range break, VWAP touch, volume-spike close location, normalized drift, opening-bar retest."""
from __future__ import annotations

import numpy as np
import pandas as pd

from b3.esteira import Family


def _xmkt_divergence(ctx, p):
    nb, k = ctx.bars(p["move_min"]), p["k"]
    oc = ctx.other_close()
    own = ctx.c / ctx.prev(ctx.c, nb) - 1.0
    oth = oc / ctx.prev(oc, nb) - 1.0
    s = own + oth                      # WIN and WDO usually move in opposite directions: the sum is the overshoot
    typical = ctx.cached(("xs", nb), lambda: ctx.prev_sessions(np.abs(s), "mean"))
    short = (s >= k * typical) & (ctx.c < ctx.o)
    long = (s <= -k * typical) & (ctx.c > ctx.o)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _rsi2_fade(ctx, p):
    lo = p["lo"]
    r = ctx.rsi(2)
    long = r < lo
    short = r > 100 - lo
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _hour_open_fade(ctx, p):
    k = p["k"]
    hour = (ctx.minute // 60).astype(int)
    ho = pd.Series(ctx.o).groupby([ctx.day, hour]).transform("first").to_numpy()
    elapsed = (ctx.minute % 60) / ctx.tf + 1.0
    rm = ctx.cached("rng_mean20", lambda: ctx.roll(ctx.h - ctx.l, 20, "mean"))
    dev = (ctx.c - ho) / (rm * np.sqrt(elapsed))
    ok = elapsed >= 4
    short = ok & (dev >= k) & (ctx.c < ctx.o)
    long = ok & (dev <= -k) & (ctx.c > ctx.o)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _round_reject(ctx, p):
    step = float(p["step"])
    up = np.ceil(ctx.c / step) * step
    dn = np.floor(ctx.c / step) * step
    pc = ctx.prev(ctx.c, 1)
    short = (pc < up) & (ctx.h >= up) & (ctx.c < up) & (ctx.c < ctx.o)
    long = (pc > dn) & (ctx.l <= dn) & (ctx.c > dn) & (ctx.c > ctx.o)
    return long.astype(int) - short.astype(int)


def _gap_fade(ctx, p):
    g, n = p["gap"], ctx.bars(p["wait_min"])
    pcl = ctx.prev_session_value("close")
    gap = ctx.day_open / pcl - 1.0
    at = ctx.bar_in_day == n
    short = at & (gap >= g) & (ctx.c > pcl) & (ctx.c < ctx.day_open)
    long = at & (gap <= -g) & (ctx.c < pcl) & (ctx.c > ctx.day_open)
    return long.astype(int) - short.astype(int)


def _nr_break(ctx, p):
    n = int(p["n"])
    rng = ctx.h - ctx.l
    mn = ctx.cached(("rmin", n), lambda: ctx.roll(rng, n, "min"))
    narrow_prev = ctx.prev(rng, 1) <= ctx.prev(mn, 1)
    ph, pl = ctx.prev(ctx.h, 1), ctx.prev(ctx.l, 1)
    long = narrow_prev & (ctx.c > ph)
    short = narrow_prev & (ctx.c < pl)
    return long.astype(int) - short.astype(int)


def _vwap_touch(ctx, p):
    nb = ctx.bars(p["side_min"])
    vw = ctx.vwap()
    above = (ctx.c > vw).astype(float)
    below = (ctx.c < vw).astype(float)
    was_above = ctx.roll(above, nb, "min", include_current=False) == 1
    was_below = ctx.roll(below, nb, "min", include_current=False) == 1
    long = was_above & (ctx.l <= vw) & (ctx.c > vw) & (ctx.c > ctx.o)
    short = was_below & (ctx.h >= vw) & (ctx.c < vw) & (ctx.c < ctx.o)
    return long.astype(int) - short.astype(int)


def _vol_spike_follow(ctx, p):
    k = p["vol_k"]
    med = ctx.cached("vol_med", lambda: ctx.same_minute(ctx.v, "median"))
    rng = ctx.h - ctx.l
    loc = np.where(rng > 0, (ctx.c - ctx.l) / np.where(rng > 0, rng, 1.0), 0.5)
    spike = ctx.v > k * med
    long = spike & (loc >= 0.8) & (ctx.c > ctx.o)
    short = spike & (loc <= 0.2) & (ctx.c < ctx.o)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _tod_drift_fade(ctx, p):
    nb, k = ctx.bars(p["move_min"]), p["k"]
    move = ctx.c / ctx.prev(ctx.c, nb) - 1.0
    typical = ctx.cached(("abs_drift", nb), lambda: ctx.prev_sessions(np.abs(move), "mean"))
    z = move / typical
    short = (z >= k) & (ctx.c < ctx.o)
    long = (z <= -k) & (ctx.c > ctx.o)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _first_bar_retest(ctx, p):
    nb = ctx.bars(p["after_min"])
    first = ctx.bar_in_day == 0
    g = pd.DataFrame({"d": ctx.day, "h": np.where(first, ctx.h, np.nan), "l": np.where(first, ctx.l, np.nan)})
    fh = g.groupby("d")["h"].transform("max").to_numpy()
    fl = g.groupby("d")["l"].transform("min").to_numpy()
    pc = ctx.prev(ctx.c, 1)
    sl = ctx.session_low(include_current=False)
    sh = ctx.session_high(include_current=False)
    late = ctx.bar_in_day >= nb
    long = late & (pc > fh) & (ctx.l <= fh) & (ctx.c > fh) & (sl >= fl)
    short = late & (pc < fl) & (ctx.h >= fl) & (ctx.c < fl) & (sh <= fh)
    return long.astype(int) - short.astype(int)


FAMILIES = [
    Family("E-1728", "Cross-market divergence overshoot fade",
           "WIN and WDO normally move in opposite directions; when the sum of their returns overshoots its usual size, "
           "one leg ran ahead of the other and the leg that just turned tends to give a little back.",
           {"move_min": [5, 10, 15], "k": [2.0, 3.0]}, _xmkt_divergence,
           source="assistant reasoning", author="agent"),
    Family("E-1729", "RSI(2) extreme entry fade",
           "A 2-period RSI under 5-15 (or over 85-95) means a very short burst of one-sided flow; short-term "
           "mean reversion usually pays back a few ticks.",
           {"lo": [5, 10, 15]}, _rsi2_fade, source="assistant reasoning", author="agent"),
    Family("E-1730", "Hourly-open stretch fade",
           "Many participants and algos anchor to the open of the current clock hour; a stretch from it, scaled by the "
           "typical bar range, that turns back with a reversal bar tends to revert toward that anchor.",
           {"k": [1.5, 2.0, 2.5]}, _hour_open_fade, source="assistant reasoning", author="agent"),
    Family("E-1731", "Round-number rejection",
           "Limit orders cluster at round index levels; a bar that touches a round number and closes back on the side it "
           "came from shows the orders held, so price bounces a little.",
           {"step": [250, 500, 1000]}, _round_reject, markets=("WIN",), source="assistant reasoning", author="agent"),
    Family("E-1732", "Opening gap fade after a delay",
           "An opening gap whose price has already started to retrace (crossed back below/above the day open) but not "
           "yet filled usually keeps drifting toward the previous close.",
           {"gap": [0.001, 0.002, 0.003], "wait_min": [15, 30, 60]}, _gap_fade,
           source="assistant reasoning", author="agent"),
    Family("E-1733", "Narrowest-bar break follow",
           "A bar that is the narrowest of the last N shows a pause; the next bar closing beyond its extreme releases "
           "a short burst in that direction.",
           {"n": [7, 10, 15]}, _nr_break, source="assistant reasoning (NR7 idea)", author="agent"),
    Family("E-1734", "VWAP touch bounce",
           "After trading on one side of VWAP for a while, a touch of VWAP that closes back on the same side with a "
           "bar in that direction is institutional support/resistance holding; follow a little.",
           {"side_min": [10, 20, 30]}, _vwap_touch, source="assistant reasoning", author="agent"),
    Family("E-1735", "Volume-spike close-location follow",
           "A bar on several times the usual volume that closes in its top (bottom) fifth shows aggressive buying "
           "(selling) not yet absorbed; the next minutes tend to continue.",
           {"vol_k": [2.0, 3.0, 4.0]}, _vol_spike_follow, source="assistant reasoning", author="agent"),
    Family("E-1736", "Time-normalised drift fade",
           "A multi-bar drift measured against the typical size over the previous sessions that is unusually large and "
           "meets a reversing bar is a liquidity-driven overshoot that snaps back.",
           {"move_min": [10, 20, 30], "k": [2.0, 3.0]}, _tod_drift_fade, source="assistant reasoning", author="agent"),
    Family("E-1737", "Opening-bar retest bounce",
           "When the day has stayed on one side of the first bar's range, a retest of that bar's edge that closes "
           "back on the trend side is buyers (sellers) defending the open.",
           {"after_min": [10, 20, 30]}, _first_bar_retest, source="assistant reasoning", author="agent"),
]
