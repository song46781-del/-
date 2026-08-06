"""전역 단축키. Windows 는 RegisterHotKey, 그 외 OS 는 앱 내 단축키로 낮춘다."""
from __future__ import annotations

import ctypes
import sys

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, Signal

WM_HOTKEY = 0x0312
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x0001, 0x0002, 0x0004, 0x0008, 0x4000

_VK = {
    "SPACE": 0x20, "ENTER": 0x0D, "RETURN": 0x0D, "TAB": 0x09, "ESC": 0x1B,
    "INSERT": 0x2D, "DELETE": 0x2E, "HOME": 0x24, "END": 0x23,
    "PGUP": 0x21, "PGDN": 0x22, "BACKSPACE": 0x08,
}
for _i in range(1, 13):
    _VK[f"F{_i}"] = 0x6F + _i
for _c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789":
    _VK[_c] = ord(_c)


def parse_sequence(sequence: str) -> tuple[int, int] | None:
    """'Ctrl+Shift+Space' → (수정자 비트, 가상키 코드)."""
    mods, vk = 0, None
    for part in (sequence or "").replace(" ", "").split("+"):
        upper = part.upper()
        if upper in ("CTRL", "CONTROL"):
            mods |= MOD_CONTROL
        elif upper == "SHIFT":
            mods |= MOD_SHIFT
        elif upper == "ALT":
            mods |= MOD_ALT
        elif upper in ("WIN", "META", "SUPER"):
            mods |= MOD_WIN
        elif upper in _VK:
            vk = _VK[upper]
    if vk is None:
        return None
    return mods | MOD_NOREPEAT, vk


class _Filter(QAbstractNativeEventFilter):
    def __init__(self, owner: "GlobalHotkey") -> None:
        super().__init__()
        self.owner = owner

    def nativeEventFilter(self, event_type, message):  # noqa: N802 (Qt 규약)
        if event_type in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            from ctypes import wintypes  # Windows 에서만 임포트 가능
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and msg.wParam == self.owner.hotkey_id:
                self.owner.activated.emit()
        return False, 0


class GlobalHotkey(QObject):
    """등록 실패해도 앱이 멈추지 않는다. 실패 사유를 `last_error` 로 알린다."""

    activated = Signal()
    hotkey_id = 0xA731

    def __init__(self, sequence: str, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.sequence = sequence
        self.registered = False
        self.last_error = ""
        self._filter: _Filter | None = None

    @property
    def supported(self) -> bool:
        return sys.platform.startswith("win")

    def register(self, app) -> bool:
        if not self.supported:
            self.last_error = "이 OS 에서는 전역 단축키를 지원하지 않습니다(앱 내 단축키만 동작)."
            return False
        parsed = parse_sequence(self.sequence)
        if parsed is None:
            self.last_error = f"단축키 형식을 이해할 수 없습니다: {self.sequence}"
            return False
        mods, vk = parsed
        if not ctypes.windll.user32.RegisterHotKey(None, self.hotkey_id, mods, vk):
            self.last_error = (f"'{self.sequence}' 단축키를 다른 프로그램이 사용 중입니다. "
                               "설정에서 다른 조합으로 바꿔 주세요.")
            return False
        self._filter = _Filter(self)
        app.installNativeEventFilter(self._filter)
        self.registered = True
        return True

    def unregister(self, app=None) -> None:
        if self.registered and self.supported:
            try:
                ctypes.windll.user32.UnregisterHotKey(None, self.hotkey_id)
            except Exception:
                pass
        if self._filter is not None and app is not None:
            app.removeNativeEventFilter(self._filter)
        self._filter = None
        self.registered = False
