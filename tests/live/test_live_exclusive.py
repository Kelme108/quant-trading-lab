"""Real account: one contract at a time across robots (owner 2026-12-03)."""

from live.core.engine import Engine
from live.core.exclusive import EntryLock
from live_helpers import SCENARIO_A, SYMBOL, Rig


def rig_with_lock(tmp_path, lock, other_volume=0.0):
    rig = Rig(tmp_path, SCENARIO_A)
    rig.broker.account_volume = lambda symbol=None: other_volume + sum(abs(p.volume) for p in rig.broker.positions())
    rig.engine = Engine(rig.broker, rig.strategy, rig.clock, rig.cal, rig.journal, rig.risk, rig.ks,
                        [SYMBOL], volume=1.0, alert=rig.alerts.append, entry_lock=lock)
    rig.engine.start()
    return rig


def test_entry_goes_through_when_the_account_is_flat(tmp_path):
    rig = rig_with_lock(tmp_path, EntryLock(tmp_path / "e.lock", 1))
    rig.run(2, 5)
    assert rig.broker.positions() and not (tmp_path / "e.lock").exists()      # lock released after the order


def test_entry_refused_when_another_robot_holds_the_contract(tmp_path):
    rig = rig_with_lock(tmp_path, EntryLock(tmp_path / "e.lock", 1), other_volume=1.0)
    rig.run(2, 5)
    assert rig.broker.positions() == []
    assert any("account_max_contracts" in v["reasons"] for v in rig.kinds("veto"))


def test_entry_refused_while_another_robot_holds_the_lock(tmp_path):
    other = EntryLock(tmp_path / "e.lock", 1)
    assert other.acquire()
    rig = rig_with_lock(tmp_path, EntryLock(tmp_path / "e.lock", 1))
    rig.run(2, 5)
    assert rig.broker.positions() == []
    assert any("account_entry_lock_busy" in v["reasons"] for v in rig.kinds("veto"))


def test_a_stale_lock_is_taken_over(tmp_path):
    import os, time
    p = tmp_path / "e.lock"
    p.write_text("1")
    os.utime(p, (time.time() - 120, time.time() - 120))
    assert EntryLock(p, 1, stale_s=45).acquire()


def test_cannot_read_the_account_means_no_entry(tmp_path):
    rig = rig_with_lock(tmp_path, EntryLock(tmp_path / "e.lock", 1))
    def boom(symbol=None): raise ConnectionError("x")
    rig.broker.account_volume = boom
    rig.run(2, 5)
    assert rig.broker.positions() == []
    assert any(r.startswith("account_volume_unknown") for v in rig.kinds("veto") for r in v["reasons"])
