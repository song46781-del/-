@echo off
chcp 65001 > nul
REM ============================================================
REM  업무 요청 관리 - Windows 실행파일 빌드
REM  사용법: 이 파일을 더블클릭하거나 명령 프롬프트에서 실행
REM ============================================================
setlocal
cd /d "%~dp0"

echo [1/5] 가상환경 준비
if not exist ".venv" (
    py -3.12 -m venv .venv || python -m venv .venv || goto :fail
)
call .venv\Scripts\activate.bat || goto :fail

echo [2/5] 의존성 설치
python -m pip install --upgrade pip --quiet
python -m pip install -r requirements-dev.txt --quiet || goto :fail

echo [3/5] 테스트 실행
python -m pytest tests -q || goto :fail

echo [4/5] 아이콘 생성
python tools\make_icon.py || goto :fail

echo [5/5] 실행파일 빌드
rmdir /s /q build 2>nul
rmdir /s /q dist 2>nul
python -m PyInstaller taskmate.spec --noconfirm || goto :fail

echo.
echo ===========================================================
echo  빌드 완료:  dist\업무요청관리\업무요청관리.exe
echo  이 폴더 전체를 원하는 위치로 복사해 사용하세요.
echo ===========================================================
pause
exit /b 0

:fail
echo.
echo *** 빌드 실패 - 위 메시지를 확인하세요 ***
pause
exit /b 1
