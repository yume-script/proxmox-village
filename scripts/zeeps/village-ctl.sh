#!/bin/bash
# 집스마을 호스트(zeeps) 제어 - 봇(CT102 etc)이 SSH로 부르는 유일한 입구.
# authorized_keys에 command="/usr/local/sbin/village-ctl.sh" 로 고정해서, 봇 키로는 아래 것들 말고 아무것도 못 한다.
#   probe      : 부하 측정값 출력 (/proc/stat 두 번, meminfo, PSI, rclone 마운트 서비스의 cgroup 압박) - 읽기만
#                "playing N" : CT105 village-playback 이 잰 재생 수 (60초 넘게 안 바뀌었으면 안 냄 = 모름)
#                "throttle_ms N" : 부팅 뒤 CPU 가 열 때문에 느려진 누적 시간
#                "play_<서비스>" : 재생 서비스가 CPU 를 기다린 비율
#   top        : 호스트 전체에서 CPU를 쓰는 곳 - 게스트(CT/VM)별 합계와 상위 프로세스 (1초 측정, 읽기만)
#                프로세스는 이름(comm)만 낸다 - 명령줄에는 토큰·비밀번호가 들어 있을 수 있어서.
#                출력: "cores N" / "guest <종류>:<번호>:<이름> <CPU%>" / "proc <종류>:<번호>:<이름> <프로세스 이름> <CPU%>"
#                (CPU%는 코어 1개를 꽉 채우면 100, 종류는 ct·vm·host)
#   stage N    : 결계 경보 단계(0~5) 기록 + 방역관(ClamAV) 조절, 바뀐 것만 한 줄씩 출력
#   status     : 지금 단계와 방역관 상태, 배경 작업 cgroup 값
#   run-logclean : 크론 주민 "살림꾼"의 [수동 실행] - 호스트 crontab 과 같은 작업을 임시 유닛으로 한 번 (인자 없음)
#   run-albumzip : 주민 "앨범 포장꾼"의 [수동 실행] - 낱장 앨범을 zip 으로 묶어 드라이브에
#   run-albumzip N B64 : 그중 앨범 하나만 (G.A.S통신의 "다운로드 완료" 보고가 오면 마을이 부름)
#   expire     : 타이머(village-expire.timer, 5분마다)가 부름 - 단계 파일이 15분 넘게 그대로면(마을이 멈춤) 배경 작업 제한을 푼다
# 배경 작업(BG_UNITS·BG_DOCKER, CT BG_CT 안) — 호스트가 cgroup v2 파일을 직접 쓴다:
#   1단계 이상 : cpu.weight 20 (재생·웹 응답에 CPU 양보)   3단계 : cpu.max 1코어   4단계 이상 : cpu.max 반 코어
#   단계 숫자를 CT 안 /run/village/stage 에도 쓴다 → tgup 은 4단계 이상이면 새 올리기를 안 시작, 폐지줍기 cron 은 5단계에서만 건너뜀(3·4단계에도 돈다 - 사용자 결정 2026-12-22)
#   5단계(메모리 비상) : tgup 멈춤(systemctl stop), 폐지줍기와 자식 크롬 종료. 5 미만이 되면 멈췄던 tgup 을 다시 켠다.
# 방역관 조절 (가이드 5.1/7.3):
#   0단계      : CPUQuota 60% (드롭인 기본값)
#   1단계 이상 : 방역관 CPUQuota 25%, CPUWeight 5 (런타임 - 재부팅/0단계면 원래대로)
#   2단계 이상 : 돌고 있는 정기 스캔(risk/deep) 중단 - 다음 타이머 때 게이트(village-gate.sh)가 단계를 보고 다시 판단
#   malware-watch(실시간 탐지)는 멈추지 않는다 (게이트가 3단계 이상에서만 건너뜀).
# 업로드(village-mover, 스테이징 -> 드라이브) 속도 (돌고 있을 때, 그 rclone copy의 rc 127.0.0.1:MOVER_RC_PORT로):
#   0~1단계    : 원래 시간표 (staging.conf BWLIMIT, 기본 08~01시 5M · 01~08시 제한 없음)
#   2~3단계    : MOVER_SLOW (기본 2M)      4단계 이상 : MOVER_SLOWER (기본 512k)
#   바뀌었거나 새로 돌기 시작한 업로드에만 걸고, 바뀐 것만 "mover <속도|schedule>"로 출력한다.
set -u
CMD=${SSH_ORIGINAL_COMMAND:-${*:-}}
DIR=/run/village
SCANS="clamav-risk-scan.service clamav-deep-scan.service"
SLOW="clamav-risk-scan.service clamav-deep-scan.service clamav-freshclam-local.service malware-feed-update.service"
# 압박을 내보낼 rclone 마운트 서비스 (봇이 재생 중일 때만 서비스 지수에 넣는다)
RCLONE_UNITS="gds2.service rclone-zeeps-member.service"
BWLIMIT="08:00,5M 01:00,off"
MOVER_RC_PORT=5277
MOVER_SLOW=2M
MOVER_SLOWER=512k
# 배경 작업(경보 2단계부터 CPU 양보, 3단계 1코어, 4단계 반 코어) — CT 안 서비스·도커 컨테이너 이름.
# 재생(Plex·YM 플레이어)·웹 응답은 넣지 않는다. BookOasis 본체는 멈추지 않는다(사용자 결정 2026-12-22).
BG_CT=105
BG_UNITS="tgup.service bookoasis_assistant.service"
BG_DOCKER="flaskfarm"
PLAY_UNITS="plexmediaserver.service ym_player.service"   # probe 로 CPU 대기만 읽는다 (늦추지 않음)
TGUP_UNIT=tgup.service          # 5단계(메모리 비상)에서 멈춘다(systemctl stop), 4단계는 tgup 이 스스로 새 작업을 안 시작
NAVER_PAT="[p]ython naverpaper[.]py"   # (대괄호: 이 패턴을 넘기는 셸 자신은 안 걸리게) 5단계에서 이 프로세스와 자식(크롬)을 끈다
[ -r /etc/village/staging.conf ] && . /etc/village/staging.conf
[ -r /etc/village/ctl.conf ] && . /etc/village/ctl.conf     # RCLONE_UNITS / MOVER_* 를 바꿀 때
mkdir -p "$DIR"

probe() {
  head -1 /proc/stat; sleep 1; head -1 /proc/stat
  grep -E '^(MemTotal|MemAvailable|SwapTotal|SwapFree):' /proc/meminfo
  for r in cpu io memory; do printf 'psi_%s ' "$r"; head -1 /proc/pressure/$r 2>/dev/null || echo; done
  # 부팅 뒤 CPU 가 열 때문에 느려진 누적 시간(ms). 없는 장비면 줄을 안 냄 = 모름
  local th; th=$(cat /sys/devices/system/cpu/cpu0/thermal_throttle/package_throttle_total_time_ms 2>/dev/null)
  [[ "$th" =~ ^[0-9]+$ ]] && echo "throttle_ms $th"
  printf 'psi_memory_full '; sed -n 2p /proc/pressure/memory 2>/dev/null || echo
  local u cg d
  for u in $RCLONE_UNITS; do
    cg=$(systemctl show -p ControlGroup --value "$u" 2>/dev/null); d=/sys/fs/cgroup/system.slice/$u
    [ -n "$cg" ] && [ "$cg" != / ] && [ -r "/sys/fs/cgroup$cg/cpu.pressure" ] && d=/sys/fs/cgroup$cg
    printf 'svc_%s ' "$u"; head -1 "$d/cpu.pressure" 2>/dev/null || echo
    printf 'svcio_%s ' "$u"; head -1 "$d/io.pressure" 2>/dev/null || echo
  done
  for u in $PLAY_UNITS; do
    d=/sys/fs/cgroup/lxc/$BG_CT/ns/system.slice/$u/cpu.pressure
    [ -r "$d" ] && { printf 'play_%s ' "$u"; head -1 "$d"; }
  done
  local pid f n
  pid=$(lxc-info -n "$BG_CT" -p -H 2>/dev/null); f=/proc/${pid:-0}/root/run/village/playing
  if [ -f "$f" ] && [ $(( $(date +%s) - $(stat -c %Y "$f") )) -lt 60 ]; then
    n=$(head -c 8 "$f"); [[ "$n" =~ ^[0-9]+$ ]] && echo "playing $n"
  fi
  return 0
}

tt_now() {   # 시간표("08:00,5M 01:00,off") -> 지금 시각의 속도 (한 값이면 그대로)
  local e t r m now best="" bt=-1 last="" lt=-1
  now=$(( 10#$(date +%H) * 60 + 10#$(date +%M) ))
  for e in $1; do
    case "$e" in *,*) ;; *) echo "$e"; return ;; esac
    t=${e%%,*}; r=${e#*,}; m=$(( 10#${t%%:*} * 60 + 10#${t#*:} ))
    if [ "$m" -le "$now" ] && [ "$m" -gt "$bt" ]; then bt=$m; best=$r; fi
    if [ "$m" -gt "$lt" ]; then lt=$m; last=$r; fi
  done
  echo "${best:-$last}"
}

mover() {   # 단계 -> 돌고 있는 village-mover 업로드 속도
  local n=$1 want pid prev rate
  if [ "$n" -ge 4 ]; then want=$MOVER_SLOWER; elif [ "$n" -ge 2 ]; then want=$MOVER_SLOW; else want=schedule; fi
  pid=$(pgrep -f "rclone copy .*--rc-addr=127.0.0.1:$MOVER_RC_PORT" | head -1)
  [ -n "$pid" ] || { rm -f "$DIR/mover"; return; }
  prev=$(cat "$DIR/mover" 2>/dev/null)
  [ "$prev" = "$pid $want" ] && return
  # 새로 돈 업로드인데 시간표대로면 할 일 없음 (그 rclone이 원래 시간표로 돈다)
  if [ "$want" = schedule ] && [ "${prev%% *}" != "$pid" ]; then echo "$pid $want" > "$DIR/mover"; return; fi
  rate=$want; [ "$want" = schedule ] && rate=$(tt_now "$BWLIMIT")
  if curl -s -m 5 -o /dev/null -w '%{http_code}' -X POST "http://127.0.0.1:$MOVER_RC_PORT/core/bwlimit" \
       -H 'Content-Type: application/json' --data "{\"rate\":\"$rate\"}" | grep -q 200; then
    echo "$pid $want" > "$DIR/mover"; echo "mover $want"
  fi
}

snap() {   # pid utime+stime 이름 (사라진 프로세스는 건너뜀)
  local f line
  for f in /proc/[0-9]*/stat; do
    read -r line < "$f" 2>/dev/null || continue
    echo "$line"
  done | awk '{ if (!match($0, /\(.*\)/)) next; c = substr($0, RSTART + 1, RLENGTH - 2); gsub(/[^A-Za-z0-9_.:+@-]/, "_", c)
                rest = substr($0, RSTART + RLENGTH + 1); split(rest, f, " "); print $1, f[12] + f[13], c }'
}

guest_of() {   # pid -> ct:번호:이름 / vm:번호:이름 / host:-:호스트이름 (cgroup으로 가린다)
  local cg id name
  cg=$(head -1 "/proc/$1/cgroup" 2>/dev/null)
  if [[ $cg =~ /lxc/([0-9]+) ]]; then
    id=${BASH_REMATCH[1]}; name=$(sed -n 's/^hostname: *//p' "/etc/pve/lxc/$id.conf" 2>/dev/null | head -1); echo "ct:$id:${name:-ct$id}"
  elif [[ $cg =~ /qemu.slice/([0-9]+)\.scope ]]; then
    id=${BASH_REMATCH[1]}; name=$(sed -n 's/^name: *//p' "/etc/pve/qemu-server/$id.conf" 2>/dev/null | head -1); echo "vm:$id:${name:-vm$id}"
  else
    echo "host:-:$(hostname -s)"
  fi
}

top_cpu() {
  local a b hz pid pct
  hz=$(getconf CLK_TCK); a=$(snap); sleep 1; b=$(snap)
  echo "cores $(nproc)"
  # 1초 동안 쓴 틱이 많은 순 (상위 60개만 게스트를 가린다)
  awk -v hz="$hz" 'NR == FNR { t[$1] = $2; next } ($1 in t) { d = $2 - t[$1]; if (d > 0) printf "%s %.1f %s\n", $1, d * 100 / hz, $3 }' \
      <(echo "$a") <(echo "$b") | sort -k2 -nr | head -60 | while read -r pid pct name; do
    echo "$(guest_of "$pid") $name $pct"
  done | awk '{ g[$1] += $3; print "proc", $0 } END { for (k in g) printf "guest %s %.1f\n", k, g[k] }' | sort -k1,1 -k4nr
}

quota_for() { if [ "$1" -ge 1 ]; then echo "25% 5"; else echo "60% 10"; fi; }

bg_dirs() {   # 배경 작업의 cgroup 폴더들 (지금 있는 것만)
  local base=/sys/fs/cgroup/lxc/$BG_CT/ns/system.slice u name id
  for u in $BG_UNITS; do [ -d "$base/$u" ] && echo "$base/$u"; done
  for name in $BG_DOCKER; do
    id=$(pct exec "$BG_CT" -- docker inspect -f '{{.Id}}' "$name" 2>/dev/null) || continue
    [ -d "$base/docker-$id.scope" ] && echo "$base/docker-$id.scope"
  done
}
bg() {   # 단계 -> 배경 작업 CPU 가중치·상한 (매번 맞춰 둔다: 서비스가 다시 뜨면 cgroup 이 새로 생기므로)
  local n=$1 w m d
  if [ "$n" -ge 1 ]; then w=20; else w=100; fi
  if [ "$n" -ge 4 ]; then m="50000 100000"; elif [ "$n" -ge 3 ]; then m="100000 100000"; else m="max 100000"; fi
  for d in $(bg_dirs); do
    [ "$(cat "$d/cpu.weight" 2>/dev/null)" = "$w" ] || { echo "$w" > "$d/cpu.weight" && echo "bg ${d##*/} weight=$w"; }
    [ "$(cat "$d/cpu.max" 2>/dev/null)" = "$m" ] || { echo "$m" > "$d/cpu.max" && echo "bg ${d##*/} max=$m"; }
  done
}
tgup_hold() {   # 1=멈춤(systemctl stop, 메모리를 돌려받음) 0=다시 켬 — 마을이 멈춘 것만 다시 켠다(표시 파일)
  # (cgroup.freeze 는 rclone 마운트를 읽던 프로세스가 FUSE 대기에 걸려 얼지 않고, 메모리도 안 돌려줘서 쓰지 않는다)
  if [ "$1" = 1 ]; then
    [ -f "$DIR/tgup.stopped" ] && return 0
    pct exec "$BG_CT" -- systemctl is-active -q "$TGUP_UNIT" || return 0
    pct exec "$BG_CT" -- systemctl stop "$TGUP_UNIT" && touch "$DIR/tgup.stopped" && echo "tgup stopped" && logger -t village "결계 5단계 - tgup 멈춤"
  else
    [ -f "$DIR/tgup.stopped" ] || return 0
    pct exec "$BG_CT" -- systemctl start "$TGUP_UNIT" && rm -f "$DIR/tgup.stopped" && echo "tgup started" && logger -t village "결계 - tgup 다시 켬"
  fi
}
kill_naver() {   # 폐지줍기와 그 자식(크롬)을 끈다
  pct exec "$BG_CT" -- bash -c '
    kids() { local p; for p in $(pgrep -P "$1"); do kids "$p"; echo "$p"; done; }
    for p in $(pgrep -f "$1"); do all="$(kids "$p") $p"; kill -TERM $all 2>/dev/null; sleep 3; kill -KILL $all 2>/dev/null; echo "naverpaper killed $p"; done
  ' _ "$NAVER_PAT" | while read -r l; do echo "$l"; logger -t village "결계 5단계 - $l"; done
}
mirror() {   # 단계 숫자를 CT 안 /run/village/stage 에도 (tgup·폐지줍기 cron 이 읽음)
  pct exec "$BG_CT" -- sh -c "mkdir -p /run/village && echo $1 > /run/village/stage.tmp && mv -f /run/village/stage.tmp /run/village/stage" 2>/dev/null
}
stage() {
  local n=$1
  echo "$n" > "$DIR/stage.tmp" && mv -f "$DIR/stage.tmp" "$DIR/stage"
  local want; want=$(quota_for "$n")
  if [ "$(cat "$DIR/clam.quota" 2>/dev/null)" != "$want" ]; then
    set -- $want
    for u in $SLOW; do
      systemctl cat "$u" >/dev/null 2>&1 || continue
      systemctl set-property --runtime "$u" CPUQuota="$1" CPUWeight="$2" >/dev/null 2>&1 && echo "quota $u $1"
    done
    echo "$want" > "$DIR/clam.quota"
  fi
  mover "$n"
  bg "$n"
  mirror "$n"
  if [ "$n" -ge 5 ]; then tgup_hold 1; kill_naver; else tgup_hold 0; fi
  if [ "$n" -ge 2 ]; then
    for u in $SCANS; do
      # 검사는 oneshot 이라 도는 동안 상태가 active 가 아니라 activating 이다
      if [[ "$(systemctl is-active "$u")" =~ ^(active|activating)$ ]]; then
        systemctl stop "$u" && echo "stopped $u" && logger -t village "결계 경보 ${n}단계 - $u 중단"
      fi
    done
  fi
}

case "$CMD" in
  probe) probe ;;
  expire)   # 타이머가 5분마다: 마을이 15분 넘게 단계를 안 보내면(멈춤) 배경 작업 제한을 모두 푼다
    age=$(( $(date +%s) - $(stat -c %Y "$DIR/stage" 2>/dev/null || echo 0) ))
    if [ "$age" -gt 900 ]; then bg 0; tgup_hold 0; mirror 0; fi ;;
  top) top_cpu ;;
  run-logclean)   # 이미 돌고 있으면 systemd-run 이 "already ..." 로 실패한다
    systemd-run --quiet --collect --unit=village-manual-logclean --setenv=HOME=/root --setenv=PATH=/usr/bin:/bin \
      /usr/local/bin/village-cron "살림꾼" '/usr/local/bin/village-housekeeper logs swap' ;;
  run-albumzip)   # 낱장 앨범을 zip 으로 묶어 드라이브에 (village-album-zip). 재생·웹에 양보하도록 낮은 순위로
    systemd-run --quiet --collect --unit=village-manual-albumzip --nice=10 -p CPUWeight=20 -p IOWeight=20 -p MemoryMax=1500M \
      --setenv=HOME=/root --setenv=PATH=/usr/bin:/bin --setenv=LANG=C.UTF-8 --setenv=VILLAGE_SAY=/usr/local/bin/village-album-zip-say \
      /usr/local/bin/village-cron "앨범 포장꾼" /usr/local/bin/village-album-zip ;;
  "run-albumzip "*)   # 앨범 하나만: "<장수> <base64url(분류/앨범)>". 앞 작업이 있으면 스크립트가 차례를 기다린다
    [[ "$CMD" =~ ^run-albumzip\ ([0-9]{1,5})\ ([A-Za-z0-9_-]{4,1200})$ ]] || { echo "bad album"; exit 2; }
    n=${BASH_REMATCH[1]}; b=${BASH_REMATCH[2]}
    systemd-run --quiet --collect --unit="village-albumzip-$(printf %s "$b" | md5sum | cut -c1-12)" --nice=10 \
      -p CPUWeight=20 -p IOWeight=20 -p MemoryMax=1500M \
      --setenv=HOME=/root --setenv=PATH=/usr/bin:/bin --setenv=LANG=C.UTF-8 --setenv=VILLAGE_SAY=/usr/local/bin/village-album-zip-say \
      /usr/local/bin/village-cron "앨범 포장꾼" "/usr/local/bin/village-album-zip --count $n --album=$b" ;;
  "stage "[0-5]) stage "${CMD#stage }" ;;
  status)
    echo "stage $(cat "$DIR/stage" 2>/dev/null || echo '?') ($(( $(date +%s) - $(stat -c %Y "$DIR/stage" 2>/dev/null || echo 0) ))s ago)"
    for u in $SLOW malware-watch.service; do
      printf '%s %s quota=%s\n' "$u" "$(systemctl is-active "$u" 2>/dev/null)" "$(systemctl show -p CPUQuotaPerSecUSec --value "$u" 2>/dev/null)"
    done
    echo "village-mover $(cat "$DIR/mover" 2>/dev/null || echo '안 돎')"
    for d in $(bg_dirs); do echo "bg ${d##*/} weight=$(cat "$d/cpu.weight") max=$(cat "$d/cpu.max")"; done
    [ -f "$DIR/tgup.stopped" ] && echo "tgup 5단계로 멈춤"; true ;;
  *) echo "village-ctl: 허용되지 않은 명령: $CMD" >&2; exit 2 ;;
esac
