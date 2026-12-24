"""스캔 현황 — Plex·Shyni 주민 창의 '스캔' 탭 (GET /api/scan?id=…). 읽기만 한다.

apps.json 주민에 scan 을 두면 켜진다 (경로·주소는 그 서버 것):
  Plex : "scan": {"kind": "plex",  "plexmate_db": "/…/plex_mate.db"}      주소·토큰은 같은 주민의 status.http 것을 쓴다
  Shyni: "scan": {"kind": "shyni", "plexmate_db": "/…/plex_mate.db", "token_file": "/…/scan-token",
                  "queue": "/…/shyni-scan-queue", "unit": "shyni-queue", "container": "shyni", "cron": "샤이니"}
라이브러리 이름만 내보내고 파일·폴더 이름은 내보내지 않는다. 성인 보관함(shyni.SKIP 또는 AV)은 이름도 가린다.
조회는 뒤에서 돌고 창에는 마지막 값을 바로 준다 (드라이브가 느려도 창이 멈추지 않게).
"""
import ast
import calendar
import json
import os
import re
import sqlite3
import subprocess
import threading
import time
import urllib.parse
import urllib.request

import cronrun
import shyni

TTL = 15                 # 이보다 새 값이면 다시 조회하지 않는다(초)
NOTE_TTL = 60            # 머리 위 표시용으로 뒤에서 다시 읽는 간격(초)
FIRST_WAIT = 8           # 처음 열 때 기다리는 최대 초
WORKS_TTL = 6 * 3600     # 라이브러리의 작품 폴더 목록을 다시 읽는 간격
_lock = threading.Lock()
_cache = {}              # 주민 이름 -> {"ts", "data", "busy": Event 또는 None}
_works = {}              # 라이브러리 번호 -> (ts, [작품 이름 …] 스캔 순서)
_pos = {}                # (작업) -> 마지막으로 안 진행률. 잠깐 못 찾아도 막대가 사라지지 않게


def safe_name(name):
    name = shyni._text(name, 60)
    low = name.lower()
    hidden = any(s in low for s in shyni.SKIP) or re.search(r"(?<![a-z])av(?![a-z])", low) or "19금" in low
    return "비공개 라이브러리" if hidden else name


def _get(url, headers, timeout=10):
    req = urllib.request.Request(url, headers={**headers, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def _ago(ts, now):
    s = max(0, int(now - ts))
    if s < 90:
        return "방금"
    if s < 5400:
        return f"{s // 60}분 전"
    if s < 36 * 3600:
        return f"{round(s / 3600)}시간 전"
    return f"{round(s / 86400)}일 전"


def _block(title, rows, state="idle", progress=None):
    return {"title": title, "state": state, "progress": progress, "rows": [[str(k), str(v)] for k, v in rows]}


# ---- 새 파일 (PlexMate 스캔 기록) --------------------------------------------
def _new_files(db, col):
    """오늘 들어온 새 파일 스캔. col: status(Plex) 또는 shyni_status"""
    con = sqlite3.connect("file:" + urllib.parse.quote(db) + "?mode=ro", uri=True, timeout=3)
    try:
        rows = con.execute(f"select created_time, completed_time, {col}, status, section_id from scan_item "
                           "where created_time >= date('now','localtime') order by id").fetchall()
    finally:
        con.close()
    if col == "shyni_status":
        rows = [r for r in rows if r[2] != "SKIP"]
    fin = [r for r in rows if str(r[2] or "").startswith("FINISH") and "NOT_FIND" not in str(r[2]) and r[2] != "FINISH_TIMEOVER"]
    bad = [r for r in rows if "NOT_FIND" in str(r[2]) or r[2] in ("NOT_EXIST", "FINISH_TIMEOVER", "FAIL", "ERROR")]
    wait = len(rows) - len(fin) - len(bad)
    out = [("오늘", f"{len(rows)}건 중 {len(fin)}건 반영" + (f", {wait}건 대기" if wait else ""))]
    if bad:
        out.append(("반영 안 됨", f"{len(bad)}건 (라이브러리에 없는 폴더 등)"))
    done = [str(r[1])[11:16] for r in fin if r[1]]
    if done:
        out.append(("마지막 반영", max(done)))
    return _block("새 파일", out, "run" if wait else "idle")


def _new_files_safe(cfg, col):
    if not cfg.get("plexmate_db"):
        return []
    try:
        return [_new_files(str(cfg["plexmate_db"]), col)]
    except sqlite3.Error:
        return [_block("새 파일", [("기록", "읽지 못했어요")], "warn")]


# ---- Plex --------------------------------------------------------------------
def plex(entry, cfg, now):
    http = (entry.get("status") or {}).get("http") or {}
    u = urllib.parse.urlsplit(str(http.get("url") or ""))
    base, headers = f"{u.scheme}://{u.netloc}", dict(http.get("headers") or {})
    libs = _get(base + "/library/sections", headers)["MediaContainer"].get("Directory") or []
    acts = _get(base + "/activities", headers)["MediaContainer"].get("Activity") or []
    names = {str(x.get("key")): safe_name(x.get("title")) for x in libs}
    rows, prog = [], None
    for a in acts:
        kind = str(a.get("type") or "")
        if not kind.startswith("library."):
            continue
        sec = names.get(str((a.get("Context") or {}).get("librarySectionID") or ""), "라이브러리")
        p = a.get("progress")
        p = p if isinstance(p, (int, float)) and 0 < p <= 100 else None
        prog = p if prog is None else prog
        rows.append(("스캔 중" if kind == "library.update.section" else "정보 갱신 중", sec + (f" · {int(p)}%" if p else "")))
    busy = {str(x.get("key")) for x in libs if x.get("refreshing")}
    if not rows:
        rows = [("스캔 중", names[k]) for k in sorted(busy)]
    out = [_block("지금", rows[:6] or [("상태", "스캔하는 라이브러리가 없어요")], "run" if rows else "idle", prog)]
    out += _new_files_safe(cfg, "status")
    last = sorted((x for x in libs if x.get("scannedAt")), key=lambda x: -int(x["scannedAt"]))
    shown = [(safe_name(x.get("title")), _ago(int(x["scannedAt"]), now)) for x in last]
    shown = [x for x in shown if x[0] != "비공개 라이브러리"][:6]
    out.append(_block("라이브러리 전체 스캔", shown or [("기록", "없음")]))
    return out


# ---- Shyni -------------------------------------------------------------------
def _norm(s):
    return re.sub(r"[\W_]+", "", re.sub(r"\s*[(\[]\d{4}.*", "", s)).lower()


def queue_state(folder, log_text, since):
    """(순서 목록, 끝난 번호, 이번 실행에서 실패한 이름). 순서는 queue.py 의 GENERAL + ADULT 에서 읽는다(실행하지 않음)"""
    order = []
    with open(os.path.join(folder, "queue.py"), encoding="utf-8") as f:
        for node in ast.parse(f.read()).body:
            if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in ("GENERAL", "ADULT"):
                order += ast.literal_eval(node.value)
    try:
        with open(os.path.join(folder, "done.json"), encoding="utf-8") as f:
            done = {int(k) for k in json.load(f)}
    except (OSError, ValueError):
        done = set()
    failed = {}
    for m in re.finditer(r"^(\d\d-\d\d \d\d:\d\d) (.+?): (failed|cancelled|확인 실패) \(", log_text, re.M):
        if m[1] >= since:
            failed[m[2]] = m[1]
    return order, done, failed


def _unit_since(unit):
    p = subprocess.run(["systemctl", "show", unit, "-p", "ActiveState", "-p", "ActiveEnterTimestampMonotonic"],
                       capture_output=True, text=True, timeout=5)
    d = dict(x.split("=", 1) for x in p.stdout.splitlines() if "=" in x)
    if d.get("ActiveState") != "active":
        return None
    with open("/proc/uptime") as f:
        up = float(f.read().split()[0])
    return time.time() - up + int(d.get("ActiveEnterTimestampMonotonic") or 0) / 1e6


def _probes(container, minutes):
    p = subprocess.run(["docker", "logs", "--since", f"{minutes}m", container], capture_output=True, text=True,
                       errors="replace", timeout=15)
    return re.findall(r"^\[probe:(.+?)\] method", p.stdout + "\n" + p.stderr, re.M)


class InfoSync:
    """파일 분석 뒤의 '작품 정보 받기' 단계. 시작 줄에 작품 번호가 모두 적히고, 한 편이 끝날 때마다 한 줄씩 남는다"""
    START = re.compile(r"\[auto_sync\]\S* ▶ start\s+library_id=(\d+) (show|movie)_ids=\{([\d, ]+)\}")
    ONE = re.compile(r"\[auto_sync\]\S* (show|movie)_id=(\d+) → status=")
    END = re.compile(r"\[auto_sync\](\S*) ✓ done\s+synced=\d+/(\d+)")

    def __init__(self):
        self.jobs = {}       # 라이브러리 번호 -> {"kind", "ids", "done": {번호: 시각}, "ts", "end"}
        self.last = ""       # 마지막으로 읽은 줄의 시각. 다음에는 여기부터 읽는다

    def feed(self, line):
        ts, _, text = line.partition(" ")
        if not re.match(r"\d{4}-\d\d-\d\dT", ts) or ts < self.last:
            return
        self.last = ts
        m = self.START.search(text)
        if m:
            lib, ids, old = int(m[1]), {int(x) for x in m[3].split(",") if x.strip()}, self.jobs.get(int(m[1]))
            # 새 파일 한두 개짜리가 끼어들어도 진행 중인 큰 목록을 지우지 않는다
            if not old or old["end"] or len(ids) >= len(old["ids"]) - len(old["done"]):
                if not old or old["ts"] != ts:
                    self.jobs[lib] = {"kind": m[2], "ids": ids, "done": {}, "ts": ts, "end": False}
            return
        m = self.ONE.search(text)
        if m:
            for j in self.jobs.values():
                if j["kind"] == m[1] and int(m[2]) in j["ids"]:
                    j["done"].setdefault(int(m[2]), ts)
            return
        m = self.END.search(text)
        if m:
            kind = "movie" if "movie" in m[1] else "show"
            for j in self.jobs.values():
                if j["kind"] == kind and len(j["ids"]) == int(m[2]):
                    j["end"] = True

    def state(self, lib, now):
        """(끝난 수, 전체 수, 최근 10분에 끝난 수). 그 단계가 아니면 None"""
        j = self.jobs.get(lib)
        if not j or j["end"] or len(j["done"]) >= len(j["ids"]):
            return None
        recent = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now - 600))
        return len(j["done"]), len(j["ids"]), sum(t >= recent for t in j["done"].values())

    def read(self, container, since):
        """처음엔 since(초)부터, 다음엔 지난번 뒤에 늘어난 기록만 읽는다"""
        p = subprocess.Popen(["docker", "logs", "--timestamps", "--since", self.last or str(int(since)), container],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
        stop = threading.Timer(30, p.kill)
        stop.start()
        try:
            for line in p.stdout:
                if "[auto_sync]" in line:
                    self.feed(line)
        finally:
            stop.cancel()
            p.kill()
            p.stdout.close()
            p.wait()


_info = {}               # (컨테이너, 대기열 시작 시각) -> InfoSync


def _info_state(container, since, lib, now):
    key = (container, int(since // 60))
    s = _info.get(key)
    if s is None:
        _info.clear()
        s = _info[key] = InfoSync()
    s.read(container, max(since, now - 48 * 3600))
    return s.state(lib, now)


def _library_works(sid, paths, now):
    ts, works = _works.get(sid, (0, []))
    if now - ts > WORKS_TTL:
        works = []
        for p in paths:
            works += [_norm(n) for n in sorted(os.listdir(p))]
        _works[sid] = (now, works)
    return works


def position(works, probes):
    """최근에 분석한 파일이 작품 목록의 어디쯤인지 (%). 가운데 값을 써서 다른 스캔이 섞여도 튀지 않게"""
    idx = {n: i for i, n in enumerate(works) if n}
    hit = sorted(idx[n] for n in (_norm(re.split(r"\.(?:E|S)\d", f)[0]) for f in probes[-60:]) if n in idx)
    return round(100 * hit[len(hit) // 2] / len(works)) if hit else None


def _left(minutes):
    return f"{max(1, round(minutes))}분" if minutes < 90 else f"{round(minutes / 60)}시간"


def shyni_blocks(entry, cfg, now):
    with open(str(cfg["token_file"]), encoding="utf-8") as f:
        token = f.read().strip()
    libs = _get(shyni.URL + "/library/sections", {"X-TOKEN": token})["MediaContainer"].get("Directory") or []
    title = {int(x["key"]): str(x.get("title") or "") for x in libs}
    try:
        with open(shyni.SCANLOG, encoding="utf-8", errors="replace") as f:
            log = f.read()[-60000:]
    except OSError:
        log = ""
    out = []
    since = _unit_since(str(cfg.get("unit") or "shyni-queue"))
    if cfg.get("queue"):
        start = time.strftime("%m-%d %H:%M", time.localtime(since)) if since else "99"
        order, done, failed = queue_state(str(cfg["queue"]), log, start)
        left = [s for s in order if s not in done and title.get(s, f"섹션 {s}") not in failed]
        rows, prog = [], None
        if since and left:
            cur, box = left[0], str(cfg.get("container") or "shyni")
            info = _info_state(box, since, cur, now)
            if info:                                   # 파일 분석은 끝났고 작품 정보·포스터를 받는 중
                n, total, recent = info
                prog = int(100 * n / total)
                rows.append(("지금", safe_name(title.get(cur, "")) + " · 작품 정보 받는 중"))
                rows.append(("진행", f"{total}편 중 {n}편 ({prog}%)"))
                rows.append(("속도", f"최근 10분에 {recent}편" + (f", 이 단계는 약 {_left((total - n) / recent * 10)} 남음" if recent else "")))
            else:
                probes = _probes(box, 10)
                try:
                    paths = next(([p["path"] for p in x.get("locations") or []] for x in libs if int(x["key"]) == cur), [])
                    prog = position(_library_works(cur, paths, now), probes)
                except OSError:
                    pass
                if prog is None:
                    prog = _pos.get(cur)
                else:
                    _pos.clear()
                    _pos[cur] = prog
                rows.append(("지금", safe_name(title.get(cur, "")) + (f" · 약 {prog}%" if prog is not None else "")))
                rows.append(("속도", f"최근 10분에 파일 {len(probes)}개" if probes else "최근 10분 동안 분석한 파일이 없어요"))
        elif not since:
            rows.append(("상태", "모두 끝났어요" if order and len(done) >= len(order) else "멈춰 있어요"))
        rows.append(("라이브러리", f"{len(order)}개 중 {len(done)}개 끝남, {max(0, len(left) - (1 if since else 0))}개 대기"))
        rows += [("실패", f"{safe_name(n)} ({t})") for n, t in list(failed.items())[-4:]]
        out.append(_block("전체 스캔", rows, "run" if since else "warn" if (left or failed) else "idle", prog))
    out += _new_files_safe(cfg, "shyni_status")
    running = bool(cfg.get("cron")) and cronrun.running(str(cfg["cron"]))
    m = re.findall(r"^(라이브러리 \d+개 스캔.*)$", log, re.M)
    when = re.findall(r"^(\d\d-\d\d \d\d:\d\d) .*: completed .*\n(?=라이브러리 \d+개 스캔)", log, re.M)
    out.append(_block("매일 새벽 스캔", [("지금", "스캔하는 중")] * running + [
        ("마지막", when[-1] if when else "기록 없음")] + ([("결과", shyni._text(m[-1], 80))] if m else []), "run" if running else "idle"))
    return out


KINDS = {"plex": plex, "shyni": shyni_blocks}


def _collect(entry):
    cfg, now = entry["scan"], time.time()
    try:
        return {"ok": True, "ts": now, "blocks": KINDS[cfg["kind"]](entry, cfg, now)}
    except Exception as e:  # noqa: BLE001 - 주소·경로가 섞일 수 있어 종류만 알린다
        return {"ok": False, "ts": now, "error": f"스캔 현황을 읽지 못했어요 ({type(e).__name__})"}


def enabled(entry):
    s = (entry or {}).get("scan")
    return isinstance(s, dict) and s.get("kind") in KINDS


def note(entry):
    """머리 위에 띄울 짧은 말. 뒤에서 1분마다 새로 읽은 값을 쓰고, 오래된 값이면 비운다"""
    c = _refresh(entry, NOTE_TTL)
    d = c["data"]
    if not d or not d.get("ok") or time.time() - c["ts"] > 5 * NOTE_TTL:
        return ""
    for b in d["blocks"]:
        if b["state"] == "run" and b["title"] in ("지금", "전체 스캔", "매일 새벽 스캔"):
            return "스캔 중" + (f" · 약 {round(b['progress'])}%" if b["progress"] is not None else "")
    return ""


def _refresh(entry, ttl):
    key = str(entry.get("name"))
    with _lock:
        c = _cache.setdefault(key, {"ts": 0, "data": None, "busy": None})
        if c["busy"] is None and time.time() - c["ts"] > ttl:
            c["busy"] = ev = threading.Event()

            def go():
                data = _collect(entry)
                with _lock:
                    c.update(ts=time.time(), data=data, busy=None)
                ev.set()
            threading.Thread(target=go, daemon=True).start()
    return c


def get(entry):
    c = _refresh(entry, TTL)
    ev = c["busy"]
    if ev is not None:
        ev.wait(FIRST_WAIT if c["data"] is None else 2)
    return c["data"] or {"ok": False, "error": "조회하는 중이에요. 잠시 뒤 다시 보여 드릴게요"}


if __name__ == "__main__":
    s, T = InfoSync(), "2026-12-24T04:%02d:00.1Z "
    s.feed(T % 1 + "[auto_sync] ▶ start library_id=6 show_ids={1, 2, 3, 4}\n")
    s.feed(T % 2 + "[auto_sync] show_id=1 → status=matched code=K ep_updated=2\n")
    s.feed(T % 3 + "[auto_sync] ▶ start library_id=6 show_ids={9}\n")                 # 끼어든 새 파일 하나
    s.feed(T % 4 + "[auto_sync] show_id=9 → status=matched code=K ep_updated=1\n")
    s.feed(T % 4 + "[auto_sync] ✓ done  synced=1/1\n")
    s.feed(T % 5 + "[auto_sync] show_id=2 → status=error code=K ep_updated=None\n")
    s.feed(T % 5 + "[auto_sync] show_id=2 → status=error code=K ep_updated=None\n")   # 이어 읽을 때 겹친 줄
    now = calendar.timegm((2026, 12, 24, 4, 14, 0))
    assert s.state(6, now) == (2, 4, 1), s.state(6, now)
    assert s.state(8, now) is None
    s.feed(T % 6 + "[auto_sync][movie] ▶ start library_id=8 movie_ids={3, 7}\n")
    s.feed(T % 6 + "[auto_sync][movie] movie_id=3 → status=matched code=K\n")
    assert s.state(8, now)[:2] == (1, 2) and s.state(6, now)[0] == 2                   # 영화 번호와 작품 번호는 따로
    s.feed(T % 7 + "[auto_sync] ✓ done  synced=4/4\n")
    assert s.state(6, now) is None and s.state(8, now)
    assert (_left(33.2), _left(200), _left(0.1)) == ("33분", "3시간", "1분")
    print("ok")
