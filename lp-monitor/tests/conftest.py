import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("LPMON_SCHEDULER", "0")
    from lpmon.db import DB
    return DB(tmp_path / "t.db")
