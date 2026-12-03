"""Conveyor batch B-158 (agent, 2026-12-02). Mixed theme: gap failure, round numbers, hour turn, run exhaustion,
range used, acceleration, range extension, anchored VWAP, yesterday-same-minute, Heikin-Ashi flips."""
from __future__ import annotations

import numpy as np
from b3.esteira import Family


def _gap_fail(ctx, p):
    g = p["gap_frac"]
    pc = ctx.prev_session_value("close")
    gap = ctx.day_open / pc - 1.0
    early = ctx.bar_in_day < ctx.bars(120)
    short = early & (gap >= g) & (ctx.c < ctx.day_open)
    long = early & (gap <= -g) & (ctx.c > ctx.day_open)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _round_poke(ctx, p):
    s = float(p["step"])
    pc = ctx.prev(ctx.c, 1)
    up = np.ceil(pc / s) * s
    dn = np.floor(pc / s) * s
    short = (ctx.h >= up) & (ctx.c < up) & (pc < up)
    long = (ctx.l <= dn) & (ctx.c > dn) & (pc > dn)
    return long.astype(int) - short.astype(int)


def _hour_turn(ctx, p):
    nb, k = ctx.bars(p["move_min"]), p["k"]
    c1 = ctx.prev(ctx.c, 1)
    ret = c1 / ctx.prev(ctx.c, 1 + nb) - 1.0
    typ = ctx.cached(("hour_abs", nb), lambda: ctx.prev_sessions(np.abs(c1 / ctx.prev(ctx.c, 1 + nb) - 1.0), "mean"))
    turn = (ctx.minute % 60) < ctx.tf
    big = np.abs(ret) >= k * typ
    return (turn & big & (ret > 0)).astype(int) - (turn & big & (ret < 0)).astype(int)


def _unchanged_fade(ctx, p):
    n = int(p["run_bars"])
    d = np.sign(ctx.c - ctx.prev(ctx.c, 1))
    d = np.nan_to_num(d, nan=0.0)
    s = ctx.roll(d, n, "sum", include_current=False)
    flat = d == 0
    long = flat & (s == -n)
    short = flat & (s == n)
    return long.astype(int) - short.astype(int)


def _range_used(ctx, p):
    k, f = p["used_k"], p["retrace"]
    sh, sl = ctx.session_high(True), ctx.session_low(True)
    rng = sh - sl
    pr = ctx.prev_session_value("high") - ctx.prev_session_value("low")
    used = rng >= k * pr
    nb = ctx.bars(30)
    rh = ctx.roll(ctx.h, nb, "max") >= sh
    rl = ctx.roll(ctx.l, nb, "min") <= sl
    short = used & rh & (ctx.c < sh - f * rng)
    long = used & rl & (ctx.c > sl + f * rng)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _accel(ctx, p):
    m, a = ctx.bars(p["move_min"]), p["accel"]
    c1, c2 = ctx.prev(ctx.c, m), ctx.prev(ctx.c, 2 * m)
    r1, r2 = ctx.c / c1 - 1.0, c1 / c2 - 1.0
    typ = ctx.cached(("acc_abs", m), lambda: ctx.prev_sessions(np.abs(ctx.c / ctx.prev(ctx.c, m) - 1.0), "mean"))
    long = (r1 > 0) & (r2 > 0) & (r1 >= a * r2) & (r1 >= typ)
    short = (r1 < 0) & (r2 < 0) & (r1 <= a * r2) & (r1 <= -typ)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _range_extension(ctx, p):
    k = p["ext"]
    h1, l1 = ctx.prev(ctx.h, 1), ctx.prev(ctx.l, 1)
    pr = h1 - l1
    long = (pr > 0) & (ctx.c > h1 + k * pr) & (ctx.c > ctx.o)
    short = (pr > 0) & (ctx.c < l1 - k * pr) & (ctx.c < ctx.o)
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _anchored(ctx, p):
    n = ctx.n
    tp = (ctx.h + ctx.l + ctx.c) / 3.0
    def build():
        avl = np.full(n, np.nan); agl = np.zeros(n)
        avh = np.full(n, np.nan); agh = np.zeros(n)
        cur = -1
        for i in range(n):
            if ctx.day[i] != cur:
                cur = ctx.day[i]
                minl, maxh = np.inf, -np.inf
                pvl = vvl = pvh = vvh = 0.0
                sl = sh = i
            w = tp[i] * ctx.v[i]
            if ctx.l[i] < minl:
                minl, pvl, vvl, sl = ctx.l[i], w, ctx.v[i], i
            else:
                pvl += w; vvl += ctx.v[i]
            if ctx.h[i] > maxh:
                maxh, pvh, vvh, sh = ctx.h[i], w, ctx.v[i], i
            else:
                pvh += w; vvh += ctx.v[i]
            if vvl > 0:
                avl[i] = pvl / vvl
            if vvh > 0:
                avh[i] = pvh / vvh
            agl[i], agh[i] = i - sl, i - sh
        return avl, agl, avh, agh
    avl, agl, avh, agh = ctx.cached("anch_vwap", build)
    A = p["age_min"] / ctx.tf
    long = ctx.cross(ctx.c > avl) & (agl >= A)
    short = ctx.cross(ctx.c < avh) & (agh >= A)
    return long.astype(int) - short.astype(int)


def _yesterday_minute(ctx, p):
    m = p["margin"]
    y = ctx.same_minute(ctx.c, "mean", 1)
    rel = ctx.c / y - 1.0
    return ctx.cross(rel > m).astype(int) - ctx.cross(rel < -m).astype(int)


def _heikin_flip(ctx, p):
    n = int(p["run_bars"])
    def build():
        hc = (ctx.o + ctx.h + ctx.l + ctx.c) / 4.0
        col = np.zeros(ctx.n); run = np.zeros(ctx.n)
        cur = -1
        ho = 0.0; prev_hc = 0.0; pcol = 0; prun = 0
        for i in range(ctx.n):
            if ctx.day[i] != cur:
                cur = ctx.day[i]
                ho = (ctx.o[i] + ctx.c[i]) / 2.0
                pcol, prun = 0, 0
            else:
                ho = (ho + prev_hc) / 2.0
            prev_hc = hc[i]
            cl = 1 if hc[i] > ho else (-1 if hc[i] < ho else pcol)
            col[i] = cl
            run[i] = prun if cl != pcol else 0   # length of the opposite run just ended
            prun = prun + 1 if cl == pcol else 1
            pcol = cl
        return col, run
    col, run = ctx.cached("ha", build)
    long = (col > 0) & (run >= n)
    short = (col < 0) & (run >= n)
    return long.astype(int) - short.astype(int)


FAMILIES = [
    Family("E-1578", "Opening gap failure",
           "A gap at the open leaves the gap-side opening traders in profit; when the price closes back through the "
           "day open within two hours they are underwater and their exits push the same way. Follow the cross.",
           {"gap_frac": [0.002, 0.004, 0.006]}, _gap_fail, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1579", "Round-number poke fade",
           "Round index levels hold clustered resting orders; a bar that pokes through the next level and closes back "
           "means the orders absorbed the push, so trade away from the level.",
           {"step": [250, 500, 1000]}, _round_poke, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1580", "Hour-turn momentum",
           "Desks rebalance on the clock hour; a larger than usual move in the hour just ended is flow still being "
           "worked, so follow its direction at the first bar of the new hour.",
           {"move_min": [30, 60], "k": [1.0, 1.5, 2.0]}, _hour_turn, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1581", "Unchanged close after a run",
           "After a run of same-direction closes, a bar closing exactly unchanged shows the run lost its aggressor; "
           "the other side fades it.",
           {"run_bars": [2, 3, 4]}, _unchanged_fade, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1582", "Daily range used up",
           "When today's range already exceeds yesterday's full range, new late-comers chase an extended move; "
           "once the price retraces from a fresh extreme, fade back.",
           {"used_k": [0.8, 1.0, 1.3], "retrace": [0.1, 0.2, 0.3]}, _range_used, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1583", "Momentum acceleration follow",
           "A move that is larger than usual and accelerating versus the window before it shows urgency rising; "
           "followers join late, so follow the onset.",
           {"move_min": [10, 20, 30], "accel": [1.5, 2.0, 3.0]}, _accel, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1584", "Range-extension bar follow",
           "A bar that closes beyond the previous bar's extreme by a fraction of that bar's range, in its own "
           "direction, takes out the stops behind it; follow.",
           {"ext": [0.25, 0.5, 1.0]}, _range_extension, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1585", "VWAP anchored at the session extreme",
           "The volume-weighted price since the session low (high) is the break-even of everyone who bought (sold) "
           "the turn; a close back across it after a long time shows that group is winning or capitulating; follow.",
           {"age_min": [20, 40, 60]}, _anchored, markets=("WIN",),
           source="anchored VWAP practitioner use (assistant reasoning)", author="agent"),
    Family("E-1586", "Yesterday same-minute relative strength",
           "Comparing the price with the same minute of the previous session shows who gained in 24h; a cross "
           "beyond a margin starts a move of fund flow rebalancing; follow.",
           {"margin": [0.003, 0.006, 0.01]}, _yesterday_minute, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1587", "Heikin-Ashi colour flip after a run",
           "Smoothed Heikin-Ashi candles change colour only after a sustained counter move; a flip after a long "
           "run of the other colour marks a change of control; follow it.",
           {"run_bars": [3, 5, 8]}, _heikin_flip, markets=("WIN",),
           source="assistant reasoning", author="agent"),
]
