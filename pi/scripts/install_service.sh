#!/usr/bin/env bash
# PD-Dog Pi 앱 자동 시작 (systemd 서비스 pd-dog). 설명: docs/setup.md 2-5
#
#   bash pi/scripts/install_service.sh install     # 서비스 만들기 + 부팅 시 자동 시작 켜기 + 지금 시작
#   bash pi/scripts/install_service.sh uninstall   # 멈추고 서비스 지우기
#   bash pi/scripts/install_service.sh status      # 상태 + 최근 로그
#
# - 전원을 켜면 앱이 스스로 뜬다 (SSH 필요 없음). 오류로 죽으면 5초 뒤 다시 켠다 (5분에 10번까지).
# - 개발 스크립트(nav_approach·load_test·pose_viewer 등)는 카메라·시리얼을 같이 못 쓴다 → 먼저 `sudo systemctl stop pd-dog`.
# - 서비스 파일에는 비밀 값이 없다. .env는 레포 루트에서 앱이 읽는다 (커밋 금지 그대로).
set -euo pipefail

NAME=pd-dog
UNIT=/etc/systemd/system/$NAME.service
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
RUN_USER="${SUDO_USER:-$USER}"

conda_base() {
  if command -v conda >/dev/null 2>&1; then conda info --base; return; fi
  for d in "$HOME/miniforge3" "$HOME/miniconda3" "$HOME/anaconda3"; do
    [ -f "$d/etc/profile.d/conda.sh" ] && { echo "$d"; return; }
  done
  echo "conda를 찾지 못함 (docs/setup.md 2-2)" >&2
  exit 1
}

case "${1:-}" in
  install)
    base="$(conda_base)"
    [ -f "$REPO/.env" ] || echo "⚠ $REPO/.env 없음 — 앱이 시작하자마자 끝날 수 있음 (docs/setup.md)"
    sudo tee "$UNIT" >/dev/null <<EOF
[Unit]
Description=PD-Dog Pi app (python -m pi.main)
After=network-online.target
Wants=network-online.target
StartLimitIntervalSec=300
StartLimitBurst=10

[Service]
Type=simple
User=$RUN_USER
WorkingDirectory=$REPO
Environment=PYTHONUNBUFFERED=1
Environment=PD_DOG_CONDA_BASE=$base
# 부팅 직후 카메라·USB(MechDog)·와이파이가 잡힐 시간
ExecStartPre=/bin/sleep 10
ExecStart=/bin/bash $REPO/pi/scripts/run.sh
Restart=on-failure
RestartSec=5
# 앱은 SIGTERM을 받으면 이동 멈춤·명령 결과 기록·시리얼 닫기를 하고 끝난다 (pi/main.py)
KillSignal=SIGTERM
TimeoutStopSec=20

[Install]
WantedBy=multi-user.target
EOF
    sudo systemctl daemon-reload
    sudo systemctl enable --now "$NAME"
    echo "✓ $NAME 서비스 설치·시작 (사용자 $RUN_USER, 레포 $REPO, conda $base)"
    echo "  로그: journalctl -u $NAME -f    멈춤: sudo systemctl stop $NAME    부팅 시 끄기: sudo systemctl disable $NAME"
    ;;
  uninstall)
    sudo systemctl disable --now "$NAME" 2>/dev/null || true
    sudo rm -f "$UNIT"
    sudo systemctl daemon-reload
    echo "✓ $NAME 서비스 지움"
    ;;
  status)
    systemctl status "$NAME" --no-pager || true
    journalctl -u "$NAME" -n 30 --no-pager || true
    ;;
  *)
    echo "사용법: bash $0 install | uninstall | status" >&2
    exit 2
    ;;
esac
