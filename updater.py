"""마을 주민(앱) 자동 업데이트 모듈.

apps.json 의 주민 항목에 "update" 설정이 있으면, GitHub 저장소의 새 커밋을 감시하여
자동으로 pull/merge 하고 필요 시 서비스 재시작/의존성 설치를 수행한다.

설정(env):
  PROXMOX_VILLAGE_UPDATER          "1"이면 켬 (기본 "0")
  PROXMOX_VILLAGE_UPDATER_CHECK_MIN 확인 주기 (기본 30분)
  PROXMOX_VILLAGE_UPDATER_HOURS    업데이트 허용 시간대 (예: "4-8", 기본 "4-8")
  PROXMOX_VILLAGE_UPDATER_STATE    상태 파일 경로 (기본: updater.json)

안전장치:
  - 수동 작업이 필요한 변경(마이그레이션, 설정 변경 등)은 MANUAL_RE 정규식으로 감지하여 보류.
  - 로컬 수정(dirty)이 있으면 기본적으로 보류.
  - 업데이트 후 health 체크가 실패하면 자동으로 이전 커밋으로 되돌림(rollback).
  - 주민이 사용 중(live)이면 업데이트를 기다림.
"""
from __future__ import annotations

import json
import os
import py_compile
import re
import shlex
import subprocess
import threading
import time
import urllib.request
from datetime import datetime
from functools import partial

print = partial(print, flush=True)

ENABLED = os.getenv("PROXMOX_VILLAGE_UPDATER", "0").strip() == "1"
CHECK_MIN = max(1, int(os.getenv("PROXMOX_VILLAGE_UPDATER_CHECK_MIN", "30") or 30))
HOURS = os.getenv("PROXMOX_VILLAGE_UPDATER_HOURS", "4-8").strip()
STATE_PATH = os.getenv("PROXMOX_VILLAGE_UPDATER_STATE", "").strip() or os.path.join(os.path.dirname(os.path.abspath(__file__)), "updater.json")
SECRETARY_NAME = os.getenv("PROXMOX_VILLAGE_SECRETARY_NAME", "비서").strip() or "비서"

MANUAL_RE = re.compile(
    r"\.env|환경\s*변수|마이그레이션|migrat|수동|손으로|직접\s*(설정|실행|설치)|breaking|호환\s*(깨|안\s*됨|되지)|설정\s*(을|를)?\s*(추가|바꿔|변경)해|manual|requires? (?:a )?(?:config|setup)",
    re.I
)

_state_lock = threading.Lock()

def _i(key: str, default: int) -> int:
    try:
        return int(os.getenv(key, "").strip() or default)
    except ValueError:
        return default

def parse_hours(s: str) -> tuple[int, int] | None:
    if not s: return None
    try:
        start, end = map(int, s.split("-"))
        return (start, end)
    except ValueError: return None

def in_hours(now: datetime, s: str) -> bool:
    h = parse_hours(s)
    if h is None: return True
    start, end = h
    if start < end: return start <= now.hour < end
    return start <= now.hour or now.hour < end

def git(dir: str, *args: str, timeout: int = 60) -> tuple[int, str]:
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        p = subprocess.run(["git", "-C", dir, *args], capture_output=True, text=True, timeout=timeout, env=env)
        return p.returncode, (p.stdout + p.stderr).strip()
    except Exception as e: return 1, str(e)

def sh(cmd: str, cwd: str, env_extra: dict | None = None, timeout: int = 600) -> tuple[bool, str]:
    env = os.environ.copy()
    if env_extra: env.update(env_extra)
    try:
        p = subprocess.run(["sh", "-c", cmd], cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env)
        return p.returncode == 0, (p.stdout + p.stderr).strip()[-300:]
    except Exception as e: return False, str(e)

def _cfg(app: dict) -> dict:
    u = app.get("update")
    return u if isinstance(u, dict) and (u.get("dir") or u.get("apt")) else {}


def _short(v: str) -> str:
    return v[:7] if len(v) == 40 and all(c in "0123456789abcdefABCDEF" for c in v) else v

def inspect_apt(upd: dict) -> dict:
    pkg = upd["apt"]
    cmd = ["apt-get", "update", "-qq"]
    if upd.get("apt_list"):
        cmd.extend(["-o", f"Dir::Etc::sourcelist={upd['apt_list']}", "-o", "Dir::Etc::sourceparts=-", "-o", "APT::Get::List-Cleanup=0"])
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    except (OSError, subprocess.SubprocessError) as e:
        return {"error": f"apt 갱신 실패: {str(e)[-160:]}"}
    if p.returncode != 0:
        return {"error": f"apt 갱신 실패: {(p.stderr or p.stdout).strip()[-160:]}"}
    try:
        out = subprocess.run(["apt-cache", "policy", pkg], capture_output=True, text=True, timeout=60,
                             env={**os.environ, "LC_ALL": "C"}).stdout
    except (OSError, subprocess.SubprocessError) as e:
        return {"error": f"apt-cache 실패: {e}"}
    m_inst = re.search(r"Installed: (\S+)", out)
    m_cand = re.search(r"Candidate: (\S+)", out)
    if not m_inst or not m_cand or m_inst.group(1) == "(none)":
        return {"error": "설치되지 않음"}
    inst, cand = m_inst.group(1), m_cand.group(1)
    behind = 1 if cand not in (inst, "(none)") else 0
    return {"old": inst, "new": cand, "behind": behind, "ahead": 0, "dirty": False, "log": "", "notes": "", "subjects": [f"{pkg} {inst} → {cand}"]}

def inspect(app: dict) -> dict:
    upd = _cfg(app)
    if upd.get("apt"): return inspect_apt(upd)
    d = upd["dir"]
    rc, out = git(d, "fetch", "-q", timeout=90)
    if rc != 0:
        return {"error": "fetch 실패: " + out[-160:]}
    rc1, old = git(d, "rev-parse", "HEAD")
    rc2, new = git(d, "rev-parse", "@{u}")
    if rc1 or rc2:
        return {"error": "추적 브랜치(@{u})가 없음"}
    _, behind = git(d, "rev-list", "--count", "HEAD..@{u}")
    _, ahead = git(d, "rev-list", "--count", "@{u}..HEAD")
    _, dirty = git(d, "status", "--porcelain", "--untracked-files=no")
    _, log = git(d, "log", "--format=%h %s%n%b", "HEAD..@{u}")
    _, subjects = git(d, "log", "--format=%s", "HEAD..@{u}")
    notes_file = _cfg(app).get("notes")
    notes = ""
    if notes_file:
        _, diff = git(d, "diff", "HEAD..@{u}", "--", notes_file)
        notes = "\n".join(ln[1:] for ln in diff.splitlines() if ln.startswith("+") and not ln.startswith("+++"))[:1500]
    return {"old": old.strip(), "new": new.strip(), "behind": int(behind or 0), "ahead": int(ahead or 0),
            "dirty": bool(dirty.strip()), "log": log[:4000], "notes": notes,
            "subjects": [x for x in subjects.splitlines() if x.strip()]}


def busy(idle_names: list, port: int) -> str:
    """idle 로 지정한 주민 중 지금 재생/사용 중(live)인 이름. 못 읽으면 "" (막지 않음)."""
    if not idle_names:
        return ""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/apps", timeout=10) as r:
            data = json.loads(r.read().decode("utf-8"))
        for a in data.get("apps", []):
            if a.get("name") in idle_names and a.get("live"):
                return a["name"]
    except Exception:  # noqa: BLE001
        pass
    return ""


def _pip(d: str) -> str:
    for p in (".venv/bin/pip", "venv/bin/pip"):
        if os.access(os.path.join(d, p), os.X_OK):
            return os.path.join(d, p)
    return ""


def _reqs_changed(d: str, old: str, new: str) -> bool:
    rc, _ = git(d, "diff", "--quiet", old, new, "--", "requirements.txt")
    return rc != 0


def _health(upd: dict, d: str) -> tuple:
    cmd = upd.get("health") or (f"sleep 5; systemctl is-active -q {shlex.quote(upd['service'])}" if upd.get("service") else "")
    return sh(cmd, d, timeout=120) if cmd else (True, "")


def apply_apt(upd: dict, info: dict) -> dict:
    pkg, old, new = upd["apt"], info["old"], info["new"]
    env = {"OLD": old, "NEW": new}
    if upd.get("pre"):
        ok, out = sh(upd["pre"], "/", env, timeout=900)
        if not ok: return {"ok": False, "rolled_back": False, "detail": f"준비 실패: {out[-160:]}"}
    ok, out = sh(f"DEBIAN_FRONTEND=noninteractive apt-get install -y -q --only-upgrade -o Dpkg::Options::=--force-confold {shlex.quote(pkg)}", "/", timeout=900)
    if not ok: return {"ok": False, "rolled_back": False, "detail": f"설치 실패: {out[-160:]}"}
    if upd.get("service"):
        sh(f"systemctl is-active -q {shlex.quote(upd['service'])} || systemctl restart {shlex.quote(upd['service'])}", "/")
    ok, htail = _health(upd, "/")
    if not ok:
        rolled = False
        if upd.get("rollback"): rolled, _ = sh(upd["rollback"], "/", env)
        return {"ok": False, "rolled_back": rolled, "detail": f"확인 실패: {htail[-160:]}"}
    return {"ok": True, "rolled_back": False, "detail": ""}

def apply(app: dict, info: dict) -> dict:
    upd = _cfg(app)
    if upd.get("apt"): return apply_apt(upd, info)
    d = upd["dir"]
    old, new = info["old"], info["new"]
    env = {"OLD": old, "NEW": new}

    if upd.get("self"):
        rc, out = git(d, "merge", "--ff-only", "-q", "@{u}")
        if rc != 0:
            return {"ok": False, "rolled_back": False, "detail": "merge 실패: " + out[-160:]}
        try:
            for f in ("server.py", "ops.py", "secretary.py", "updater.py", "appsource.py", "run.py"):
                if os.path.exists(os.path.join(d, f)):
                    py_compile.compile(os.path.join(d, f), doraise=True)
        except py_compile.PyCompileError as e:
            git(d, "reset", "-q", "--hard", old)
            return {"ok": False, "rolled_back": True, "detail": "새 코드 문법 오류로 되돌림: " + str(e)[-160:]}
        svc = upd.get("service") or "proxmox-village"
        ok, out = sh(f"systemd-run --on-active=5 --unit=pv-self-restart-{int(time.time())} systemctl restart {shlex.quote(svc)}", d)
        return {"ok": ok, "rolled_back": False, "detail": "5초 뒤 다시 시작" if ok else "다시 시작 예약 실패: " + out}

    if upd.get("run"):
        ok, tail = sh(upd["run"], d, env)
        if ok:
            ok, htail = _health(upd, d)
            tail = tail if ok else "확인 실패: " + htail
        if ok:
            return {"ok": True, "rolled_back": False, "detail": ""}
        rolled = False
        if upd.get("rollback"):
            rolled, _ = sh(upd["rollback"], d, env)
        return {"ok": False, "rolled_back": rolled, "detail": tail}

    rc, out = git(d, "merge", "--ff-only", "-q", "@{u}")
    if rc != 0:
        return {"ok": False, "rolled_back": False, "detail": "merge 실패: " + out[-160:]}
    reqs = _reqs_changed(d, old, new)
    pip = _pip(d)
    steps_ok, why = True, ""
    if reqs and pip:
        steps_ok, why = sh(f"{shlex.quote(pip)} install -q -r requirements.txt", d)
        why = "" if steps_ok else "pip 실패: " + why
    if steps_ok and upd.get("service"):
        steps_ok, why = sh(f"systemctl restart {shlex.quote(upd['service'])}", d, timeout=180)
        why = "" if steps_ok else "재시작 실패: " + why
    if steps_ok:
        steps_ok, h = _health(upd, d)
        why = "" if steps_ok else "확인 실패: " + h
    if steps_ok:
        return {"ok": True, "rolled_back": False, "detail": ""}
    # 되돌리기: 이전 커밋 → (의존성 바뀌었으면 다시) → 재시작
    git(d, "reset", "-q", "--hard", old)
    if reqs and pip:
        sh(f"{shlex.quote(pip)} install -q -r requirements.txt", d)
    if upd.get("service"):
        sh(f"systemctl restart {shlex.quote(upd['service'])}", d, timeout=180)
    return {"ok": False, "rolled_back": True, "detail": why}


def _once(rec: dict, key: str) -> bool:
    """같은 알림(key)을 한 번만 — 처음이면 True 를 돌려주고 기록한다."""
    if rec.get("notified") == key:
        return False
    rec["notified"] = key
    return True


def step_app(app: dict, now: datetime, port: int, force: bool = False) -> dict | None:
    upd = _cfg(app)
    name = app["name"]
    st = load_state()
    rec = st.setdefault("apps", {}).setdefault(name, {})
    out = None
    info = inspect(app)
    if "error" in info:
        if _once(rec, "error:" + now.strftime("%Y-%m-%d")):       # 같은 날엔 한 번만
            out = {"name": name, "kind": "error", "text": f"❗ {name} 업데이트 확인 실패 - {info['error']}"}
        save_state(st)
        return out
    rec.update(checked=now.isoformat(timespec="minutes"), behind=info["behind"])
    if info["behind"] == 0:
        for k in ("held", "notified", "waiting_since", "failed"):
            rec.pop(k, None)
        save_state(st)
        return None
    short = _short(info["new"])
    held = ""
    if not upd.get("apt"):
        if info["ahead"] > 0:
            held = f"로컬 커밋 {info['ahead']}개가 있어 자동으로 합치지 않았어요"
        elif info["dirty"] and not upd.get("dirty_ok"):
            held = "로컬에서 고친 파일이 있어 미뤘어요"
        elif not force:
            m = MANUAL_RE.search(info["log"] + "\n" + info["notes"])
            if m:
                line = next((ln for ln in (info["log"] + "\n" + info["notes"]).splitlines() if m.group(0) in ln), m.group(0))
                held = f"수동 작업이 필요해 보여 미뤘어요 - \"{line.strip()[:120]}\" (`python3 updater.py run {name}` 로 직접)"
    if held:
        rec["held"] = held
        if _once(rec, "held:" + info["new"]):
            out = {"name": name, "kind": "held", "text": f"⏸️ {name} 새 버전({info['behind']}개 커밋 → {short}) {held}"}
        save_state(st)
        return out
    rec.pop("held", None)
    if not force and rec.get("failed") == info["new"]:
        save_state(st)          # 이 커밋은 이미 실패해 되돌렸다 - 새 커밋이 오거나 직접 run 할 때까지 다시 안 함
        return None
    if not force:
        if not in_hours(now, upd.get("hours", HOURS)):
            save_state(st)
            return None
        who = busy(upd.get("idle") or [], port)
        if who:
            # 사용 중이면 기다리되, 너무 오래(idle_max_h, 기본 24시간) 밀리면 그냥 진행한다
            # (예: 원고 대기열처럼 하루 넘게 비지 않는 경우 업데이트가 영영 안 되는 것을 막음).
            since = rec.setdefault("waiting_since", time.time())
            try:
                cap_h = float(upd.get("idle_max_h", 24))
            except (TypeError, ValueError):
                cap_h = 24.0
            if time.time() - since < cap_h * 3600:
                save_state(st)
                return None
            print(f"[업데이트] {name}: {who} 사용 중이 {cap_h:g}시간 넘게 이어져 그대로 진행")
    rec.pop("waiting_since", None)
    res = apply(app, info)
    hist = rec.setdefault("history", [])
    hist.append({"at": now.isoformat(timespec="minutes"), "old": info["old"][:7], "new": short, **res})
    del hist[:-10]
    rec.pop("notified", None)
    if res["ok"]:
        rec.pop("failed", None)
    else:
        rec["failed"] = info["new"]
    save_state(st)
    subj = info["subjects"][0][:80] if info["subjects"] else ""
    more = f" 외 {len(info['subjects']) - 1}개" if len(info["subjects"]) > 1 else ""
    if upd.get("apt"):
        span = f"버전 {_short(info['old'])} → {short}"
        text = f"🛠️ {name} 새 버전으로 업데이트했어요 ({span})" + (f" · {res['detail']}" if res['detail'] else "")
    else:
        span = f"{info['behind']}개 커밋 {_short(info['old'])} → {short}"
        text = f"🛠️ {name} 새 버전으로 업데이트했어요 ({span}): {subj}{more}" + (f" · {res['detail']}" if res['detail'] else "")
    if res["ok"]:
        return {"name": name, "kind": "done", "text": text, "detail": res["detail"]}
    back = " - 이전 버전으로 되돌렸어요" if res["rolled_back"] else " - 되돌리지 못했어요, 확인이 필요해요"
    return {"name": name, "kind": "failed", "text": f"⚠️ {name} 업데이트 실패 ({span}): {res['detail'][:160]}{back}",
            "detail": res["detail"]}


def load_state() -> dict:
    with _state_lock:
        try:
            with open(STATE_PATH, encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

def save_state(st: dict):
    with _state_lock:
        tmp = STATE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=1)
        os.replace(tmp, STATE_PATH)

def check_all(apps: list[dict], now: datetime | None = None, port: int = 8770, force_name: str | None = None) -> list[dict]:
    now = now or datetime.now()
    results = []
    for a in apps:
        if not _cfg(a):
            continue
        if force_name and a["name"] != force_name:
            continue
        try:
            res = step_app(a, now, port, force=(a["name"] == force_name))
            if res: results.append(res)
        except Exception as e:  # noqa: BLE001
            print(f"[업데이트] {a['name']} 처리 오류: {type(e).__name__}: {e}")
    return results

def notify_results(results: list[dict], add_event=None, notify=None):
    for r in results:
        if add_event:
            icon = r["text"].split(" ")[0][:4]
            add_event({"from": r["name"], "to": SECRETARY_NAME, "kind": "cron_done", "icon": icon, "say": r["text"]})
    if notify and results:
        notify([r["text"] for r in results], f"🛠️ 앱 업데이트 · {datetime.now():%H:%M}")

def start(load_apps, add_event=None, notify=None, port=8770) -> bool:
    if not ENABLED: return False
    def _loop():
        time.sleep(90)
        while True:
            try:
                notify_results(check_all(load_apps(), port=port), add_event, notify)
            except Exception as e:  # noqa: BLE001
                print(f"[업데이트] 루프 오류: {type(e).__name__}: {e}")
            time.sleep(CHECK_MIN * 60)
    threading.Thread(target=_loop, name="village-updater", daemon=True).start()
    print(f"[업데이트] 자동 업데이트 켜짐 ({CHECK_MIN}분마다, 시간대 {HOURS or '아무 때나'})")
    return True

def status_lines(apps: list) -> list:
    st = load_state().get("apps", {})
    out = []
    for a in apps:
        u = _cfg(a)
        if not u:
            continue
        r = st.get(a["name"], {})
        last = (r.get("history") or [{}])[-1]
        loc = u.get('dir') or ('apt ' + u.get('apt', ''))
        out.append(f"{a['name']}: {loc} · 밀린 커밋 {r.get('behind', '?')} · 확인 {r.get('checked', '-')}"
                   + (f" · 보류: {r['held']}" if r.get("held") else "")
                   + (f" · 마지막 {last.get('at')} {'성공' if last.get('ok') else '실패'}" if last else ""))
    return out


if __name__ == "__main__":
    import sys
    import appsource
    args = sys.argv[1:]
    cmd = args[0] if args else "check"
    if cmd == "run" and len(args) >= 2:
        path = args[2] if len(args) > 2 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "apps.json")
        apps = appsource.load_apps(path)
        res = check_all(apps, force_name=args[1])
        print("\n".join(r["text"] for r in res) or "할 일 없음 (이미 최신이거나 이름이 없음)")
    else:
        path = args[1] if len(args) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "apps.json")
        apps = appsource.load_apps(path)
        now = datetime.now()
        for a in apps:
            u = _cfg(a)
            if not u:
                continue
            i = inspect(a)
            if "error" in i:
                print(f"{a['name']}: 오류 {i['error']}")
                continue
            if u.get("apt"):
                print(f"{a['name']}: apt {u['apt']} · 버전 {i['old']} → {i['new']}")
            else:
                m = MANUAL_RE.search(i["log"] + "\n" + i["notes"])
                print(f"{a['name']}: 밀린 커밋 {i['behind']} · 로컬 커밋 {i['ahead']} · 로컬 수정 {'있음' if i['dirty'] else '없음'}"
                      f" · 시간대 {'안' if in_hours(now, u.get('hours', HOURS)) else '밖'}"
                      f" · 사용 중 {busy(u.get('idle') or [], _i('PROXMOX_VILLAGE_PORT', 8770)) or '-'}"
                      + (f" · 수동 작업 표시: {m.group(0)}" if m else ""))
        for ln in status_lines(apps):
            print("  " + ln)
