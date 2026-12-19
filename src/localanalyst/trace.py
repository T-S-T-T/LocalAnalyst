"""JSONL trace: one line per event, for failure analysis."""

import json
import time
from pathlib import Path


class Trace:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else None
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)

    def log(self, **fields) -> None:
        if not self.path:
            return
        record = {"ts": round(time.time(), 3), **fields}
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, default=str) + "\n")
