# -*- coding: utf-8 -*-
"""Proxmox Village - 앱 고르기 도우미 (읽기 전용 스캔)

이 컨테이너/호스트에서 지금 도는 docker 컨테이너와 프로세스를 훑어서, 마을에 "보여줄
앱만" 고를 수 있게 목록과 붙여넣기용 apps.json 후보를 뽑아 준다. 각 IP(컨테이너)에서
한 번씩 돌리면 된다.

  python3 scripts/village-scan.py              # 사람이 보는 목록 + apps.json 후보
  python3 scripts/village-scan.py --json        # apps.json 후보(JSON)만
  python3 scripts/village-scan.py --all         # 사소한 프로세스까지 전부
  python3 scripts/village-scan.py -o apps.json  # 후보를 바로 파일로 저장

[안전] 오직 읽기만 한다. `docker ps`, `ps` 를 부르고 아무 것도 실행/변경하지 않는다.
       명령줄은 표시용으로 짧게 자르고, apps.json 의 match 에는 실행 파일명/경로만 쓴다.
표준 라이브러리만 사용(Python 3.6+).
"""
import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys

# 커널 스레드/노이즈로 거의 항상 숨기고 싶은 이름들(부분/접두 일치)
NOISE_PREFIX = ("kworker", "ksoftirqd", "migration", "rcu_", "watchdog", "kdevtmpfs",
                "kswapd", "kcompactd", "khugepaged", "kthreadd", "ksmd", "kintegrityd",
                "kblockd", "scsi_", "jbd2", "ext4", "md", "irq/", "cpuhp", "idle_inject")
NOISE_EXACT = {"ps", "sh", "bash", "sleep", "sshd", "systemd-journald", "systemd-udevd",
               "systemd-logind", "dbus-daemon", "cron", "agetty", "login", "init",
               "(sd-pam)", "systemd", "su", "login"}


def _type_for(name):
    n = (name or "").lower()
    if "rclone" in n: return "rclone"
    if "cron" in n: return "cron"
    if "docker" in n or "containerd" in n: return "docker"
    if "ffmpeg" in n or "plex" in n or "transcode" in n or "jellyfin" in n or "emby" in n: return "media"
    if n.startswith("pve") or "qemu" in n or "kvm" in n or "pmxcfs" in n: return "proxmox"
    if "postgres" in n or "mysql" in n or "maria" in n or "redis" in n or "mongo" in n: return "db"
    if "nginx" in n or "caddy" in n or "apache" in n or "httpd" in n or "traefik" in n: return "web"
    if "bot" in n: return "bot"
    if "python" in n or "node" in n or "gunicorn" in n or "uvicorn" in n or "java" in n: return "app"
    return "process"


def host_identity():
    host = socket.gethostname()
    ips = []
    try:
        out = subprocess.run(["ip", "-o", "-4", "addr", "show"], capture_output=True,
                             text=True, timeout=5)
        for m in re.finditer(r"inet (\d+\.\d+\.\d+\.\d+)", out.stdout):
            ip = m.group(1)
            if ip != "127.0.0.1" and ip not in ips:
                ips.append(ip)
    except Exception:
        pass
    if not ips:
        try:
            ips = [socket.gethostbyname(host)]
        except Exception:
            ips = []
    return host, ips


def scan_docker():
    """docker ps -> [{name,image,state,cmd}] 또는 None(도커 없음)."""
    if not shutil.which("docker"):
        return None
    try:
        out = subprocess.run(
            ["docker", "ps", "--no-trunc", "--format", "{{.Names}}\t{{.Image}}\t{{.State}}\t{{.Command}}"],
            capture_output=True, text=True, timeout=8)
    except Exception:
        return None
    if out.returncode != 0:
        return []  # 도커는 있는데 권한/데몬 문제 — 빈 목록
    rows = []
    for line in out.stdout.splitlines():
        parts = line.split("\t")
        if not parts or not parts[0]:
            continue
        rows.append({"name": parts[0],
                     "image": parts[1] if len(parts) > 1 else "",
                     "state": parts[2] if len(parts) > 2 else "",
                     "cmd": (parts[3].strip('"') if len(parts) > 3 else "")})
    return rows


def scan_procs(show_all=False):
    """ps -> comm 별로 묶은 [{comm,count,pcpu,hint,exe}]."""
    try:
        out = subprocess.run(["ps", "-eo", "pid=,pcpu=,comm=,args="],
                             capture_output=True, text=True, timeout=8)
    except Exception:
        return []
    groups = {}
    for line in out.stdout.splitlines():
        parts = line.strip().split(None, 3)
        if len(parts) < 3:
            continue
        pid, pcpu, comm = parts[0], parts[1], parts[2]
        args = parts[3] if len(parts) > 3 else comm
        if args.startswith("["):            # 커널 스레드
            continue
        base = comm.strip()
        low = base.lower()
        if not show_all:
            if base in NOISE_EXACT or any(low.startswith(p) for p in NOISE_PREFIX):
                continue
        try:
            cpu = float(pcpu)
        except ValueError:
            cpu = 0.0
        # 표시용 실행 파일(첫 토큰). 인자는 짧게만.
        exe = args.split()[0] if args else base
        g = groups.get(base)
        if not g:
            g = {"comm": base, "count": 0, "pcpu": 0.0, "exe": exe, "hint": args[:70]}
            groups[base] = g
        g["count"] += 1
        g["pcpu"] = round(g["pcpu"] + cpu, 1)
        if len(args) > len(g["hint"]) and len(g["hint"]) < 40:
            g["hint"] = args[:70]
    rows = sorted(groups.values(), key=lambda r: (-r["pcpu"], -r["count"], r["comm"]))
    return rows


def build_candidates(host, docker_rows, proc_rows):
    """보여줄 만한 후보를 apps.json 형태로. 도커 컨테이너 먼저, 그 다음 눈에 띄는 프로세스."""
    apps = []
    seen = set()
    chars = ("ad_sword", "ad_goddess", "ad_smith", "ad_mage", "ad_elf",
             "ad_support", "ad_warrior", "ad_rogue", "ad_paladin", "ad_bard",
             "ad_alche", "ad_beast", "ad_spear", "ad_darkmg", "ad_dancer",
             "ad_priest", "ad_berserk", "ad_spirit", "ad_captain", "ad_rookie",
             "ad_fox", "ad_hunter", "ad_maid", "ad_cook", "ad_clerk",
             "ad_noble", "ad_dragon", "ad_cat", "ad_ranger", "ad_amazon",
             "ad_cat_female", "ad_sword_female", "ad_animal_cat", "ad_animal_dog",
             "ad_sylvia", "ad_yurishia", "ad_aine", "ad_hayuru", "ad_reiri", "ad_rimuru",
             "ad_milim", "ad_shuna", "ad_shion", "ad_souei", "ad_rigurd", "ad_gabiru",
             "ad_souka", "ad_kurobe", "ad_treyni", "ad_hinata", "ad_ramiris", "ad_guy",
             "ad_luminous", "ad_leon", "ad_chloe", "ad_testarossa", "ad_carrera", "ad_ultima",
             "ad_gazel", "ad_kaijin", "ad_yuuki", "ad_slime")
    ci = 0

    def add(name, type_, match, desc):
        nonlocal ci
        key = name.lower()
        if key in seen:
            return
        seen.add(key)
        apps.append({"name": name, "type": type_, "char": chars[ci % len(chars)],
                     "desc": desc, "match": match})
        ci += 1

    for d in (docker_rows or []):
        nm = d["name"]
        add(nm, _type_for(d["image"] + " " + nm),
            [nm, d["image"].split(":")[0].split("/")[-1]] if d["image"] else [nm],
            f"docker · {d['image']}")

    # 프로세스: generic(python/node 등)은 경로 힌트가 있어야 쓸모 있으니 match 에 경로를 넣어 준다
    GEN = {"python", "python3", "node", "nodejs", "java", "uvicorn", "gunicorn"}
    for p in proc_rows:
        base = p["comm"]
        low = base.lower()
        if low in GEN:
            # 경로형 match 제안(사용자가 실제 앱 경로로 다듬도록)
            exe = p["exe"]
            path_hint = exe if exe.startswith("/") else base
            add(f"{base} 앱", _type_for(base), [path_hint],
                f"{base} · {p['hint']}  ← match 를 실제 앱 경로로 바꾸세요")
        else:
            add(base, _type_for(base), [base], p["hint"])
    return {"apps": apps}


def main():
    ap = argparse.ArgumentParser(description="마을에 보여줄 앱을 고르기 위한 읽기 전용 스캔")
    ap.add_argument("--json", action="store_true", help="apps.json 후보(JSON)만 출력")
    ap.add_argument("--all", action="store_true", help="사소한 프로세스까지 전부")
    ap.add_argument("-o", "--out", metavar="FILE", help="후보를 파일로 저장(예: apps.json)")
    args = ap.parse_args()

    host, ips = host_identity()
    docker_rows = scan_docker()
    proc_rows = scan_procs(show_all=args.all)
    cand = build_candidates(host, docker_rows, proc_rows)

    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(cand, f, ensure_ascii=False, indent=2)
        print(f"저장됨: {args.out}  (후보 {len(cand['apps'])}개 — 보여줄 것만 남기고 지우세요)")
        return

    if args.json:
        print(json.dumps(cand, ensure_ascii=False, indent=2))
        return

    W = 64
    print("=" * W)
    print(f"  Proxmox Village 스캔 — {host}" + (f"  ({', '.join(ips)})" if ips else ""))
    print("=" * W)

    if docker_rows is None:
        print("\n🐳 docker: 설치되어 있지 않음 (프로세스만 봅니다)")
    elif not docker_rows:
        print("\n🐳 docker: 실행 중 컨테이너 없음 (또는 접근 권한 없음)")
    else:
        print(f"\n🐳 docker 컨테이너 {len(docker_rows)}개")
        for d in docker_rows:
            st = (d["state"] or "")[:8]
            print(f"   • {d['name']:<22} {st:<9} {d['image']}")

    print(f"\n⚙️  프로세스 {len(proc_rows)}종" + ("" if args.all else "  (사소한 것 숨김 · --all 로 전부)"))
    for p in proc_rows[:40]:
        cnt = f"x{p['count']}" if p["count"] > 1 else "  "
        print(f"   • {p['comm']:<20} {cnt:<4} cpu~{p['pcpu']:<5} {p['hint']}")
    if len(proc_rows) > 40:
        print(f"   … 외 {len(proc_rows) - 40}종 (--all 로 전부)")

    print("\n" + "-" * W)
    print("📋 apps.json 후보 — 보여줄 것만 남기고 나머지 줄은 지우세요:")
    print("-" * W)
    print(json.dumps(cand, ensure_ascii=False, indent=2))
    print("-" * W)
    print("다음 순서로 쓰면 됩니다:")
    print("  1) 위 JSON에서 보여줄 앱만 남겨 이 컨테이너의 apps.json 로 저장")
    print("     (바로 저장:  python3 scripts/village-scan.py -o apps.json  후 편집)")
    print("  2) 호스트 top 프로세스(nginx·python 등) 노이즈까지 숨기려면, 메인 마을의")
    print('     roster.json 에 "only_named": true 를 넣으세요. 그러면 이름 붙인 주민과')
    print("     내 앱만 보이고 나머지는 숨겨집니다. (roster.example.json 참고)")


if __name__ == "__main__":
    main()
