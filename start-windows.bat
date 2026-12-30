@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title STELL TIMES

echo.
echo  ============================================
echo   스텔 타임즈 (STELL TIMES) - 시작 중...
echo  ============================================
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

if exist ".venv\Scripts\python.exe" goto :deps
echo  [1/3] 처음 한 번만 필요한 준비 중 (가상환경 생성)...
%PY% -m venv .venv
if errorlevel 1 goto :venvfail

:deps
echo  [2/3] 필요한 부품 확인 중...
".venv\Scripts\python.exe" -c "import flask, requests, gunicorn" >nul 2>nul
if not errorlevel 1 goto :run
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul 2>nul
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto :pipfail

:run
echo  [3/3] 앱을 켜는 중... 잠시 뒤 브라우저가 저절로 열립니다.
echo       (이 창을 닫거나 Ctrl+C 를 누르면 앱이 꺼집니다.)
echo.
set "AUTO_OPEN=1"
if not defined PORT set "PORT=5050"
".venv\Scripts\python.exe" app.py
echo.
echo  앱이 꺼졌습니다.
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
