#!/bin/bash
# 스텔 타임즈 (STELL TIMES) - Mac 원클릭 실행 스크립트
# Finder 에서 이 파일을 더블클릭하면 터미널이 열리며 앱이 시작됩니다.
cd "$(dirname "$0")" || exit 1

echo ""
echo "  ============================================"
echo "   스텔 타임즈 (STELL TIMES) - 시작 중..."
echo "  ============================================"
echo ""

PY=""
if command -v python3 >/dev/null 2>&1; then PY="python3"; fi
if [ -z "$PY" ]; then
  echo "  [!] Python 3 가 설치되어 있지 않아요."
  echo "      https://www.python.org/downloads/ 에서 macOS용 설치 파일을 받아 실행해 주세요."
  echo ""
  read -n 1 -s -r -p "  아무 키나 누르면 닫힙니다..."
  echo ""
  exit 1
fi

if [ ! -x ".venv/bin/python" ]; then
  echo "  [1/3] 처음 한 번만 필요한 준비 중 (가상환경 생성)..."
  "$PY" -m venv .venv
  if [ $? -ne 0 ]; then
    echo ""
    echo "  [!] 가상환경을 만들지 못했어요. Python 3.10 이상인지 확인해 주세요."
    read -n 1 -s -r -p "  아무 키나 누르면 닫힙니다..."
    exit 1
  fi
fi

echo "  [2/3] 필요한 부품 확인 중..."
if ! ".venv/bin/python" -c "import flask, requests, gunicorn" >/dev/null 2>&1; then
  ".venv/bin/python" -m pip install --upgrade pip >/dev/null 2>&1 || true
  ".venv/bin/python" -m pip install -r requirements.txt || {
    echo ""
    echo "  [!] 부품 설치에 실패했어요. 인터넷 연결을 확인해 주세요."
    read -n 1 -s -r -p "  아무 키나 누르면 닫힙니다..."
    exit 1
  }
fi

echo "  [3/3] 앱을 켜는 중... 잠시 뒤 브라우저가 저절로 열립니다."
echo "       (이 창을 닫거나 Ctrl+C 를 누르면 앱이 꺼집니다.)"
echo ""
export AUTO_OPEN=1
export PORT="${PORT:-5050}"
exec ".venv/bin/python" app.py
