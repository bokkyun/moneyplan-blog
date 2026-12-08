#!/usr/bin/env bash
# 글을 발행하는 한 줄 명령.
#   ./scripts/publish.sh "post: 삼성전자 분석"
# 빌드 → 검증 → 커밋 → 푸시까지 수행합니다. (Cloudflare Pages가 푸시를 감지해 배포)
set -euo pipefail
cd "$(dirname "$0")/.."

message="${1:-post: 새 분석 글}"

python3 build.py
python3 check.py

if git diff --quiet && git diff --cached --quiet && [ -z "$(git status --porcelain)" ]; then
  echo "변경 사항이 없습니다."
  exit 0
fi

git add -A
git commit -m "$message"
git push origin HEAD
