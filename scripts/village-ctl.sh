#!/usr/bin/env bash
# village-ctl.sh — 호스트에서 마을의 SSH 키에 묶여 도는 '제한된 명령 래퍼'(참조본).
#
# 마을(server.py)은 이 스크립트에 두 가지만 보냅니다:
#   top                      → 부하 측정(기존 동작, 그대로 유지하세요)
#   ctl <action> <service>   → 자율 운영이 결정한 '짐꾼' 작업 제어(이 파일이 추가하는 부분)
#
# 설치(호스트에서):
#   1) 이 파일을 호스트에 두고 실행권한 부여:  chmod +x /usr/local/bin/village-ctl.sh
#   2) 마을이 쓰는 SSH 공개키를 authorized_keys 에 '명령 고정'으로 묶습니다 — 이 키로는
#      오직 이 래퍼만 실행되고, 임의 셸은 못 엽니다:
#        command="/usr/local/bin/village-ctl.sh",no-pty,no-port-forwarding ssh-ed25519 AAAA... village
#   3) 아래 ALLOW 목록에 '늦춰도 되는 짐꾼 서비스'만 적습니다. 목록에 없는 서비스는 거부됩니다.
#
# 안전: 재생·열람(시청/독서) 서비스는 절대 ALLOW 에 넣지 마세요. 마을도 목록 밖 대상은
# 보내지 않지만, 최종 방어선은 이 래퍼입니다. 비밀값은 여기 두지 않습니다(서비스 이름뿐).

set -euo pipefail

# ── 늦추거나 멈춰도 되는 서비스만(호스트 관리자가 직접 적는다). 예시일 뿐 — 당신 환경에 맞게. ──
ALLOW=(
  "importer.service"    # 예시) 자료 운반/가져오기 같은 '짐꾼' 작업
  "uploader.service"    # 예시) 클라우드 업로드 같은 '짐꾼' 작업
)

# throttle 시 적용할 값(코어 점유를 좁힘). unthrottle 은 되돌림.
THROTTLE_WEIGHT=20     # CPUWeight (기본 100) — 낮을수록 양보
THROTTLE_QUOTA="30%"   # CPUQuota — 최대 점유 상한

# 기존 top 수집 명령(당신 호스트의 것). 이 래퍼로 top 을 함께 처리하려면 경로를 맞추세요.
TOP_IMPL="${VILLAGE_TOP_IMPL:-}"   # 예: /usr/local/bin/village-top.sh

cmd="${SSH_ORIGINAL_COMMAND:-${*:-}}"
read -r -a argv <<<"$cmd"
verb="${argv[0]:-}"

_allowed() { local s; for s in "${ALLOW[@]}"; do [[ "$s" == "$1" ]] && return 0; done; return 1; }

case "$verb" in
  top)
    if [[ -n "$TOP_IMPL" && -x "$TOP_IMPL" ]]; then exec "$TOP_IMPL"; fi
    # 기존 구현이 따로 있으면 여기서 그걸 부르세요. 없으면 실패를 알립니다.
    echo "top 구현이 연결되지 않음 (VILLAGE_TOP_IMPL 를 기존 top 스크립트로)" >&2
    exit 2
    ;;
  ctl)
    action="${argv[1]:-}"; svc="${argv[2]:-}"
    [[ -n "$action" && -n "$svc" ]] || { echo "용법: ctl <throttle|unthrottle|stop|start> <service>" >&2; exit 64; }
    _allowed "$svc" || { echo "허용되지 않은 대상: $svc" >&2; exit 77; }
    case "$action" in
      throttle)   systemctl set-property --runtime "$svc" "CPUWeight=${THROTTLE_WEIGHT}" "CPUQuota=${THROTTLE_QUOTA}"; echo "throttled $svc" ;;
      unthrottle) systemctl set-property --runtime "$svc" "CPUWeight=100" "CPUQuota=";                                 echo "unthrottled $svc" ;;
      stop)       systemctl stop "$svc";  echo "stopped $svc" ;;
      start)      systemctl start "$svc"; echo "started $svc" ;;
      *)          echo "모르는 action: $action" >&2; exit 64 ;;
    esac
    ;;
  *)
    echo "허용되지 않은 명령" >&2
    exit 1
    ;;
esac
