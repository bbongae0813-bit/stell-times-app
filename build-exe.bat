@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title STELL TIMES - EXE BUILD

echo.
echo  ==================================================
echo   스텔 타임즈 (STELL TIMES) - 윈도우 실행 파일 빌드
echo  ==================================================
echo.

set "PY="
where py >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if not defined PY (
  where python >nul 2>nul
  if not errorlevel 1 set "PY=python"
)
if not defined PY (
  echo  [!] Python 3 가 설치되어 있지 않아요.
  echo      https://www.python.org/downloads/ 에서 설치할 때
  echo      "Add python.exe to PATH" 를 꼭 체크해 주세요.
  echo.
  pause
  exit /b 1
)

echo  [1/4] 빌드 전용 가상환경(.venv-build) 확인 중...
if not exist ".venv-build\Scripts\python.exe" (
  %PY% -m venv .venv-build
  if errorlevel 1 goto :venvfail
)

echo  [2/4] 빌드에 필요한 부품 설치 중... 처음 한 번은 몇 분 걸려요.
".venv-build\Scripts\python.exe" -m pip install --upgrade pip >nul 2>nul
".venv-build\Scripts\python.exe" -m pip install -r requirements-desktop.txt
if errorlevel 1 goto :pipfail

echo  [3/4] 소스 문법 확인 중...
".venv-build\Scripts\python.exe" -m py_compile app.py desktop_app.py
if errorlevel 1 goto :buildfail

echo  [4/4] PyInstaller 로 StellTimes.exe 만드는 중... 잠시만 기다려 주세요.
".venv-build\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onefile --noconsole --name "StellTimes" --icon "icons\app.ico" --add-data "index.html;." --add-data "manifest.json;." --add-data "sw.js;." --add-data "icons;icons" --collect-all webview --collect-all clr_loader --collect-all pythonnet --hidden-import clr --hidden-import webview.platforms.winforms --hidden-import webview.platforms.edgechromium desktop_app.py
if errorlevel 1 goto :buildfail

if not exist "dist\StellTimes.exe" goto :buildfail

echo.
echo  ==================================================
echo   완성!  dist\StellTimes.exe
echo.
echo   이 파일 하나만 바탕화면 등으로 복사해 더블클릭하면
echo   주소창 없는 "스텔 타임즈" 창이 열립니다.
echo   (창 제목과 작업 표시줄 이름은 "스텔 타임즈" 입니다.)
echo  ==================================================
echo.
pause
exit /b 0

:venvfail
echo.
echo  [!] 가상환경을 만들지 못했어요. Python 3.10 이상인지 확인해 주세요.
pause
exit /b 1

:pipfail
echo.
echo  [!] 부품 설치에 실패했어요. 인터넷 연결을 확인해 주세요.
pause
exit /b 1

:buildfail
echo.
echo  [!] 실행 파일 빌드에 실패했어요. 위에 남은 오류 메시지를 확인해 주세요.
pause
exit /b 1
