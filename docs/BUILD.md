# Windows 실행파일(.exe) 만들기

## 0. 한 줄 요약

| 하고 싶은 것 | 더블클릭할 파일 | 걸리는 시간 |
|---|---|---|
| **일단 실행해 보기** | `run_app.bat` | 첫 실행 2~3분, 이후 즉시 |
| **exe 만들기** | `build_windows.bat` | 5~10분 |

`build_windows.bat` 의 결과물은 `dist\업무요청관리\업무요청관리.exe` 이다.

> **배치 파일에 한글을 넣지 말 것.**
> cmd.exe 는 `.bat` 을 시스템 코드 페이지(한국어 Windows 는 CP949)로 읽는다.
> UTF-8 로 저장된 한글이 깨지면서 명령어 자체가 부서져 실행이 실패한다.
> 그래서 두 배치 파일은 **ASCII 전용**으로 작성했고,
> `.gitattributes` 로 CRLF 줄바꿈을 강제한다(LF 만 있으면 `goto` 가 깨진다).

---

## 1. 준비물

| 항목 | 버전 | 확인 방법 |
|---|---|---|
| Windows | 10 / 11 (64bit) | — |
| Python | 3.12 권장 (3.11 이상 동작) | `py -3.12 --version` |

Python 설치 시 **"Add python.exe to PATH"** 를 반드시 체크한다.
설치 파일은 python.org › Downloads › Windows installer (64-bit).

## 2. 자동 빌드 (권장)

```
build_windows.bat
```

이 스크립트가 순서대로 수행하는 일:

1. `.venv` 가상환경 생성
2. `requirements-dev.txt` 설치 (PySide6, pytest, pyinstaller)
3. **테스트 실행** — 실패해도 경고만 남기고 빌드는 계속한다.
   혼자 쓰는 도구라 테스트 하나 때문에 실행 파일을 못 얻는 쪽이 더 손해다.
   대신 실패 내역이 화면에 그대로 남으므로 확인 후 조치한다
4. `tools\make_icon.py` 로 exe 아이콘(.ico) 생성
5. `pyinstaller taskmate.spec` 실행

가상환경을 `activate` 하지 않고 `.venv\Scripts\python.exe` 를 직접 부른다.
PowerShell 실행 정책(ExecutionPolicy)이 `activate.ps1` 을 막는 환경에서도 그대로 동작한다.

결과물: `dist\업무요청관리\` 폴더 전체.
이 폴더를 통째로 원하는 위치(예: `D:\업무요청관리\`)로 복사한 뒤
`업무요청관리.exe` 의 바로가기를 바탕화면에 만들면 된다.

## 3. 수동 빌드

```bat
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
python tools\make_icon.py
pyinstaller taskmate.spec --noconfirm
```

## 4. onefile(단일 exe)로 만들고 싶다면

`taskmate.spec` 의 `EXE(...)` 호출을 아래처럼 바꾸고 `COLLECT` 블록을 지운다.

```python
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name="업무요청관리", console=False, upx=False,
    icon=str(ICON) if ICON.exists() else None,
)
```

단일 파일은 배포가 편하지만 **실행할 때마다 임시 폴더에 압축을 풀어 시작이 3~10초 느리고,
백신이 오탐할 확률이 높다.** 매일 켜 두는 프로그램이므로 기본값은 onedir 로 두었다.

## 5. 데이터 파일 위치

exe 를 어디에 두든 데이터는 실행 파일 폴더가 아니라 사용자 프로필에 저장된다.

```
%APPDATA%\TaskMate\
├─ taskmate.db          ← 업무 데이터 (SQLite)
├─ taskmate.log         ← 오류 기록
└─ backups\             ← 자동 백업 (최근 30개)
```

탐색기 주소창에 `%APPDATA%\TaskMate` 를 붙여넣으면 바로 열린다.
프로그램을 새 PC 로 옮길 때는 이 폴더만 복사하면 된다.

> 다른 위치를 쓰고 싶으면 환경변수 `TASKMATE_HOME` 을 지정한다.
> 예: USB 에 넣어 다니려면 `TASKMATE_HOME=E:\TaskMateData`

## 6. 자동 실행 등록

설정 › 일반 › **"Windows 시작 시 자동 실행"** 체크.
`HKCU\Software\Microsoft\Windows\CurrentVersion\Run` 에 등록되며,
관리자 권한이 필요 없다. 체크를 풀면 등록이 지워진다.

## 7. 자주 겪는 문제

| 증상 | 원인·해결 |
|---|---|
| `py` 명령을 찾을 수 없음 | Python 설치 시 PATH 체크 누락. `python` 으로 바꿔 실행하거나 재설치 |
| PowerShell 에서 `cd /d` 가 안 먹음 | `/d` 는 cmd 전용. PowerShell 에서는 `cd "경로"` 만 쓴다 |
| PowerShell 에서 `build_windows.bat` 을 못 찾음 | 현재 폴더의 파일은 `.\build_windows.bat` 처럼 `.\` 를 붙여야 한다 |
| 배치 파일 실행 시 `'??????'은(는) 내부 또는 외부 명령…` | 배치 파일 안의 한글이 깨진 것. ASCII 전용으로 작성한 최신 버전을 받는다 |
| 백신이 exe 를 삭제 | PyInstaller 산출물의 흔한 오탐. 예외 폴더로 등록하거나 onedir 사용 |
| exe 실행 시 아무 반응 없음 | `%APPDATA%\TaskMate\taskmate.log` 확인. 대개 DB 폴더 권한 문제 |
| `Ctrl+Shift+Space` 가 안 먹음 | 다른 프로그램(입력기·캡처도구)이 선점. 설정 › 일반에서 단축키 변경 |
| 트레이 아이콘이 안 보임 | 작업표시줄 › 숨겨진 아이콘 표시 › 항상 표시로 변경 |
| 글자가 깨져 보임 | 맑은 고딕이 없는 PC. 설정 없이도 Noto Sans KR 로 대체된다 |

## 8. 빌드 크기 줄이기

`taskmate.spec` 의 `EXCLUDES` 목록에 이미 QtWebEngine·QtQuick 등을 제외해 두었다.
표준 빌드는 약 **60~90MB**(onedir 폴더 기준)이다. UPX 는 백신 오탐을 늘려 껐다.
