"""Windows 자동 실행 등록. 레지스트리 Run 키만 사용하고, 실패해도 앱은 계속 동작한다."""
from __future__ import annotations

import sys
from pathlib import Path

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "TaskMate"


def supported() -> bool:
    return sys.platform.startswith("win")


def command_line() -> str:
    """빌드된 exe 면 exe 자신을, 개발 실행이면 python -m 명령을 등록한다."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    entry = Path(__file__).resolve().parents[2] / "run.py"
    return f'"{sys.executable}" "{entry}"'


def is_enabled() -> bool:
    if not supported():
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, _ = winreg.QueryValueEx(key, VALUE_NAME)
            return bool(value)
    except OSError:
        return False


def set_enabled(enabled: bool) -> tuple[bool, str]:
    if not supported():
        return False, "이 OS 에서는 자동 실행 등록을 지원하지 않습니다."
    try:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            if enabled:
                winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, command_line())
                return True, "Windows 시작 시 자동 실행하도록 등록했습니다."
            try:
                winreg.DeleteValue(key, VALUE_NAME)
            except FileNotFoundError:
                pass
            return True, "자동 실행 등록을 해제했습니다."
    except OSError as exc:
        return False, f"레지스트리 접근 실패: {exc}"
