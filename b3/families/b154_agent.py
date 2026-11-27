"""Conveyor batch B-154 (agent, 2026-11-26). WIN: short-box breaks read through new conditions (rotational bars, prior-close side, still dollar, drift-free box, failed retry, fast traverse, even volume, edge pressing, flat-top triangle) plus a clock-mark reversal of the previous half hour/hour."""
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
    return ctx.cached(("b154_box", win_min), make)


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

def _rotational_regime_fade(ctx, p):
    k = float(p["k"])

    def make():
        nb = ctx.bars(60)
        pk = np.log(ctx.h / _safe(ctx.l)) ** 2 / (4.0 * np.log(2.0))
        cc = np.nan_to_num(np.log(ctx.c / _safe(ctx.prev(ctx.c))) ** 2, nan=0.0)
        pk = np.nan_to_num(pk, nan=0.0)
        ratio = ctx.roll(pk, nb, "sum", include_current=True) / _safe(ctx.roll(cc, nb, "sum", include_current=True))
        base = ctx.prev_sessions(pk, "mean") / _safe(ctx.prev_sessions(cc, "mean"))
        return ratio / _safe(base)
    rel = ctx.cached("b154_rot", make)
    up, dn, _, _ = _box(ctx, int(p["win_min"]))
    return _fade(up, dn, rel >= k)


def _prior_close_side_break(ctx, p):
    k = float(p["k"])
    pc = ctx.prev_session_value("close")
    pr = ctx.prev_session_value("high") - ctx.prev_session_value("low")
    far = np.abs(ctx.c - pc) >= k * pr
    up, dn, _, _ = _box(ctx, int(p["win_min"]))
    brk = (up | dn) & far & (pr > 0)
    toward_up = pc > ctx.c
    return (brk & toward_up).astype(int) - (brk & ~toward_up).astype(int)


def _still_dollar_fade(ctx, p):
    k = float(p["k"])
    win = int(p["win_min"])

    def make():
        nb = ctx.bars(win)
        oc = ctx.other_close()
        rng = ctx.roll(oc, nb, "max", include_current=True) - ctx.roll(oc, nb, "min", include_current=True)
        typ = ctx.same_minute(rng, "median")
        return rng / _safe(typ)
    rel = ctx.cached(("b154_still", win), make)
    up, dn, _, _ = _box(ctx, win)
    return _fade(up, dn, rel <= k)


def _clock_mark_reversal(ctx, p):
    k = float(p["k"])
    look = int(p["look_min"])
    nb = ctx.bars(look)

    def make():
        ret = ctx.prev(ctx.c, 1) - ctx.prev(ctx.c, 1 + nb)
        typ = ctx.same_minute(np.abs(ret), "median")
        return ret, typ
    ret, typ = ctx.cached(("b154_mark", look), make)
    mark = (np.asarray(ctx.minute) % 30) == 0
    big = mark & (np.abs(ret) >= k * typ) & (typ > 0)
    return (big & (ret < 0)).astype(int) - (big & (ret > 0)).astype(int)


def _drift_free_box_fade(ctx, p):
    q = float(p["q"])
    win = int(p["win_min"])
    nb = ctx.bars(win)
    up, dn, hi, lo = _box(ctx, win)
    drift = np.abs(ctx.prev(ctx.c, 1) - ctx.prev(ctx.c, nb)) / _safe(hi - lo)
    return _fade(up, dn, drift <= q)


def _failed_retry_fade(ctx, p):
    m = ctx.bars(int(p["m_min"]))
    win = int(p["win_min"])
    up, dn, hi, lo = _box(ctx, win)

    def side(brk, level, failed_fn):
        def make():
            idx = np.arange(ctx.n, dtype=float)
            lvl = pd.Series(np.where(brk, level, np.nan)).groupby(ctx.day).ffill().to_numpy()
            last = pd.Series(np.where(brk, idx, np.nan)).groupby(ctx.day).ffill().to_numpy()
            fail = failed_fn(ctx.c, ctx.prev(lvl)) & ~brk
            seg = pd.Series(brk.astype(int)).groupby(ctx.day).cumsum().to_numpy()
            failed_any = pd.Series(fail.astype(float)).groupby([ctx.day, seg]).cummax().to_numpy()
            return ctx.prev(failed_any), ctx.prev(last)
        return make
    fu, lu = ctx.cached(("b154_fu", win), side(up, hi, lambda c, L: c < L))
    fd, ld = ctx.cached(("b154_fd", win), side(dn, lo, lambda c, L: c > L))
    idx = np.arange(ctx.n, dtype=float)
    sell = up & (fu > 0) & (idx - lu <= m)
    buy = dn & (fd > 0) & (idx - ld <= m)
    return buy.astype(int) - sell.astype(int)


def _fast_traverse_fade(ctx, p):
    r = ctx.bars(int(p["r_min"]))
    up, dn, hi, lo = _box(ctx, int(p["win_min"]))
    low_recent = ctx.roll(ctx.l, r, "min", include_current=False) <= lo
    high_recent = ctx.roll(ctx.h, r, "max", include_current=False) >= hi
    sell = up & low_recent
    buy = dn & high_recent
    return buy.astype(int) - sell.astype(int)


def _even_volume_follow(ctx, p):
    k = float(p["k"])
    win = int(p["win_min"])

    def make():
        nb = ctx.bars(win)
        cv = ctx.roll(ctx.v, nb, "std", include_current=False) / _safe(ctx.roll(ctx.v, nb, "mean", include_current=False))
        base = ctx.prev_sessions(cv, "mean")
        return cv / _safe(base)
    rel = ctx.cached(("b154_cv", win), make)
    up, dn, _, _ = _box(ctx, win)
    return _follow(up, dn, rel <= k)


def _edge_press_follow(ctx, p):
    q = float(p["q"])
    up, dn, hi, lo = _box(ctx, int(p["win_min"]))
    w = hi - lo
    press_hi = ctx.roll(ctx.c, 3, "min", include_current=False) >= hi - q * w
    press_lo = ctx.roll(ctx.c, 3, "max", include_current=False) <= lo + q * w
    buy = up & press_hi & (w > 0)
    sell = dn & press_lo & (w > 0)
    return buy.astype(int) - sell.astype(int)


def _flat_edge_triangle_follow(ctx, p):
    f = float(p["f"])
    win = int(p["win_min"])
    nb = ctx.bars(win)
    half = max(1, nb // 2)
    rest = max(1, nb - half)
    up, dn, hi, lo = _box(ctx, win)
    w = _safe(hi - lo)
    h2 = ctx.roll(ctx.h, half, "max", include_current=False)
    l2 = ctx.roll(ctx.l, half, "min", include_current=False)
    h1 = ctx.prev(ctx.roll(ctx.h, rest, "max", include_current=False), half)
    l1 = ctx.prev(ctx.roll(ctx.l, rest, "min", include_current=False), half)
    flat_top = np.abs(h2 - h1) <= f * w
    flat_bot = np.abs(l2 - l1) <= f * w
    rising_lows = (l2 - l1) >= 2 * f * w
    falling_highs = (h1 - h2) >= 2 * f * w
    buy = up & flat_top & rising_lows
    sell = dn & flat_bot & falling_highs
    return buy.astype(int) - sell.astype(int)


FAMILIES = [
    Family("E-1538", "Rotational-bar regime box-break fade",
           "When the last hour's high-low (Parkinson) variance is large next to its close-to-close variance, versus "
           "the usual ratio, bars keep trading to both ends and closing back inside: makers are recycling inventory "
           "within each bar; a short box break in that regime is one more swing to the edge that they sell (buy) "
           "back, so fade it.",
           {"k": [1.0, 1.2, 1.4], "win_min": [15, 30]}, _rotational_regime_fade, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1539", "Prior-close-side box break",
           "Far from yesterday's close, the participants carrying overnight positions have large variation-margin "
           "P&L and take profit toward the close, while hedgers re-centre there; a short box break toward the prior "
           "close rides that flow and a break away from it runs into it, so on any break trade toward the prior close.",
           {"k": [0.1, 0.2, 0.3], "win_min": [15, 30]}, _prior_close_side_break, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1540", "Still-dollar index break fade",
           "Foreign flow trades WIN and WDO together; when the dollar has barely moved over the box window "
           "(versus its usual range at this minute) no macro flow is driving the index, so a WIN box break is local "
           "inventory pushing through thin quotes and liquidity providers lean it back; fade it.",
           {"k": [0.5, 0.75, 1.0], "win_min": [15, 30]}, _still_dollar_fade, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1541", "Half-hour mark reversal of the previous block",
           "Desks and execution algos that work orders in half-hour and hourly blocks finish their slice at the "
           "clock mark; a move over the last block that is large for this time of day was partly their pressure, "
           "and when the mark passes that pressure stops and the move partly retraces; fade it at the mark.",
           {"k": [1.0, 1.5, 2.0], "look_min": [30, 60]}, _clock_mark_reversal, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1542", "Drift-free box break fade",
           "A box whose first and last closes are almost level, however wide it is, is a horizontal rotation where "
           "neither side made net progress; a close out of such a box is the end of one rotation, not a new "
           "direction, and the responsive traders who built the box push it back, so fade it.",
           {"q": [0.15, 0.3, 0.45], "win_min": [15, 30]}, _drift_free_box_fade, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1543", "Failed-break retry fade",
           "A recent break on the same side that already failed (closed back through its level) left trapped "
           "breakout traders who use the retry to exit at break-even, and showed resting size above the edge; the "
           "second attempt meets both, so fade a same-side break soon after a failed one.",
           {"m_min": [15, 30, 60], "win_min": [15, 30]}, _failed_retry_fade, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1544", "Fast full-traverse box break fade",
           "When the box's low (high) was printed only a few minutes before the price closed out of its high (low), "
           "the whole box was crossed in one burst by impatient orders; the burst exhausts its urgency on arrival "
           "and the makers it swept re-quote behind it, so the break gives part of the run back; fade it.",
           {"r_min": [3, 5, 10], "win_min": [15, 30]}, _fast_traverse_fade, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1545", "Even-volume box break follow",
           "When bar volumes in the box are unusually even (low dispersion versus the last 20 sessions), a sliced "
           "parent order is being worked by an execution algorithm at a steady pace; when the box breaks, that "
           "steady participant keeps buying (selling) through it, so follow the break.",
           {"k": [0.7, 0.8, 0.9], "win_min": [15, 30]}, _even_volume_follow, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1546", "Edge-pressing box break follow",
           "Several closes in a row parked just under the box high mean buyers kept absorbing the sellers at the "
           "edge without pulling back; when the edge finally gives, the sellers there are exhausted and the stops "
           "beyond it fire into an already-committed buyer, so follow the break (mirror at the low).",
           {"q": [0.2, 0.3, 0.4], "win_min": [15, 30]}, _edge_press_follow, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1547", "Flat-edge triangle break follow",
           "A box whose highs hold flat while its lows rise (ascending triangle) shows sellers resting at one price "
           "while buyers step in ever higher; once that resting size is filled the close through the flat edge "
           "meets no supply and the rising buyers' stops are far, so follow the break (mirror for a flat bottom).",
           {"f": [0.1, 0.15, 0.2], "win_min": [20, 40]}, _flat_edge_triangle_follow, markets=("WIN",),
           source="assistant reasoning", author="agent"),
]
