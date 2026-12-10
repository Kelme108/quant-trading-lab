"""Account-wide entry gate for the real account (owner 2026-12-03: 'ao vivo so um contrato por vez por causa do saldo').

Each robot only sees positions with its own magic, so two real robots on the same contract could both hold 1 contract.
This gate makes an entry wait for a small lock file shared by the robots (taken around "check the account's open volume,
send, record the fill") and refuses it when the volume open on the symbol in the whole account (any magic) plus the new
order would exceed `max_contracts`. A lock older than `stale_s` is taken over (a crashed robot never blocks the others)."""
from __future__ import annotations

import os
import time
from pathlib import Path


class EntryLock:
    def __init__(self, path: str | Path, max_contracts: float, stale_s: float = 45.0, scope: str = "account") -> None:
        self.path, self.max_contracts, self.stale_s = Path(path), float(max_contracts), float(stale_s)
        self.scope = scope               # "account": every symbol and pending order counts; "symbol": only the order's symbol
        self._held = False

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                try:
                    if time.time() - self.path.stat().st_mtime <= self.stale_s:
                        return False
                    self.path.unlink()                    # stale: its owner is gone
                except OSError:
                    return False
                continue
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            self._held = True
            return True
        return False

    def release(self) -> None:
        if self._held:
            self._held = False
            try:
                self.path.unlink()
            except OSError:
                pass
