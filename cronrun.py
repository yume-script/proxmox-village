# -*- coding: utf-8 -*-
"""크론 주민 수동 실행 — root crontab 에 이미 등록된 village-cron 작업을 '이름'으로만 찾아 지금 한 번 돌린다.

- 요청에서 받는 것은 이름뿐이다. 실행할 명령은 언제나 이 서버의 crontab 에서 읽는다(주석 처리된 줄은 제외).
- 마을 서비스와 따로 도는 임시 유닛(systemd-run)으로 띄운다 → 마을을 재시작해도 작업이 끊기지 않고,
  마을 유닛의 제한(ProtectSystem 등)도 받지 않는다. 환경은 cron 과 같게(PATH=/usr/bin:/bin, sh) 맞춘다.
- 같은 작업이 이미 돌고 있으면(정시 실행 포함) 겹쳐 돌리지 않는다.
- 한 주민이 crontab 여러 줄을 맡고 있으면 적힌 순서대로 하나씩 모두 돌린다(하나가 실패해도 계속).
- 시작·완료 보고는 원래 cron 줄의 village-cron 이 그대로 한다.
"""
import hashlib
import os
import re
import shlex
import subprocess
import sys
import threading
import time

CACHE_SEC = 60
_cache = {"ts": 0.0, "jobs": {}}
_lock = threading.Lock()
_ENV_RE = re.compile(r"^\s*([A-Za-z_]\w*)\s*=\s*(.*?)\s*$")
_GATE_RE = re.compile(r"^(/usr/local/bin/village-stage-ok\s+[0-5])\b[^&|;]*&&")


def parse(text):
    """crontab 내용 -> {이름: [{"cmd", "env"}, …]}. 한 주민이 여러 줄을 맡으면 적힌 순서대로."""
    jobs, env = {}, {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = _ENV_RE.match(line)
        if m:
            env[m.group(1)] = m.group(2).strip("\"'")
            continue
        parts = line.split(None, 1 if line.startswith("@") else 5)
        cmd = parts[-1]
        if len(parts) != (2 if line.startswith("@") else 6) or re.search(r"(?<!\\)%", cmd):
            continue                              # cron 의 % (표준입력) 문법은 지원하지 않는다
        cmd = cmd.replace("\\%", "%")
        try:
            words = shlex.split(cmd)
        except ValueError:
            continue
        for i, w in enumerate(words[:-1]):
            if os.path.basename(w) == "village-cron":
                jobs.setdefault(words[i + 1], []).append({"cmd": cmd, "env": dict(env)})
                break
    return jobs


def jobs(fresh=False):
    with _lock:
        if fresh or time.time() - _cache["ts"] > CACHE_SEC:
            try:
                p = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=10)
                _cache["jobs"] = parse(p.stdout) if p.returncode == 0 else {}
            except (OSError, subprocess.SubprocessError):
                _cache["jobs"] = {}
            _cache["ts"] = time.time()
        return _cache["jobs"]


def _key(name):
    return hashlib.sha256(name.encode("utf-8")).hexdigest()[:12]


def running(name):
    """village-cron <이름> 이 지금 돌고 있는가(정시 실행 포함)."""
    want = name.encode("utf-8")
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                args = f.read().split(b"\0")
        except OSError:
            continue
        if any(os.path.basename(a) == b"village-cron" and b == want for a, b in zip(args, args[1:])):
            return True
    return False


def start(name):
    """(성공 여부, 실패 이유)"""
    name = str(name or "")
    job = jobs(fresh=True).get(name)
    if not job:
        return False, "예약 작업(crontab)에 없어요"
    if running(name):
        return False, "이미 실행 중이에요"
    gate = _GATE_RE.match(job[0]["cmd"]) if len(job) == 1 else None     # 여러 줄이면 각 줄의 && 조건이 막는다
    if gate:                                      # 정시 실행과 같은 경보 단계 조건
        try:
            if subprocess.run(gate.group(1).split() + ["수동 실행"], timeout=10).returncode != 0:
                return False, "서버 경보 단계가 높아 지금은 실행하지 않아요"
        except (OSError, subprocess.SubprocessError):
            return False, "경보 단계를 확인하지 못했어요"
    try:
        p = subprocess.run(["systemd-run", "--quiet", "--collect", f"--unit=village-manual-{_key(name)}",
                            "--description=village manual cron run", "/usr/bin/python3",
                            os.path.abspath(__file__), "exec", _key(name)],
                           capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError) as e:
        return False, f"시작하지 못했어요 ({type(e).__name__})"
    if p.returncode != 0:
        busy = "already" in (p.stderr or "")
        return False, "이미 실행 중이에요" if busy else "시작하지 못했어요"
    return True, ""


def _exec(key):
    for name, job in jobs(fresh=True).items():
        if _key(name) == key:
            base = {"HOME": "/root", "LOGNAME": "root", "USER": "root", "SHELL": "/bin/sh", "PATH": "/usr/bin:/bin"}
            rcs = []
            for j in job:
                env = {**base, **j["env"]}
                rcs.append(subprocess.run(["/bin/sh", "-c", j["cmd"]], env=env, cwd=env["HOME"]).returncode)
            sys.exit(next((rc for rc in rcs if rc), 0))
    sys.exit("없는 작업")


if __name__ == "__main__" and len(sys.argv) == 3 and sys.argv[1] == "exec":
    _exec(sys.argv[2])
