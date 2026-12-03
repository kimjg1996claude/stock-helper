#!/usr/bin/env bash
# watchlist.txt 의 종목으로 site/ 폴더에 리포트 사이트를 만듭니다.
set -euo pipefail
cd "$(dirname "$0")"
codes=$(python resolve_watchlist.py watchlist.txt)
rm -rf site && STANDALONE=1 python build_site.py site $codes
rm -rf site/_work
cp screen.html site/screen.html
python screen_value.py site/data/screen.json || echo "경고: 저평가 종목 계산에 실패했어요 (리포트는 그대로 올라가요)"
