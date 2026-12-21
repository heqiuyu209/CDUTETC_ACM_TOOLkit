#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
usage() {
    echo "用法: sh deploy/start.sh [port 18080 | ip 192.0.2.20 80]" >&2
    exit 2
}
case "$#" in
    0) ;;
    2) [ "$1" = port ] || usage
       export BOARD_BIND=0.0.0.0 BOARD_PORT="$2" ;;
    3) [ "$1" = ip ] || usage
       printf '%s\n' "$2" | awk -F. 'NF != 4 || $0 == "0.0.0.0" {exit 1}
            {for (i=1;i<=4;i++) if ($i !~ /^(0|[1-9][0-9]?[0-9]?)$/ || $i>255) exit 1}
            END {if (NR != 1) exit 1}' || usage
       export BOARD_BIND="$2" BOARD_PORT="$3" ;;
    *) usage ;;
esac
if [ "$#" != 0 ]; then
    case "$BOARD_PORT" in ''|0*|*[!0-9]*) usage ;; esac
    [ "$BOARD_PORT" -le 65535 ] || usage
    echo "本次外榜监听 $BOARD_BIND:$BOARD_PORT，重建时请沿用相同参数"
fi
command -v docker >/dev/null || { echo "请安装 Docker 与 Compose v2" >&2; exit 1; }
docker compose version
docker info >/dev/null
test -s config.json || { echo "请先用 tools/config.html 生成 config.json" >&2; exit 1; }
docker compose config --quiet
docker compose run --rm --no-deps sync python3 sync.py --config config.json --check
docker compose up -d --force-recreate --wait --wait-timeout 180 sync nginx
docker compose ps
docker compose port nginx 80
