#!/usr/bin/env bash
# Pi에서 PD-Dog 앱 실행. 레포 루트 기준으로 동작한다.
# 직접 실행(SSH)과 자동 시작(systemd, pi/scripts/install_service.sh) 모두 이 파일을 쓴다.
set -euo pipefail
cd "$(dirname "$0")/../.."

if [ "${CONDA_DEFAULT_ENV:-}" != "pd-dog" ]; then
  # systemd에는 conda가 PATH에 없다 → PD_DOG_CONDA_BASE(서비스가 넣어 줌) → conda 명령 → ~/miniforge3 순으로 찾는다
  base="${PD_DOG_CONDA_BASE:-}"
  if [ -z "$base" ] && command -v conda >/dev/null 2>&1; then
    base="$(conda info --base)"
  fi
  base="${base:-$HOME/miniforge3}"
  # shellcheck disable=SC1091
  source "$base/etc/profile.d/conda.sh"
  conda activate pd-dog
fi

exec python -m pi.main "$@"
