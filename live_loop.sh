#!/usr/bin/env bash
# 장중 시세를 정규장 동안 5분마다 가져와 'live' 브랜치에 올려요 (GitHub Actions의 live.yml이 실행해요).
# GitHub의 예약 실행(cron)은 바쁠 때 수십 분~한 시간씩 밀리거나 건너뛰어서, "5분마다 예약"으로는 5분 간격이 지켜지지 않아요.
# 그래서 예약은 30분마다 '이 반복 작업을 켜 두는' 용도로만 쓰고, 실제 5분 간격은 이 스크립트가 직접 맞춰요.
# 새 실행이 시작되면 이전 실행은 자동으로 취소돼요(live.yml의 concurrency), 그래서 늘 하나만 돌아요.
set -uo pipefail
cd "$(dirname "$0")"
END_HM=${END_HM:-1546}            # 15:46 (종가 확정 뒤 한 번 더 가져온 다음) 끝
MAX_SEC=${MAX_SEC:-20400}         # 한 번 실행은 최대 5시간 40분 (GitHub 작업 제한 6시간보다 짧게)
start=$(date +%s)
codes=$(python resolve_watchlist.py watchlist.txt)
push() {
  local d; d=$(mktemp -d)
  cp /tmp/live.json "$d/" && (cd "$d" && git init -q -b live && git add live.json &&
    git -c user.name=github-actions -c user.email=github-actions@users.noreply.github.com commit -qm "장중 시세 $(TZ=Asia/Seoul date '+%F %H:%M')" &&
    git push -qf "https://x-access-token:${GH_TOKEN}@github.com/${GITHUB_REPOSITORY}.git" live) || echo "올리기 실패 (다음 차례에 다시 해요)"
  rm -rf "$d"
}
while :; do
  hm=$(TZ=Asia/Seoul date +%H%M); dow=$(TZ=Asia/Seoul date +%u)
  [ "$dow" -gt 5 ] && { echo "주말이라 끝"; break; }
  [ "$((10#$hm))" -gt "$((10#$END_HM))" ] && { echo "장 마감, 끝"; break; }
  [ $(( $(date +%s) - start )) -gt "$MAX_SEC" ] && { echo "실행 시간 한도, 끝 (다음 예약 실행이 이어받아요)"; break; }
  if [ "$((10#$hm))" -ge 855 ]; then
    python fetch_live.py /tmp/live.json $codes; rc=$?
    if [ $rc -eq 3 ]; then echo "오늘은 휴장일 같아요, 끝"; push; break; fi
    [ $rc -eq 0 ] && push
  fi
  # 다음 5분 경계(xx:00, xx:05 …)까지 기다려요. 분 단위 가격이 쌓이도록 경계 20초 뒤에 가져와요.
  now=$(date +%s); sleep $(( 300 - now % 300 + 20 ))
done
