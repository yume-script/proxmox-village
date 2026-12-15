#!/usr/bin/env bash
# Proxmox Village - systemd 서비스 설치 (읽기 전용 앱을 부팅 시 자동 실행)
#
#   sudo bash scripts/install-service.sh
#
# 하는 일:
#   1) 이 저장소를 /opt/proxmox-village 로 복사(기존이면 덮어씀, apps.json/roster.json 은 보존)
#   2) systemd 유닛을 /etc/systemd/system/proxmox-village.service 로 설치
#   3) /etc/proxmox-village.env 가 없으면 예시에서 만들어 둠(편집 안내)
#   4) 서비스 enable + start
#
# 되돌리기:
#   sudo systemctl disable --now proxmox-village
#   sudo rm /etc/systemd/system/proxmox-village.service && sudo systemctl daemon-reload
set -euo pipefail

DEST="${PROXMOX_VILLAGE_DEST:-/opt/proxmox-village}"
UNIT="/etc/systemd/system/proxmox-village.service"
ENVFILE="/etc/proxmox-village.env"
SRC="$(cd "$(dirname "$0")/.." && pwd)"

if [ "$(id -u)" -ne 0 ]; then
  echo "root 권한이 필요합니다:  sudo bash scripts/install-service.sh" >&2
  exit 1
fi
if ! command -v python3 >/dev/null 2>&1; then
  echo "python3 가 필요합니다. 먼저 설치하세요." >&2
  exit 1
fi

echo "→ 소스:  $SRC"
echo "→ 설치:  $DEST"

mkdir -p "$DEST"
# 코드/아트만 복사하고, 사용자 설정(apps.json/roster.json)과 .git 은 건드리지 않는다.
if command -v rsync >/dev/null 2>&1; then
  rsync -a --delete \
    --exclude '.git' --exclude 'apps.json' --exclude 'roster.json' --exclude '__pycache__' \
    "$SRC"/ "$DEST"/
else
  cp -a "$SRC"/. "$DEST"/
  rm -rf "$DEST/.git" "$DEST/__pycache__"
fi

# 유닛 설치(설치 경로가 기본과 다르면 경로를 치환)
sed "s#/opt/proxmox-village#${DEST//\//\\/}#g" "$SRC/scripts/proxmox-village.service" > "$UNIT"
echo "→ 유닛:  $UNIT"

if [ ! -f "$ENVFILE" ]; then
  cp "$SRC/scripts/proxmox-village.env.example" "$ENVFILE"
  echo "→ 환경:  $ENVFILE (예시로 생성 — 열어서 SSH/PORT 등을 맞추세요)"
else
  echo "→ 환경:  $ENVFILE (이미 있어 그대로 둠)"
fi

systemctl daemon-reload
systemctl enable --now proxmox-village

echo
echo "완료. 상태 확인:"
echo "  systemctl status proxmox-village --no-pager"
echo "  journalctl -u proxmox-village -f"
echo
echo "설정을 바꾸면:  sudo nano $ENVFILE  후  sudo systemctl restart proxmox-village"
