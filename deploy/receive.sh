#!/bin/sh
# 윈도우가 올린 화면 자료(tar.gz)를 받아 푼다 (서버 공부 9블록, tools/push_server.py가 보냄)
# authorized_keys에서 올리기 전용 키는 이것만 실행하게 묶는다:
#   command="/home/study/quant-trader/deploy/receive.sh",no-port-forwarding,no-pty,no-agent-forwarding,no-X11-forwarding ssh-ed25519 AAAA... qt-push
# 풀 곳: ~/qt_data (QT_DATA), ~/qt_results (QT_RESULTS). 일반 파일·폴더만 받는다 (링크로 다른 파일을 가리키게 못 하게)
set -eu
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
head -c 300000000 | tar -xzf - -C "$tmp" --no-same-owner --no-same-permissions   # 300MB 넘으면 잘려서 실패
if [ -n "$(find "$tmp" ! -type f ! -type d)" ]; then
    echo "거부: 일반 파일이 아닌 항목" >&2
    exit 1
fi
for part in data results; do
    [ -d "$tmp/$part" ] || continue
    dest="$HOME/qt_$part"
    mkdir -p "$dest"
    cp -R "$tmp/$part/." "$dest/"
done
echo "받음 $(find "$tmp" -type f | wc -l)개"
