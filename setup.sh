#!/usr/bin/env bash
# 릴스 스튜디오 원클릭 설치 스크립트 (macOS / Linux)
# 사용: ./setup.sh
set -euo pipefail
cd "$(dirname "$0")"

PY="${PYTHON:-python3}"
if ! command -v "$PY" >/dev/null 2>&1; then
  echo "❌ python3를 찾을 수 없습니다. Python 3.10 이상을 먼저 설치하세요."
  exit 1
fi

echo "▶ 1/4 가상환경 생성 (.venv)"
[ -d .venv ] || "$PY" -m venv .venv

echo "▶ 2/4 의존성 설치"
.venv/bin/pip install --quiet --upgrade pip
.venv/bin/pip install --quiet -r requirements.txt

echo "▶ 3/4 Playwright Chromium 설치 (수집·Kling 자동화용)"
.venv/bin/python -m playwright install chromium

echo "▶ 4/4 환경 파일 준비"
if [ ! -f .env ]; then
  cp .env.example .env
  chmod 600 .env
  echo "   .env 생성됨 — API 키는 웹 UI의 '🔑 API 키 설정'에서 등록하세요."
else
  echo "   기존 .env 유지"
fi

echo ""
echo "✅ 설치 완료!  ./start.sh 로 실행하세요."
