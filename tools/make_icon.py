"""빌드 전 exe 용 .ico 를 생성한다. 아이콘 이미지 파일을 저장소에 두지 않기 위함."""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QGuiApplication  # noqa: E402

from taskmate.ui.icons import app_icon  # noqa: E402


def main() -> int:
    QGuiApplication([])
    target_dir = ROOT / "build_assets"
    target_dir.mkdir(exist_ok=True)
    target = target_dir / "taskmate.ico"

    icon = app_icon(256)
    # 여러 해상도를 담아야 작업표시줄·탐색기에서 흐려지지 않는다.
    images = [icon.pixmap(size, size).toImage() for size in (16, 32, 48, 64, 128, 256)]
    if not _write_ico(target, images):
        print("ICO 저장 실패", file=sys.stderr)
        return 1
    print(f"아이콘 생성: {target}")
    return 0


def _write_ico(target: Path, images) -> bool:
    """Qt 의 ICO 플러그인이 없을 수 있어 PNG 를 직접 ICO 컨테이너로 감싼다."""
    import struct
    from PySide6.QtCore import QBuffer, QByteArray

    blobs = []
    for image in images:
        buffer_data = QByteArray()
        buffer = QBuffer(buffer_data)
        buffer.open(QBuffer.WriteOnly)
        if not image.save(buffer, "PNG"):
            return False
        buffer.close()
        blobs.append((image.width(), bytes(buffer_data)))

    header = struct.pack("<HHH", 0, 1, len(blobs))
    offset = 6 + 16 * len(blobs)
    entries, payload = b"", b""
    for size, blob in blobs:
        entries += struct.pack(
            "<BBBBHHII", size if size < 256 else 0, size if size < 256 else 0,
            0, 0, 1, 32, len(blob), offset,
        )
        payload += blob
        offset += len(blob)
    target.write_bytes(header + entries + payload)
    return True


if __name__ == "__main__":
    raise SystemExit(main())
