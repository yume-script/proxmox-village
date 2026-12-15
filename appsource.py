# -*- coding: utf-8 -*-
"""앱 수집기 — 이 머신(컨테이너)에서 도는 "내 앱"을 읽기 전용으로 찾아 상태/CPU를 돌려준다.

top 은 프로세스 "이름"만 주기 때문에 python 으로 뜨는 앱들(ym_player·ymhub·봇…)을
서로 구분하지 못한다. 이 수집기는 로컬 /proc 의 명령줄(cmdline)을 읽어 각 앱을 정확히
식별한다. 마을이 도는 바로 그 컨테이너 안의 프로세스만 본다(LXC 격리).

[안전]
- 오직 /proc 를 읽기만 한다. 아무 것도 실행하거나 바꾸지 않는다.
- cmdline 전체는 밖으로 내보내지 않는다(토큰이 인자로 들어갈 수 있다). 매칭에만 쓰고,
  표시는 앱 이름과 실행 파일명 정도로 제한한다.

[설정] apps.json (앱 폴더). 없으면 빈 목록.
  [{ "name": "YM Player", "type": "app", "char": "gemini", "desc": "...",
     "match": ["ym_player", "/mnt/ym_player"] }, ...]
  match: 프로세스 명령줄 또는 comm 에 대한 부분일치(대소문자 무시). 하나라도 맞으면 그 앱.
"""
import os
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


def load_apps(path):
    import json
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    items = data.get("apps", data) if isinstance(data, dict) else data
    apps = []
    for e in (items or []):
        if not isinstance(e, dict) or not e.get("name"):
            continue
        matches = e.get("match") or []
        if isinstance(matches, str):
            matches = [matches]
        matches = [str(m).lower() for m in matches if str(m).strip()]
        if not matches:
            continue
        apps.append({"name": str(e["name"]), "type": e.get("type", "app"),
                     "char": e.get("char"), "desc": e.get("desc", ""),
                     "hue": e.get("hue"), "match": matches})
    return apps


def _match_app(apps, cmd, comm, exe):
    hay = (cmd + " " + comm + " " + exe).lower()
    for a in apps:
        if any(m in hay for m in a["match"]):
            return a
    return None


def scan(apps, interval=0.3):
    """apps 각각의 {running, instances, cpu_percent} 를 돌려준다(코어 1개=100 기준)."""
    if not apps:
        return []
    # 1차: 매칭 + 시작 틱
    owned = {}   # pid -> app index
    t0 = {}
    idx = {id(a): i for i, a in enumerate(apps)}
    for pid in _pids():
        cmd = _cmdline(pid)
        if not cmd:
            continue
        comm = _comm(pid)
        a = _match_app(apps, cmd, comm, _exe_name(pid))
        if a is None:
            continue
        owned[pid] = idx[id(a)]
        tk = _cpu_ticks(pid)
        if tk is not None:
            t0[pid] = tk
    time.sleep(interval)
    # 2차: 끝 틱
    cpu = [0.0] * len(apps)
    inst = [0] * len(apps)
    for pid, ai in owned.items():
        inst[ai] += 1
        tk = _cpu_ticks(pid)
        if tk is not None and pid in t0:
            d = tk - t0[pid]
            if d > 0:
                cpu[ai] += (d / CLK_TCK) / interval * 100.0
    out = []
    for i, a in enumerate(apps):
        out.append({
            "name": a["name"], "type": a["type"], "char": a["char"],
            "desc": a["desc"], "hue": a["hue"],
            "running": inst[i] > 0, "instances": inst[i],
            "cpu_percent": round(cpu[i], 1),
        })
    return out
