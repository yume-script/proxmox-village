# -*- coding: utf-8 -*-
"""앱 수집기 — 이 머신(컨테이너)에서 도는 "내 앱"을 읽기 전용으로 찾아 상태/CPU를 돌려준다.

두 가지 출처를 본다(둘 다 읽기 전용):
  1) docker 컨테이너: `docker ps -a` / `docker stats` 로 이름·이미지·상태·CPU.
  2) 로컬 /proc: top 이 이름만 줘서 구분 못 하는 python 앱들을 cmdline 으로 식별.
apps.json 의 각 항목을 먼저 docker 컨테이너에 맞춰 보고, 없으면 /proc 프로세스에 맞춘다.

[안전]
- docker 는 `ps`/`stats` 만 부르고, /proc 는 읽기만 한다. 아무 것도 실행·변경하지 않는다.
- cmdline 전체는 밖으로 내보내지 않는다(토큰이 인자로 들어갈 수 있다). 매칭에만 쓴다.

[설정] apps.json (앱 폴더). 없으면 빈 목록.
  [{ "name": "YM Player", "type": "media", "char": "ad_dancer", "desc": "...",
     "match": ["ym_player", "/mnt/ym_player"] },
   { "name": "vaultwarden", "type": "db", "match": ["vaultwarden"] }]
  match: docker 컨테이너 이름/이미지 또는 프로세스 명령줄/comm 에 대한 부분일치(대소문자 무시).
  show_down (기본 true): 못 찾았을 때 "멈춤(회색)" 으로라도 보일지. 여러 호스트에 같은
    apps.json 을 두고 "여기서 도는 것만" 보이게 하려면 false 로 둔다.
"""
import os
import shutil
import subprocess
import time

CLK_TCK = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100


def _read(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def _cmdline(pid):
    b = _read(f"/proc/{pid}/cmdline")
    if not b:
        return ""
    return b.replace(b"\x00", b" ").decode("utf-8", "replace").strip()


def _comm(pid):
    b = _read(f"/proc/{pid}/comm")
    return b.decode("utf-8", "replace").strip() if b else ""


def _exe_name(pid):
    try:
        return os.path.basename(os.readlink(f"/proc/{pid}/exe"))
    except OSError:
        return ""


def _cpu_ticks(pid):
    """utime+stime (clock ticks). comm 에 괄호/공백이 있을 수 있어 마지막 ')' 뒤부터 파싱."""
    b = _read(f"/proc/{pid}/stat")
    if not b:
        return None
    s = b.decode("latin-1", "replace")
    r = s.rfind(")")
    if r < 0:
        return None
    rest = s[r + 2:].split()
    try:
        # rest[0]=state ... 전역 stat 필드 14(utime),15(stime) → rest 기준 11,12
        return int(rest[11]) + int(rest[12])
    except (IndexError, ValueError):
        return None


def _pids():
    out = []
    try:
        for d in os.listdir("/proc"):
            if d.isdigit():
                out.append(int(d))
    except OSError:
        pass
    return out


# 케릭터의 '하는 일'(behavior) 파일로 뺄 수 있는 키. apps.json 엔 신원(이름·캐릭터·match 등)만
# 두고, 이 키들은 항목의 "config": "apps.d/boa.json" 가 가리키는 파일에 둘 수 있다.
_BEHAVIOR_KEYS = ("status", "chat", "overlay", "links", "update")


def _load_behavior(base_dir, ref):
    """항목의 config 경로(apps.json 위치 기준 상대, 절대경로도 허용)가 가리키는
    behavior 파일(dict)을 읽는다. 없거나 깨졌으면 {} (신원만으로 동작)."""
    if not isinstance(ref, str) or not ref.strip():
        return {}
    import json
    import os
    p = ref if os.path.isabs(ref) else os.path.join(base_dir, ref)
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def web_url(v):
    """주민이 관리하는 웹 주소. http(s) 이고 주소 안에 계정이 없는 것만 돌려준다"""
    from urllib.parse import urlsplit
    v = v.strip() if isinstance(v, str) else ""
    try:
        u = urlsplit(v)
        return v if u.scheme in ("http", "https") and u.hostname and "@" not in u.netloc and len(v) <= 300 else ""
    except ValueError:
        return ""


def load_apps(path):
    import json
    import os
    try:
        with open(path, encoding="utf-8") as f:
            # 줄 맨 앞이 '#' 인 줄은 주석으로 보고 건너뛴다(항목을 잠깐 끄는 용도).
            text = "".join(ln for ln in f if not ln.lstrip().startswith("#"))
        data = json.loads(text)
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as e:
        import sys
        print(f"[appsource] {path} 를 읽지 못해 앱 주민을 비웁니다: {e}", file=sys.stderr, flush=True)
        return []
    base_dir = os.path.dirname(os.path.abspath(path))
    items = data.get("apps", data) if isinstance(data, dict) else data
    apps = []
    for e in (items or []):
        if not isinstance(e, dict) or not e.get("name"):
            continue
        matches = e.get("match") or []
        if isinstance(matches, str):
            matches = [matches]
        matches = [str(m).lower() for m in matches if str(m).strip()]
        virtual = bool(e.get("virtual"))
        # virtual(가상) 주민은 컨테이너/프로세스 없이 '항상 있는' 캐릭터(예: 전용 비서).
        # 그 외 항목은 match 가 있어야 한다(없으면 무엇에 붙일지 알 수 없어 건너뜀).
        if not matches and not virtual:
            continue
        # behavior(status/chat/overlay/links)는 config 파일에서 가져오되,
        # apps.json 에 같은 키를 인라인으로 두면 그게 우선한다(개별 덮어쓰기).
        beh = _load_behavior(base_dir, e.get("config"))

        def pick(key, _e=e, _beh=beh):
            return _e[key] if key in _e else _beh.get(key)

        apps.append({"name": str(e["name"]), "type": e.get("type", "app"),
                     "char": e.get("char"), "desc": e.get("desc", ""),
                     "hue": e.get("hue"), "match": matches,
                     "virtual": virtual, "role": e.get("role"),
                     # home:"outside" — 평소 외곽에서 지내는 주민(크론 작업 등), schedule — 표시용 일정 문자열
                     "home": e.get("home"), "schedule": e.get("schedule"),
                     # patrol:{"top_match":[...]} — 호스트 top 부하만큼 외곽 순환 길을 도는 주민
                     # (patrol:{"host_cpu":true} 면 호스트 전체 CPU), guest:"plex01" — 그 게스트/호스트의 CPU 를 보여 주는 주민
                     "patrol": e.get("patrol"), "guest": e.get("guest"),
                     # place:"library" — 일터별 자리가 있는 배경에서 설 앞마당(web/village.js 의 SCENES, 지금 배경은 village 를 씀)
                     "place": e.get("place"),
                     # web:"https://…" — 주민이 관리하는 웹. 창에 [🌐 웹 열기] 단추
                     "web": e.get("web"),
                     # router:true — 창에 [공유기] 탭(원격 관리 포트). 비서의 [업무]와 같은 호스트 서비스를 쓴다
                     "router": e.get("router"),
                     "cooling": e.get("cooling"),          # [과열] 탭 (마을 의사)
                     # village:"castle" — 여러 마을 배경에서 사는 마을(castle office theater library works)
                     "village": e.get("village"),
                     "show_down": e.get("show_down", True),
                     # 생활 연출(표시 전용, 읽기 전용): 다른 캐릭터로 전달·머리 위 오버레이.
                     "links": pick("links"), "overlay": pick("overlay"),
                     # 세부창 상태(MCP/HTTP)·대화(litellm) 설정(서버 전용 — 결과엔 안 실림).
                     "status": pick("status"), "chat": pick("chat"),
                     # 자동 업데이트(updater.py) 설정 — 서버 전용, 브라우저로 내보내지 않는다.
                     "update": pick("update"),
                     # 크론 주민 수동 실행 범위(cronrun.py) — 서버 전용
                     "run": e.get("run"),
                     # scan — 창의 [스캔] 탭 (scanview.py)
                     "scan": e.get("scan"),
                     # trend — 창의 [📈 추이] 탭
                     "trend": e.get("trend")})
    return apps


def source_mtime(path):
    """apps.json 과 그것이 참조하는 behavior 파일들의 최신 수정시각(max).
    behavior 파일만 바뀌어도 서버가 리로드하도록 하는 데 쓴다. 파일 없으면 None."""
    import json
    import os
    try:
        m = os.path.getmtime(path)
    except OSError:
        return None
    base = os.path.dirname(os.path.abspath(path))
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return m
    items = data.get("apps", data) if isinstance(data, dict) else data
    for e in (items or []):
        ref = e.get("config") if isinstance(e, dict) else None
        if isinstance(ref, str) and ref.strip():
            p = ref if os.path.isabs(ref) else os.path.join(base, ref)
            try:
                m = max(m, os.path.getmtime(p))
            except OSError:
                pass
    return m


def _present(a):
    """결과에 실어 보낼 표시 전용 필드(명령줄/match 는 제외)."""
    out = {}
    if a.get("links"):
        out["links"] = a["links"]
    if a.get("overlay"):
        out["overlay"] = a["overlay"]
    return out


def _match_app(apps, cmd, comm, exe):
    hay = (cmd + " " + comm + " " + exe).lower()
    for a in apps:
        if any(m in hay for m in a["match"]):
            return a
    return None


# ---------------------------------------------------------------------------
# docker (읽기 전용: ps / stats 만 부른다)
# ---------------------------------------------------------------------------
def _docker(args, timeout=6):
    try:
        p = subprocess.run(["docker"] + args, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if p.returncode != 0:
        return None
    return p.stdout


def _docker_containers():
    """[{name,image,state}] 또는 None(도커 없음/권한 없음)."""
    if not shutil.which("docker"):
        return None
    out = _docker(["ps", "-a", "--no-trunc", "--format", "{{.Names}}\t{{.Image}}\t{{.State}}"])
    if out is None:
        return None
    rows = []
    for line in out.splitlines():
        parts = line.split("\t")
        if parts and parts[0]:
            rows.append({"name": parts[0],
                         "image": parts[1] if len(parts) > 1 else "",
                         "state": (parts[2] if len(parts) > 2 else "").strip()})
    return rows


def _docker_cpu():
    """컨테이너 이름 -> CPU%(코어 합산, 1코어=100 스케일)."""
    out = _docker(["stats", "--no-stream", "--format", "{{.Name}}\t{{.CPUPerc}}"], timeout=8)
    cpu = {}
    for line in (out or "").splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            try:
                cpu[parts[0]] = float(parts[1].strip().rstrip("%"))
            except ValueError:
                pass
    return cpu


def scan_docker(apps):
    """apps 중 docker 컨테이너에 맞는 것 -> {app_index: result}, 그리고 '해결된' 인덱스 집합.

    컨테이너가 하나도 없거나 도커가 없으면 ({}, set()) 을 돌려준다(→ /proc 로 폴백).
    컨테이너가 이 호스트에 '있지만 멈춤' 이면 running=False 로 보여 준다(관리용). '아예 없음'
    이면 이 호스트 것이 아니므로 건드리지 않는다(/proc 폴백 또는 show_down 규칙에 맡김).
    """
    containers = _docker_containers()
    if not containers:
        return {}, set()
    cpu_by_name = _docker_cpu()
    results, resolved = {}, set()
    for i, a in enumerate(apps):
        matched = [c for c in containers
                   if any(m in c["name"].lower() or m in c["image"].lower() for m in a["match"])]
        if not matched:
            continue
        running = [c for c in matched if c["state"] == "running"]
        cpu = round(sum(cpu_by_name.get(c["name"], 0.0) for c in running), 1)
        results[i] = {
            "name": a["name"], "type": a["type"] or "docker", "char": a["char"],
            "desc": a["desc"], "hue": a["hue"], "source": "docker",
            "running": bool(running), "instances": len(running) or len(matched),
            "cpu_percent": cpu, **_present(a),
        }
        resolved.add(i)
    return results, resolved


def scan(apps, interval=0.3):
    """apps 각각의 {running, instances, cpu_percent} 를 돌려준다(코어 1개=100 기준).

    먼저 docker 컨테이너에 맞춰 보고, 남은 항목은 로컬 /proc 프로세스에 맞춘다.
    show_down=False 인 항목은 여기서 못 찾으면(멈춤도 아님) 출력에서 아예 뺀다.
    """
    if not apps:
        return []
    docker_res, resolved = scan_docker(apps)

    proc_apps = [a for i, a in enumerate(apps) if i not in resolved]
    # 1차: 매칭 + 시작 틱 (docker 로 해결 안 된 것만)
    owned, t0 = {}, {}
    pidx = {id(a): i for i, a in enumerate(proc_apps)}
    if proc_apps:
        for pid in _pids():
            cmd = _cmdline(pid)
            if not cmd:
                continue
            a = _match_app(proc_apps, cmd, _comm(pid), _exe_name(pid))
            if a is None:
                continue
            owned[pid] = pidx[id(a)]
            tk = _cpu_ticks(pid)
            if tk is not None:
                t0[pid] = tk
        time.sleep(interval)
    # 2차: 끝 틱
    pcpu = [0.0] * len(proc_apps)
    pinst = [0] * len(proc_apps)
    for pid, ai in owned.items():
        pinst[ai] += 1
        tk = _cpu_ticks(pid)
        if tk is not None and pid in t0:
            d = tk - t0[pid]
            if d > 0:
                pcpu[ai] += (d / CLK_TCK) / interval * 100.0
    proc_res = {}
    j = 0
    for i, a in enumerate(apps):
        if i in resolved:
            continue
        proc_res[i] = {
            "name": a["name"], "type": a["type"], "char": a["char"],
            "desc": a["desc"], "hue": a["hue"], "source": "proc",
            "running": pinst[j] > 0, "instances": pinst[j],
            "cpu_percent": round(pcpu[j], 1), **_present(a),
        }
        j += 1

    # apps 순서대로 합치되, show_down=False 이고 안 도는 것은 뺀다.
    out = []
    for i, a in enumerate(apps):
        if a.get("virtual"):
            # 가상 주민: 컨테이너/프로세스와 무관하게 항상 '있는' 캐릭터로 내보낸다.
            out.append({
                "name": a["name"], "type": a["type"], "char": a["char"],
                "desc": a["desc"], "hue": a["hue"], "source": "virtual",
                "running": True, "instances": 1, "cpu_percent": 0.0,
                **_present(a),
            })
            continue
        r = docker_res.get(i) or proc_res.get(i)
        if not r:
            continue
        if not r["running"] and not a.get("show_down", True):
            continue
        out.append(r)
    return out
