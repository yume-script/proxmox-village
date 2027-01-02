"""과열 대응 설정·현황 (마을 의사 [과열] 탭). 실제로 멈추고 켜는 일은 호스트 village-cooling 이 1분마다 한다.

여기서는 data/cooling.json(호스트가 쓴 현황)을 읽고 data/cooling-set.json(설정)을 쓸 뿐이다. 멈출 수 있는 앱의 목록은 호스트에 고정돼 있다."""
import json
import os
import threading
import time

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
LIMITS = (85, 90, 93)
_lock = threading.Lock()


def _read(name):
    try:
        with open(os.path.join(DATA, name), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def view():
    now, want = _read("cooling.json"), _read("cooling-set.json")
    if not now:
        return {"ok": False, "error": "호스트의 과열 대응이 아직 설치되지 않았어요"}
    allow = {**(now.get("allow") or {}), **(want.get("allow") or {})}
    return {"ok": True, **now, "on": want.get("on", False), "limit": want.get("limit", now.get("limit")), "allow": allow,
            "limits": LIMITS, "fresh": time.time() - now.get("at", 0) < 600}


def update(d):
    """{on} · {limit} · {allow: {key: bool}} · {resume: true} 중 온 것만 바꾼다"""
    with _lock:
        cur, keys = _read("cooling-set.json"), {a.get("key") for a in _read("cooling.json").get("apps", [])}
        if isinstance(d.get("on"), bool):
            cur["on"] = d["on"]
        if d.get("limit") in LIMITS:
            cur["limit"] = d["limit"]
        if isinstance(d.get("allow"), dict):
            cur["allow"] = {**(cur.get("allow") or {}), **{k: v for k, v in d["allow"].items() if k in keys and isinstance(v, bool)}}
        if d.get("resume") is True:
            cur["resume"] = time.time()
        path = os.path.join(DATA, "cooling-set.json")
        try:
            os.makedirs(DATA, exist_ok=True)
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                json.dump(cur, f, ensure_ascii=False)
            os.replace(path + ".tmp", path)
        except OSError:
            return {"ok": False, "error": "설정을 저장하지 못했어요"}
    return view()
