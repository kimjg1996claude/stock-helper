#!/usr/bin/env bash
# watchlist.txt 의 종목으로 site/ 폴더에 리포트 사이트를 만듭니다.
set -euo pipefail
cd "$(dirname "$0")"
codes=$(python resolve_watchlist.py watchlist.txt)
# 저평가 종목 계산을 먼저 해요. 동종업계 비교의 업종 중간값에도 이 결과를 써요.
rm -f screen.json
python screen_value.py screen.json || echo "경고: 저평가 종목 계산에 실패했어요 (리포트는 그대로 올라가요)"
rm -rf site && SCREEN=screen.json STANDALONE=1 python build_site.py site $codes
rm -rf site/_work
cp screen.html site/screen.html
cp compare.html site/compare.html
cp fx.html site/fx.html
cp rates.html site/rates.html
cp calendar.html site/calendar.html
python fetch_fx.py site/data/fx.json || echo "경고: 환율을 가져오지 못했어요 (리포트는 그대로 올라가요)"
python fetch_rates.py site/data/rates.json || echo "경고: 금리를 가져오지 못했어요 (리포트는 그대로 올라가요)"
python fetch_calendar.py site/data/list.json site/data/calendar.json || echo "경고: 실적·배당 일정을 만들지 못했어요 (리포트는 그대로 올라가요)"
cp markets.html site/markets.html
python fetch_markets.py site/data/markets.json || echo "경고: 시장지표를 가져오지 못했어요 (리포트는 그대로 올라가요)"
cp macro.html site/macro.html
python fetch_macro.py site/data/macro.json site/data/list.json || echo "경고: 거시 영향 자료를 가져오지 못했어요 (리포트는 그대로 올라가요)"
if [ -f screen.json ]; then mv screen.json site/data/screen.json; fi
cp futures.html site/futures.html
python fetch_futures.py site/data/futures.json site/data/list.json || echo "경고: 선물 수급 자료를 가져오지 못했어요 (리포트는 그대로 올라가요)"
cp stabfund.html site/stabfund.html
python fetch_stabfund.py site/data/stabfund.json || echo "경고: 증안펀드 자료를 가져오지 못했어요 (리포트는 그대로 올라가요)"
