import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from taskmate.core.db import Database          # noqa: E402
from taskmate.core.holidays import HolidayCalendar  # noqa: E402
from taskmate.core.repo import Repo            # noqa: E402
from taskmate.core.seed import seed_if_empty   # noqa: E402
from taskmate.core.settings import Settings    # noqa: E402


@pytest.fixture()
def db():
    database = Database(":memory:")
    seed_if_empty(database)
    yield database
    database.close()


@pytest.fixture()
def repo(db):
    return Repo(db)


@pytest.fixture()
def cal(db):
    return HolidayCalendar(db)


@pytest.fixture()
def settings(db):
    return Settings(db)
