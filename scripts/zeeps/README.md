# 호스트(zeeps) 쪽 스크립트

마을 운영자(`ops.py`, `PROXMOX_VILLAGE_CONTROL=1`)가 ssh 로 부르는 호스트 쪽 입구와 단계 게이트입니다.
2026-12-22 디스코드 봇 저장소(discord_bot_v2 `scripts/zeeps/`)에서 그대로 옮겨 왔습니다 — 이제 호스트를 건드리는 쪽은 마을뿐입니다.
스크립트 안 주석의 "봇"은 지금은 마을(CT102 etc 의 proxmox-village)을 뜻합니다.

| 파일 | 설치 위치 | 하는 일 |
|---|---|---|
| `village-ctl.sh` | `/usr/local/sbin/` | ssh 키에 `command=` 로 묶인 유일한 입구 (`top`, 단계 verb 등만 허용) |
| `village-gate.sh` | `/usr/local/sbin/` | 타이머 서비스 `ExecCondition` — 지금 단계가 허용 최대 단계 이하일 때만 실행 |
| `village-quick-gate.sh` | `/usr/local/sbin/` | ClamAV 매시 빠른 검사를 새 파일이 있을 때만 |
| `village-mover.sh` | `/usr/local/sbin/` | 스테이징에 쌓인 새 파일을 드라이브로 올림 |
| `staging.sh` | (한 번 실행) | mergerfs 스테이징 구성 |
| `install.sh` | (한 번 실행) | 위 스크립트·드롭인 설치, 키 등록 안내 |

호스트에 설치된 사본과 같은지 확인: `for f in village-*.sh; do cmp $f /usr/local/sbin/$f; done`
