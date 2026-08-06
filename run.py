"""개발용 실행 진입점:  python run.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from taskmate.app import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
