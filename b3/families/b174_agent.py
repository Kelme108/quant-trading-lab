"""Conveyor batch B-174 (agent, 2026-12-04). Small, frequent snap-back / short-burst ideas: VWAP stretch, z-move fade,
dollar lead, late-day stretch, shrinking-body run, low-volume poke, absorption, prior-close revisit, seasonality, band re-entry."""
from __future__ import annotations

import numpy as np
from b3.esteira import Family


def _sgn(long, short):
    return np.asarray(long, bool).astype(int) - np.asarray(short, bool).astype(int)


def _vwap_stretch_fade(ctx, p):
    k = p["k"]
    with np.errstate(all="ignore"):
        vw = ctx.vwap()
        d = (ctx.c - vw) / vw
        typ = ctx.cached("abs_vw_dist", lambda: ctx.same_minute(np.nan_to_num(np.abs(d)), "mean"))
        long = d <= -k * typ
        short = d >= k * typ
        return _sgn(ctx.cross(long & (typ > 0)), ctx.cross(short & (typ > 0)))


def _z_move_fade(ctx, p):
    nb, k = ctx.bars(p["move_min"]), p["k"]
    with np.errstate(all="ignore"):
        step = ctx.c - ctx.prev(ctx.c, 1)
        sd = ctx.roll(step, ctx.bars(60), "std") * np.sqrt(nb)
        mv = ctx.c - ctx.prev(ctx.c, nb)
        z = np.where(sd > 0, mv / sd, np.nan)
        return _sgn(ctx.cross(z <= -k), ctx.cross(z >= k))


def _dollar_lead(ctx, p):
    nb, k = ctx.bars(p["move_min"]), p["k"]
    with np.errstate(all="ignore"):
        w = ctx.other_close()
        rw = w / ctx.prev(w, nb) - 1.0
        ri = ctx.c / ctx.prev(ctx.c, nb) - 1.0
        typ = ctx.cached(("abs_wdo", nb), lambda: ctx.prev_sessions(np.nan_to_num(np.abs(rw)), "mean"))
        short = (rw >= k * typ) & (ri >= 0) & (typ > 0)
        long = (rw <= -k * typ) & (ri <= 0) & (typ > 0)
        return _sgn(ctx.cross(long), ctx.cross(short))


def _late_vwap_fade(ctx, p):
    frac, win = p["frac"], p["window_min"]
    with np.errstate(all="ignore"):
        rng = ctx.session_high(True) - ctx.session_low(True)
        dist = ctx.c - ctx.vwap()
        late = ctx.minutes_to_close <= win
        ok = late & (rng > 0)
        short = ok & (dist >= frac * rng)
        long = ok & (dist <= -frac * rng)
        return _sgn(ctx.cross(long), ctx.cross(short))


def _shrinking_run_fade(ctx, p):
    r = int(p["run"])
    body = np.abs(ctx.c - ctx.o)
    up = ctx.c > ctx.o
    dn = ctx.c < ctx.o
    all_up = up.copy()
    all_dn = dn.copy()
    shrink = np.ones(ctx.n, bool)
    for j in range(r):
        uj = ctx.prev(up.astype(float), j) == 1
        dj = ctx.prev(dn.astype(float), j) == 1
        all_up &= uj
        all_dn &= dj
        if j > 0:
            shrink &= ctx.prev(body, j - 1) < ctx.prev(body, j)
    shrink &= ~np.isnan(ctx.prev(body, r - 1))
    return _sgn(ctx.cross(all_dn & shrink), ctx.cross(all_up & shrink))


def _lowvol_poke_fade(ctx, p):
    nb, vk = ctx.bars(p["lookback_min"]), p["vol_k"]
    hi = ctx.roll(ctx.h, nb, "max", include_current=False)
    lo = ctx.roll(ctx.l, nb, "min", include_current=False)
    med = ctx.cached("vol_med_b174", lambda: ctx.same_minute(ctx.v, "median"))
    quiet = ctx.v < vk * med
    short = quiet & (ctx.c > hi)
    long = quiet & (ctx.c < lo)
    return _sgn(ctx.cross(long), ctx.cross(short))


def _absorption_follow(ctx, p):
    k, rr = p["vol_k"], p["range_ratio"]
    nb = ctx.bars(10)
    rng = ctx.h - ctx.l
    med = ctx.cached("vol_med_b174", lambda: ctx.same_minute(ctx.v, "median"))
    trng = ctx.cached("rng_med_b174", lambda: ctx.same_minute(rng, "median"))
    trig = (ctx.v > k * med) & (rng < rr * trng) & (trng > 0)
    mv = ctx.c - ctx.prev(ctx.c, nb)
    return _sgn(ctx.cross(trig & (mv > 0)), ctx.cross(trig & (mv < 0)))


def _prior_close_revisit(ctx, p):
    win = p["window_min"]
    pc = ctx.prev_session_value("close")
    c1, c2 = ctx.prev(ctx.c, 1), ctx.prev(ctx.c, 2)
    early = (ctx.bar_in_day * ctx.fr.tf) <= win
    up = early & (ctx.c > pc) & (c1 > pc) & (c2 <= pc)
    dn = early & (ctx.c < pc) & (c1 < pc) & (c2 >= pc)
    return _sgn(up, dn)


def _seasonal_minute_follow(ctx, p):
    k = p["k"]
    with np.errstate(all="ignore"):
        r1 = np.nan_to_num(ctx.c / ctx.prev(ctx.c, 1) - 1.0)
        seas = ctx.cached("seas_mean", lambda: ctx.same_minute(r1, "mean"))
        typ = ctx.cached("seas_abs", lambda: ctx.same_minute(np.abs(r1), "mean"))
        long = (seas >= k * typ) & (typ > 0)
        short = (seas <= -k * typ) & (typ > 0)
        return _sgn(ctx.cross(long), ctx.cross(short))


def _band_reentry(ctx, p):
    nb, k = ctx.bars(p["win_min"]), p["k"]
    with np.errstate(all="ignore"):
        m = ctx.roll(ctx.c, nb, "mean")
        sd = ctx.roll(ctx.c, nb, "std")
        z = np.where(sd > 0, (ctx.c - m) / sd, np.nan)
        zp = ctx.prev(z, 1)
        long = (zp <= -k) & (z > -k)
        short = (zp >= k) & (z < k)
        return _sgn(long, short)


FAMILIES = [
    Family("E-1738", "VWAP stretch fade vs same-minute norm",
           "When the close sits further from session VWAP than is normal for that minute of day, short-term "
           "stretched positions snap back toward VWAP; fade the first bar of the stretch.",
           {"k": [1.5, 2.0, 3.0]}, _vwap_stretch_fade, source="assistant reasoning", author="agent"),
    Family("E-1739", "Z-scored short move fade",
           "A move over a few minutes that is several sigma of the recent 1-bar noise is mostly liquidity-driven "
           "and retraces a little; fade the first bar beyond the threshold.",
           {"move_min": [3, 5, 10], "k": [2.0, 2.5, 3.0]}, _z_move_fade, source="assistant reasoning", author="agent"),
    Family("E-1740", "Dollar move not yet in the index",
           "WIN and WDO are negatively linked; when the dollar moves sharply and the index has not yet gone the "
           "other way, arbitrage flow pushes the index inversely a little.",
           {"move_min": [5, 10, 15], "k": [1.0, 1.5, 2.0]}, _dollar_lead, markets=("WIN",),
           source="assistant reasoning", author="agent"),
    Family("E-1741", "Late-day VWAP stretch fade",
           "Near the close, positions are squared toward VWAP-benchmarked flow; a stretch of a large fraction of the "
           "day's range from VWAP in the last hours tends to revert.",
           {"frac": [0.25, 0.35, 0.5], "window_min": [60, 90, 120]}, _late_vwap_fade, source="assistant reasoning",
           author="agent"),
    Family("E-1742", "Shrinking-body run fade",
           "A run of same-colour bars whose bodies keep shrinking shows the aggressor tiring; the first small pullback "
           "follows. Fade the run at the last shrinking bar.",
           {"run": [3, 4, 5]}, _shrinking_run_fade, source="assistant reasoning", author="agent"),
    Family("E-1743", "Low-volume range poke fade",
           "A close beyond the recent range on below-normal volume lacks participation and tends to fall back "
           "into the range.",
           {"lookback_min": [20, 30, 60], "vol_k": [0.7, 1.0]}, _lowvol_poke_fade, source="assistant reasoning",
           author="agent"),
    Family("E-1744", "Absorption bar follow",
           "A heavy-volume bar with a small range means aggressive orders were absorbed by passive ones; the move "
           "before it usually resumes a little.",
           {"vol_k": [1.5, 2.0, 3.0], "range_ratio": [0.5, 0.7, 1.0]}, _absorption_follow,
           source="volume-price analysis (effort vs result)", author="agent"),
    Family("E-1745", "Prior-close revisit confirmed",
           "Early in the session, two closes on the far side of yesterday's close show the overnight gap being "
           "accepted; follow the direction of the cross.",
           {"window_min": [60, 120, 240]}, _prior_close_revisit, source="assistant reasoning", author="agent"),
    Family("E-1746", "Same-minute seasonal drift follow",
           "Scheduled flows (opens, fixings, rebalancing) give some minutes of the day a persistent signed drift; "
           "trade in the direction of the 20-session mean at that minute.",
           {"k": [0.1, 0.2, 0.3]}, _seasonal_minute_follow, source="intraday seasonality literature (assistant reasoning)",
           author="agent"),
    Family("E-1747", "Bollinger band re-entry",
           "After a close outside a k-sigma band of the recent mean, the first close back inside signals exhaustion "
           "of the stretch; trade the snap back toward the mean.",
           {"win_min": [30, 60, 90], "k": [2.0, 2.5]}, _band_reentry, source="assistant reasoning", author="agent"),
]
