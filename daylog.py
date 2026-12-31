#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""주민별 하루 로그. 주민이 한 일을 data/daylog/YYYY-MM-DD/<주민>.log 에 한 줄씩 남긴다.

  15:20:11 [시작] plex01에서 일 시작할게요!

마을이 다시 켜지면 최근 로그를 읽어 시작만 하고 끝나지 않은 일을 찾아 이어받는다(근거는 로그 파일뿐이다).
완료 보고가 OPEN_TTL 안에 안 오면 [확인필요]로 닫는다. 메인 마을 한 곳에서만 켠다: PROXMOX_VILLAGE_DAYLOG=1

  python3 daylog.py                    주민별 마지막 기록과 끝나지 않은 일
  python3 daylog.py "BOA" [2026-12-27]  그 주민의 로그
  python3 daylog.py --test             자체 시험
"""
import json
import os
import re
import sys
import threading
import time
import urllib.request

import chain
import runbook

DIR = os.path.join(runbook.DATA, "daylog")
ENABLED = os.getenv("PROXMOX_VILLAGE_DAYLOG", "0").strip().lower() in ("1", "true", "yes")
try:
    KEEP_DAYS = max(3, int(os.getenv("PROXMOX_VILLAGE_DAYLOG_DAYS", "").strip() or 90))
except ValueError:
    KEEP_DAYS = 90
OPEN_TTL = 6 * 3600
EVERY = 45                       # 감시 간격(초). 이웃 마을의 이벤트는 2분만 남으므로 그보다 짧게
DAY = re.compile(r"\d{4}-\d\d-\d\d")
LINE = re.compile(r"(\d\d:\d\d:\d\d) \[(\S+)\] (.*)")

_lock = threading.RLock()
_last = {}                       # 주민 → (ts, 종류, 내용)
_open = {}                       # 주민 → [(시작 ts, 내용)] 아직 안 끝난 일


def _day(ts):
    return time.strftime("%Y-%m-%d", time.localtime(ts))


def _hm(ts):
    return time.strftime("%H:%M", time.localtime(ts))


def _note(name, ts, kind, text):
    _last[name] = (ts, kind, text)
    if kind == "시작":
        _open.setdefault(name, []).append((ts, text))
    elif kind in ("완료", "실패", "확인필요") and _open.get(name):
        _open[name].pop(0)
        if not _open[name]:
            del _open[name]


def write(name, kind, text, ts=None):
    name = runbook.safe(name)
    text = re.sub(r"\s*[\r\n]+\s*", " / ", str(text or "").strip())[:600]
    if not ENABLED or not name or not text:
        return
    ts = ts or time.time()
    with _lock:
        _note(name, ts, kind, text)
        try:
            folder = os.path.join(DIR, _day(ts))
            os.makedirs(folder, mode=0o700, exist_ok=True)
            fd = os.open(os.path.join(folder, name + ".log"), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write("%s [%s] %s\n" % (time.strftime("%H:%M:%S", time.localtime(ts)), kind, text))
        except OSError as e:
            print(f"[daylog] 기록 실패: {type(e).__name__}", flush=True)


def _rows(day, name):
    """그날 로그 → [(ts, 종류, 내용)]"""
    out = []
    try:
        with open(os.path.join(DIR, day, name + ".log"), encoding="utf-8", errors="replace") as f:
            for line in f:
                m = LINE.fullmatch(line.rstrip("\n"))
                if m:
                    out.append((time.mktime(time.strptime(day + " " + m[1], "%Y-%m-%d %H:%M:%S")), m[2], m[3]))
    except (OSError, ValueError):
        pass
    return out


def days():
    try:
        return sorted((d for d in os.listdir(DIR) if DAY.fullmatch(d)), reverse=True)
    except OSError:
        return []


def _names(day):
    try:
        return sorted(f[:-4] for f in os.listdir(os.path.join(DIR, day)) if f.endswith(".log"))
    except OSError:
        return []


def load(now=None):
    """최근 3일 로그로 마지막 기록과 끝나지 않은 일을 다시 만든다. 가장 최근 기록 시각을 돌려준다."""
    since = _day((now or time.time()) - 2 * 86400)
    with _lock:
        _last.clear()
        _open.clear()
        for day in sorted(d for d in days() if d >= since):
            for name in _names(day):
                for row in _rows(day, name):
                    _note(name, *row)
        return max((x[0] for x in _last.values()), default=0)


def resume(now=None, secretary="비서"):
    """마을이 켜질 때 한 번. 이전 로그를 읽어 어디까지 했는지 이어받는다."""
    now = now or time.time()
    with _lock:
        last = load(now)
        expire(now)
        todo = [(n, t, s) for n, jobs in _open.items() for t, s in jobs]
        if not last:
            say = "하루 로그를 시작했어요."
        else:
            say = "마을이 다시 켜졌어요. 마지막 기록 %s %s(%d분 전)" % (_day(last)[5:], _hm(last), max(0, now - last) // 60)
            say += ", 이어받은 일 %d건: %s." % (len(todo), ", ".join("%s(%s 시작)" % (n, _hm(t)) for n, t, _ in todo)) if todo \
                else ", 하다 만 일은 없어요."
        for n, t, s in todo:
            write(n, "이어받기", "마을이 다시 켜졌어요. %s에 시작한 일이 아직 끝나지 않았어요: %s" % (_hm(t), s), now)
        write(secretary, "이어받기", say, now)
    return say


def expire(now=None):
    now = now or time.time()
    with _lock:
        for n, t, s in [(n, t, s) for n, jobs in _open.items() for t, s in jobs if now - t > OPEN_TTL]:
            write(n, "확인필요", "%s에 시작한 일의 완료 보고가 오지 않았어요: %s" % (_hm(t), s), now)


def _service_owner(say):
    """'⛔ 텔레그램 자동 올리기 응답 없음…' → 담당 주민. 가장 긴 이름이 맞는 것을 고른다."""
    words, found = say.split()[1:6], ""
    for i in range(1, len(words) + 1):
        found = runbook.owner(" ".join(words[:i])) or found
    return found


def on_event(ev, secretary="비서"):
    """마을 이벤트 하나를 주민 로그로."""
    kind, who, say, ts = ev.get("kind"), str(ev.get("from") or ""), str(ev.get("say") or ""), ev.get("ts")
    if who.startswith("📮"):
        say, who = who + " " + say, secretary
    if kind == "life":
        for x in ev.get("lines") or []:
            write(x.get("who"), "말", x.get("say"), ts)
        return
    if ev.get("source") == chain.SOURCE:                   # 지휘 체계로 전한 말: 본인 기록과 겹치지 않게 전달·지시로만
        to = str(ev.get("to") or "")
        if kind == "relay" and ev.get("icon") == "📣":
            write(who, "지시", "(%s에게) %s" % (to, say), ts)
        elif kind == "ops_note" or runbook.boss(who) == secretary and say.startswith(("서버 상태",)) or " 보고입니다. " in say:
            write(who, "전달", "(%s에게) %s" % (to, say), ts)
        return
    if kind == "cron_start":
        write(who, "시작", say or "일을 시작했어요", ts)
    elif kind == "cron_done":
        if runbook.safe(who) in _open:
            write(who, "실패" if ev.get("icon") == "⚠️" or "실패했" in say else "완료", say or "일을 마쳤어요", ts)
        else:
            write(who, "보고", say, ts)                    # 시작 보고 없이 말만 전한 것(village-tell 등)
    elif kind in ("ask", "narrate"):
        to = str(ev.get("to") or "")
        write(who, "말", ("(%s에게) " % to if to else "") + say, ts)
    else:
        write(who, "보고", say, ts)
    if kind == "ops_note" and say[:1] in "⛔🔧⚠✅🧯🐢":
        n = _service_owner(say)
        if n:
            write(n, "조치" if say[0] == "🔧" else "상태", say.splitlines()[0], ts)


# ---- 감시: 켜짐·꺼짐, 일하는 중, 경보 단계 ---------------------------------------
def watch_step(apps, directive, st, now=None):
    """직전 상태(st)와 견줘 바뀐 것만 남긴다. 처음 보는 주민은 기억만 한다."""
    seen, known = set(), st.setdefault("apps", {})
    for a in apps:
        n = str(a.get("name") or "")
        if not n:
            continue
        seen.add(n)
        new = {"run": bool(a.get("running")), "live": a.get("live") if isinstance(a.get("live"), bool) else None}
        old = known.get(n)
        if old:
            if old.get("miss", 0) >= 3:
                write(n, "상태", "다시 보여요", now)
            if old["run"] != new["run"]:
                write(n, "상태", "켜졌어요" if new["run"] else "꺼졌어요", now)
            if new["live"] is None:
                new["live"] = old["live"]                  # 잠깐 못 읽은 것은 바뀐 게 아니다
            elif new["live"] != old["live"] and (new["live"] or old["live"]):
                title = a.get("live_title")
                write(n, "상태", ("일하는 중이에요" + (": %s" % title if title else "")) if new["live"] else "하던 일을 마쳤어요", now)
        known[n] = new
    for n, old in known.items():
        if n not in seen:
            old["miss"] = min(4, old.get("miss", 0) + 1)
            if old["miss"] == 3:
                write(n, "상태", "보이지 않아요(꺼졌거나 이웃 마을과 끊김)", now)
    to = (directive or {}).get("stage_to")
    if to is not None:
        if st.get("stage") is not None and st["stage"] != to:
            write("zeeps", "상태", "경보 %s단계 → %s단계: %s" % (st["stage"], to, directive.get("reason") or ""), now)
        st["stage"] = to


def load_state():
    try:
        with open(os.path.join(DIR, "state.json"), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) and isinstance(d.get("apps"), dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(st):
    p = os.path.join(DIR, "state.json")
    try:
        os.makedirs(DIR, mode=0o700, exist_ok=True)
        with open(p + ".tmp", "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False)
        os.replace(p + ".tmp", p)
    except OSError as e:
        print(f"[daylog] 상태 저장 실패: {type(e).__name__}", flush=True)


def prune(now=None):
    """KEEP_DAYS 지난 날짜 폴더의 .log 만 지우고, 비었으면 폴더도 지운다."""
    limit = _day((now or time.time()) - KEEP_DAYS * 86400)
    for d in days():
        if d < limit:
            try:
                for n in _names(d):
                    os.remove(os.path.join(DIR, d, n + ".log"))
                os.rmdir(os.path.join(DIR, d))
            except OSError:
                pass


def _peer_events(url):
    with urllib.request.urlopen(url + "/api/events", timeout=4) as r:
        return json.loads(r.read().decode("utf-8", "replace")).get("events") or []


def _loop(apps, directive, peers, secretary, raise_up=None):
    st, sent, seen, day = load_state(), None, {}, ""
    while True:
        try:
            now = time.time()
            for url in peers:                              # 이웃 마을 주민의 말은 여기로 오지 않으므로 가져온다
                try:
                    for ev in _peer_events(url):
                        dup = not sent and int(ev.get("ts", 0)) <= _last.get(str(ev.get("from")), (0,))[0]   # 재시작 전에 적은 것
                        if ev.get("id") and ev["id"] not in seen and not dup:
                            on_event(ev, secretary)
                            if raise_up and chain.wants(ev):               # 이웃 마을 주민의 경보도 체계대로. 디스코드에는 이웃이 이미 보냈다
                                chain.up(ev["from"], ev.get("say"), ev.get("icon"), raise_up, share=False)
                            seen[ev["id"]] = now
                except (OSError, ValueError):
                    pass
            seen = {k: t for k, t in seen.items() if now - t < 600}
            snap = apps() or {}
            if snap.get("ok"):
                watch_step(snap.get("apps") or [], directive(), st, now)
                if json.dumps(st, sort_keys=True) != sent:
                    save_state(st)
                    sent = json.dumps(st, sort_keys=True)
            expire(now)
            if _day(now) != day:
                day = _day(now)
                prune(now)
        except Exception as e:  # noqa: BLE001
            print(f"[daylog] 감시 오류: {type(e).__name__}: {e}", flush=True)
        time.sleep(EVERY)


def start(apps, directive, peers=(), secretary="비서", raise_up=None):
    """켜져 있으면 이전 로그를 이어받고 감시를 시작한다. 이어받은 내용을 돌려준다(꺼져 있으면 '')."""
    if not ENABLED:
        return ""
    say = resume(secretary=secretary)
    threading.Thread(target=_loop, args=(apps, directive, list(peers), secretary, raise_up), name="village-daylog", daemon=True).start()
    return say


# ---- 보기 -------------------------------------------------------------------
def read(name, day=""):
    """주민 창의 [일지] 탭."""
    name = runbook.safe(name)
    have = [d for d in days() if name and os.path.isfile(os.path.join(DIR, d, name + ".log"))][:90]
    if not DAY.fullmatch(str(day or "")):
        day = have[0] if have else ""
    rows = _rows(day, name) if day and name else []
    with _lock:
        todo = [{"since": t, "text": s} for t, s in _open.get(name, [])]
    return {"ok": True, "name": name, "day": day, "days": have, "open": todo,
            "lines": [{"t": time.strftime("%H:%M:%S", time.localtime(t)), "kind": k, "text": s} for t, k, s in rows[-1000:]]}


def prompt(name, n=25):
    """대화할 때 '어디까지 했어?'에 답할 수 있게 최근 기록을 붙인다."""
    name = runbook.safe(name)
    if not ENABLED or not name:
        return ""
    now = time.time()
    rows = _rows(_day(now - 86400), name) + _rows(_day(now), name)
    if not rows:
        return ""
    out = ["%s [%s] %s" % (time.strftime("%m-%d %H:%M", time.localtime(t)), k, s[:200]) for t, k, s in rows[-n:]]
    with _lock:
        out += ["아직 안 끝난 일: %s 시작 - %s" % (_hm(t), s[:200]) for t, s in _open.get(name, [])]
    return "[내 최근 기록]\n" + "\n".join(out)


def _selftest():
    import tempfile
    global DIR, ENABLED
    with tempfile.TemporaryDirectory() as d:
        DIR, runbook.DIR, ENABLED = os.path.join(d, "log"), os.path.join(d, "rb"), True
        os.makedirs(runbook.DIR)
        with open(os.path.join(runbook.DIR, "업로더.md"), "w", encoding="utf-8") as f:
            f.write("# 업로더\n별명: 텔레그램 자동 올리기, tgup\n\n## 먼저 할 일\n1. 본다\n\n## 다음\n끝\n")
        assert runbook.owner("TGUP") == "업로더" and runbook.owner("없음") == ""
        assert runbook.hint("tgup") == "담당: 업로더\n먼저 할 일:\n1. 본다"
        assert runbook.safe("../../etc/passwd") == "_._.._etc_passwd" and runbook.text("../업로더") == ""
        now = time.mktime(time.strptime("2026-12-27 12:00:00", "%Y-%m-%d %H:%M:%S"))
        ev = lambda k, who, say, ts, **x: on_event(dict({"kind": k, "from": who, "say": say, "ts": ts}, **x))
        assert resume(now - 9000) == "하루 로그를 시작했어요."
        ev("cron_start", "A", "시작", now - 7200)
        ev("cron_done", "A", "했어요\n둘째 줄", now - 7100, icon="✅")
        ev("cron_start", "B", "복사", now - 3600)
        ev("cron_start", "C", "옛날 일", now - 7 * 3600)
        ev("ops_note", "비서", "⛔ 텔레그램 자동 올리기 응답 없음 - x\n영향", now - 3000)
        ev("ops_note", "비서", "🔧 텔레그램 자동 올리기 응답이 없어 다시 시작했어요", now - 2900)
        ev("relay", "zeeps", "의사 보고입니다. 뜨거워요", now - 80, to="비서", source="chain")
        ev("relay", "비서", "맞춰 주세요", now - 80, to="zeeps", icon="📣", source="chain")
        ev("ops_note", "비서", "⚠️ [의사 → zeeps] 뜨거워요", now - 80, to="모두", source="chain")
        assert read("zeeps")["lines"][0]["kind"] == "전달" and [x["kind"] for x in read("비서")["lines"]][-2:] == ["지시", "전달"]
        os.remove(os.path.join(DIR, "2026-12-27", "zeeps.log"))
        ev("life", "A", "", now - 60, lines=[{"who": "A", "say": "안녕"}, {"who": "B", "say": "응"}])
        assert [x["kind"] for x in read("업로더")["lines"]] == ["상태", "조치"]
        _open.clear(), _last.clear()                        # 재시작한 셈
        say = resume(now)
        assert "이어받은 일 1건: B(11:00 시작)" in say and "1분 전" in say, say
        assert read("A")["lines"][1]["text"] == "했어요 / 둘째 줄" and not read("A")["open"]
        assert read("C")["lines"][-1]["kind"] == "확인필요"
        assert read("B")["lines"][-1]["kind"] == "이어받기" and len(read("B")["open"]) == 1
        _open.clear()
        load(now)                                           # 두 번 켜도 그대로
        assert len(_open["B"]) == 1 and "C" not in _open
        ev("cron_done", "B", "끝", now + 5)
        assert not read("B")["open"] and read("B", "../..")["day"] == "2026-12-27" and not read("")["lines"]
        st = {}
        app = lambda **x: [dict({"name": "P", "running": True}, **x)]
        watch_step(app(live=False), {"stage_to": 1}, st, now)
        assert not read("P")["lines"]
        watch_step(app(live=True, live_title="영화"), {"stage_to": 5, "reason": "메모리"}, st, now)
        watch_step(app(), {}, st, now)
        for _ in range(5):
            watch_step([], {}, st, now)
        watch_step(app(live=False), {}, st, now)
        assert [x["text"] for x in read("P")["lines"]] == ["일하는 중이에요: 영화", "보이지 않아요(꺼졌거나 이웃 마을과 끊김)", "다시 보여요", "하던 일을 마쳤어요"]
        assert read("zeeps")["lines"][0]["text"] == "경보 1단계 → 5단계: 메모리"
        save_state(st)
        assert load_state() == st
        os.makedirs(os.path.join(DIR, "2020-01-01"))
        for n in ("a.log", "남길것.txt"):
            open(os.path.join(DIR, "2020-01-01", n), "w").close()
        prune(now)
        assert os.listdir(os.path.join(DIR, "2020-01-01")) == ["남길것.txt"] and "2026-12-27" in days()
        assert os.stat(os.path.join(DIR, "2026-12-27", "A.log")).st_mode & 0o777 == 0o600
        ENABLED = False
        write("Z", "말", "x", now)
        assert not read("Z")["days"]
    print("ok")


def _main(argv):
    if argv[:1] == ["--test"]:
        return _selftest()
    load()
    if argv:
        r = read(argv[0], argv[1] if len(argv) > 1 else "")
        print("%s %s (기록이 있는 날: %s)" % (r["name"], r["day"] or "기록 없음", ", ".join(r["days"][:10])))
        for x in r["lines"]:
            print("%(t)s [%(kind)s] %(text)s" % x)
        return
    for n, (t, k, s) in sorted(_last.items(), key=lambda x: -x[1][0]):
        print("%s %s  %s [%s] %s" % (_day(t)[5:], _hm(t), n, k, s[:100]))
    for n, jobs in _open.items():
        for t, s in jobs:
            print("아직 안 끝남: %s %s 시작 - %s" % (n, _hm(t), s[:100]))


if __name__ == "__main__":
    _main(sys.argv[1:])
