#!/usr/bin/env bash
# 릴스 스튜디오 실행 (웹 대시보드가 브라우저에 자동으로 열립니다)
# 사용: ./start.sh            → http://127.0.0.1:8765
#       ./start.sh --port 9000
cd "$(dirname "$0")"

if [ ! -d .venv ]; then
  echo "❌ 설치가 필요합니다. 먼저 ./setup.sh 를 실행하세요."
  exit 1
fi

exec .venv/bin/python -m reels ui "$@"
