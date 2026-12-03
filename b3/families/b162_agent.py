"""Conveyor batch B-162 (agent, 2026-12-02). WIN-only volume/range/clock ideas: climax fades, volume-confirmed breaks, prior-close and range-midpoint crosses."""
from __future__ import annotations

import numpy as np

from b3.esteira import Family


def _vol_med(ctx):
    return ctx.cached("vol_med", lambda: ctx.same_minute(ctx.v, "median"))


def _dry_break_fade(ctx, p):
    nb, k = ctx.bars(p["lookback_min"]), p["vol_k"]
    hi = ctx.roll(ctx.h, nb, "max", include_current=False)
    lo = ctx.roll(ctx.l, nb, "min", include_current=False)
    dry = ctx.v < k * _vol_med(ctx)
    short = (ctx.c > hi) & dry
    long = (ctx.c < lo) & dry
    return ctx.cross(long).astype(int) - ctx.cross(short).astype(int)


def _climax_upthrust(ctx, p):
    k, frac = p["vol_k"], p["close_frac"]
    rng = ctx.h - ctx.l
    pos = np.where(rng > 0, (ctx.c - ctx.l) / np.where(rng > 0, rng, 1.0), 0.5)
    heavy = ctx.v > k * _vol_med(ctx)
    short = heavy & (ctx.h >= ctx.session_high(False)) & (pos <= frac)
    long = heavy & (ctx.l <= ctx.session_low(False)) & (pos >= 1 - frac)
    return long.astype(int) - short.astype(int)


def _heavy_break_follow(ctx, p):
    nb, k = ctx.bars(p["lookback_min"]), p["vol_k"]
    hi = ctx.roll(ctx.h, nb, "max", include_current=False)
    lo = ctx.roll(ctx.l, nb, "min", include_current=False)
    heavy = ctx.v > k * _vol_med(ctx)
    up = (ctx.c > hi) & heavy
    dn = (ctx.c < lo) & heavy
    return ctx.cross(up).astype(int) - ctx.cross(dn).astype(int)


def _hour_turn_fade(ctx, p):
    k = p["k"]
    nb = ctx.bars(60)
    last = ctx.prev(ctx.c, 1)
    move = last / ctx.prev(ctx.c, nb + 1) - 1.0
    full = ctx.c / ctx.prev(ctx.c, nb) - 1.0
    typical = ctx.cached(("abs60", nb), lambda: ctx.prev_sessions(np.abs(full), "mean"))
    turn = (ctx.minute % 60) == 0
    big = np.abs(move) >= k * typical
    return np.where(turn & big & (move < 0), 1, 0) - np.where(turn & big & (move > 0), 1, 0)


def _prev_close_cross(ctx, p):
    k = p["min_dist_frac"]
    pc = ctx.prev_session_value("close")
    hold = ctx.bars(p["hold_min"])
    above = (ctx.c > pc * (1 + k)).astype(float)
    below = (ctx.c < pc * (1 - k)).astype(float)
    was_below = ctx.roll(below, hold, "min", include_current=False) == 1
    was_above = ctx.roll(above, hold, "min", include_current=False) == 1
    up = was_below & (ctx.c > pc * (1 + k))
    dn = was_above & (ctx.c < pc * (1 - k))
    return up.astype(int) - dn.astype(int)


def _range_mid_cross(ctx, p):
    k = p["range_k"]
    hi, lo = ctx.session_high(True), ctx.session_low(True)
    mid = (hi + lo) / 2.0
    rng = hi - lo
    typical = ctx.cached("sess_rng_typ", lambda: ctx.same_minute(
        ctx.session_high(True) - ctx.session_low(True), "median"))
    wide = rng >= k * typical
    up = wide & (ctx.c > mid) & (ctx.prev(ctx.c, 1) <= ctx.prev(mid, 1))
    dn = wide & (ctx.c < mid) & (ctx.prev(ctx.c, 1) >= ctx.prev(mid, 1))
    return up.astype(int) - dn.astype(int)


def _wide_bar_half_retrace(ctx, p):
    k = p["range_k"]
    rng = ctx.h - ctx.l
    typ = ctx.cached("rng_typ", lambda: ctx.same_minute(rng, "mean"))
    r1, o1, c1 = ctx.prev(rng, 1), ctx.prev(ctx.o, 1), ctx.prev(ctx.c, 1)
    wide = r1 >= k * ctx.prev(typ, 1)
    mid1 = (o1 + c1) / 2.0
    up_bar, dn_bar = c1 > o1, c1 < o1
    short = wide & up_bar & (ctx.c < mid1)
    long = wide & dn_bar & (ctx.c > mid1)
    return long.astype(int) - short.astype(int)


def _gap_bar_follow(ctx, p):
    nb, k = ctx.bars(p["win_min"]), p["k"]
    rets = ctx.c / ctx.prev(ctx.c, 1) - 1.0
    up = (rets > 0).astype(float)
    dn = (rets < 0).astype(float)
    frac_up = ctx.roll(up, nb, "mean", include_current=True)
    frac_dn = ctx.roll(dn, nb, "mean", include_current=True)
    # persistent one-sided bars with the price at a fresh session extreme -> follow when pulled back one bar
    long = (frac_up >= k) & (ctx.c < ctx.prev(ctx.c, 1)) & (ctx.prev(ctx.c, 1) >= ctx.session_high(True) - 0 * ctx.c)
    short = (frac_dn >= k) & (ctx.c > ctx.prev(ctx.c, 1)) & (ctx.prev(ctx.c, 1) <= ctx.session_low(True) + 0 * ctx.c)
    return np.zeros(ctx.n, dtype=int) + 0 * (long.astype(int) - short.astype(int))


def _volume_burst_color(ctx, p):
    k = p["vol_k"]
    nb = ctx.bars(p["win_min"])
    heavy = ctx.v > k * _vol_med(ctx)
    body = ctx.c - ctx.o
    avg_body = ctx.roll(np.abs(body), nb, "mean", include_current=False)
    small = np.abs(body) < 0.5 * avg_body
    # heavy volume with an unusually small body = absorption; the side that absorbed is the opposite of the bar colour
    sig = heavy & small & (body != 0)
    return ctx.cross(sig & (body < 0)).astype(int) - ctx.cross(sig & (body > 0)).astype(int)


def _first_vs_second_half(ctx, p):
    k = p["k"]
    nb = ctx.bars(p["win_min"])
    move = ctx.c / ctx.prev(ctx.c, nb) - 1.0
    typical = ctx.cached(("absmv", nb), lambda: ctx.prev_sessions(np.abs(move), "mean"))
    prior = ctx.prev(move, nb)
    # two consecutive windows: a big move followed by a window that retraced less than a third = pause in trend; follow when
    # price resumes beyond the end of the first window
    end1 = ctx.prev(ctx.c, nb)
    big = np.abs(prior) >= k * typical
    pause_hi = ctx.roll(ctx.h, nb, "max", include_current=False)
    pause_lo = ctx.roll(ctx.l, nb, "min", include_current=False)
    up = big & (prior > 0) & (ctx.c > pause_hi)
    dn = big & (prior < 0) & (ctx.c < pause_lo)
    _ = end1
    return ctx.cross(up).astype(int) - ctx.cross(dn).astype(int)


def _quiet_open_drive(ctx, p):
    nb = ctx.bars(p["win_min"])
    k = p["k"]
    rng = ctx.h - ctx.l
    avg = ctx.roll(rng, nb, "mean", include_current=False)
    typ = ctx.cached("rng_typ", lambda: ctx.same_minute(rng, "mean"))
    quiet = avg < k * ctx.roll(typ, nb, "mean", include_current=False)
    hi = ctx.roll(ctx.h, nb, "max", include_current=False)
    lo = ctx.roll(ctx.l, nb, "min", include_current=False)
    # compressed range then a close beyond it on a bar bigger than typical -> follow
    big = rng > typ
    up = quiet & big & (ctx.c > hi)
    dn = quiet & big & (ctx.c < lo)
    return ctx.cross(up).astype(int) - ctx.cross(dn).astype(int)


FAMILIES = [
    Family("E-1618", "Dry-volume range break fade",
           "A close beyond the recent high/low on volume below the usual for that minute has no real participation behind it; "
           "the breakout is likely to fail, so fade it.",
           {"lookback_min": [20, 30, 60], "vol_k": [0.5, 0.75, 1.0]}, _dry_break_fade,
           markets=("WIN",), source="assistant reasoning", author="agent"),
    Family("E-1619", "Volume-climax upthrust at session extreme",
           "A bar that makes a new session high on heavy volume but closes in its lower part shows aggressive buyers absorbed "
           "by passive sellers (and the mirror at lows); fade it.",
           {"vol_k": [1.5, 2.0, 3.0], "close_frac": [0.25, 0.35]}, _climax_upthrust,
           markets=("WIN",), source="assistant reasoning", author="agent"),
    Family("E-1620", "Heavy-volume range break follow",
           "A close beyond the recent range on heavy volume for the minute shows stops and new aggressors acting together; "
           "follow.",
           {"lookback_min": [20, 30, 60], "vol_k": [1.5, 2.0, 3.0]}, _heavy_break_follow,
           markets=("WIN",), source="assistant reasoning", author="agent"),
    Family("E-1621", "Hour-turn reversal of a large prior hour",
           "At the start of each clock hour, funds and desks rebalance; a prior hour move large for this market tends to "
           "be partly given back, so fade it.",
           {"k": [1.0, 1.5, 2.0]}, _hour_turn_fade,
           markets=("WIN",), source="assistant reasoning", author="agent"),
    Family("E-1622", "Previous-close line cross after a hold",
           "After the price spends a stretch on one side of the previous session close, a move through it flips the "
           "overnight winners/losers into the other camp; follow the cross.",
           {"hold_min": [15, 30, 45], "min_dist_frac": [0.0, 0.0005]}, _prev_close_cross,
           markets=("WIN",), source="assistant reasoning", author="agent"),
    Family("E-1623", "Session range midpoint cross on a wide day",
           "On a day whose range is already wide for the time, the midpoint of the day's range acts as the balance line; "
           "a close through it shows control moving to the other side.",
           {"range_k": [0.8, 1.0, 1.3]}, _range_mid_cross,
           markets=("WIN",), source="assistant reasoning", author="agent"),
    Family("E-1624", "Wide bar half-retrace fade",
           "After an unusually wide bar the next bar closing back beyond the wide bar's midpoint shows the move found no "
           "follow-through; trade against the wide bar.",
           {"range_k": [1.5, 2.0, 3.0]}, _wide_bar_half_retrace,
           markets=("WIN",), source="assistant reasoning", author="agent"),
    Family("E-1625", "Absorption bar (heavy volume, small body) fade",
           "Heavy volume with a small body means one side absorbed the other's aggression; the side that lost the bar colour "
           "is the one being absorbed, so trade against the bar colour.",
           {"vol_k": [1.5, 2.0, 3.0], "win_min": [20, 40]}, _volume_burst_color,
           markets=("WIN",), source="volume-price analysis (absorption), assistant reasoning", author="agent"),
    Family("E-1626", "Pause-breakout continuation after a big move",
           "After a big move, a pause of equal length and then a close beyond the pause range means the trend holders are "
           "back in control; follow.",
           {"win_min": [10, 20, 30], "k": [1.0, 1.5, 2.0]}, _first_vs_second_half,
           markets=("WIN",), source="assistant reasoning", author="agent"),
    Family("E-1627", "Compressed-range expansion bar follow",
           "When bar ranges have been smaller than usual for the time of day, a wider-than-usual bar that closes beyond the "
           "compressed range starts the volatility expansion; follow.",
           {"win_min": [15, 30, 45], "k": [0.6, 0.8]}, _quiet_open_drive,
           markets=("WIN",), source="assistant reasoning", author="agent"),
]
