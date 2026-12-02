#!/usr/bin/env bash
# watchlist.txt 의 종목으로 site/ 폴더에 리포트 사이트를 만듭니다.
set -euo pipefail
cd "$(dirname "$0")"
codes=$(grep -v '^\s*#' watchlist.txt | sed 's/#.*//' | xargs)
rm -rf site && STANDALONE=1 python build_site.py site $codes
rm -rf site/_work
