#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""며칠 이어지는 주민 이야기(life.py 가 쓴다). 두 사람과 거드는 한 사람이 장면 3~4개를 몇 시간~하루 간격으로 나눈다.

한 번에 MAX_ACTIVE 개까지. 장면이 네 번 실패하거나 열흘이 지나면 조용히 접는다.
기록: data/life_stories.json (이 컴퓨터 안에만). `python3 lifestory.py` 로 진행 중인 이야기를 본다.
"""
import json
import os
import random
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.join(os.getenv("PROXMOX_VILLAGE_DATA", "").strip() or os.path.join(HERE, "data"), "life_stories.json")
MAX_ACTIVE, START_GAP = 2, 20 * 3600
KINDS = (
    {"title": "오해와 화해", "beats": [
        {"who": "ab", "guide": "{a}와 {b}가 사소한 말뜻을 다르게 받아들여 서먹해진다", "mood": "다툼", "wait": (5*3600, 12*3600)},
        {"who": "bc", "guide": "{b}가 {c}에게 서운했던 마음과 오해를 솔직히 털어놓는다", "mood": "보통", "wait": (6*3600, 16*3600)},
        {"who": "ac", "guide": "{c}가 {a}에게 누구 탓을 하지 않고 넌지시 상황을 전한다", "mood": "보통", "wait": (5*3600, 18*3600)},
        {"who": "ab", "guide": "{a}와 {b}가 서로의 마음을 확인하고 조심스럽게 화해한다", "mood": "화해", "wait": (5*3600, 20*3600)}]},
    {"title": "깜짝 선물", "beats": [
        {"who": "ab", "guide": "{a}와 {b}가 서로에게 어울릴 작은 선물을 생각한다", "mood": "좋음", "wait": (5*3600, 12*3600)},
        {"who": "bc", "guide": "{b}가 {c}와 선물을 준비하며 들키지 않게 의논한다", "mood": "좋음", "wait": (6*3600, 16*3600)},
        {"who": "abc", "guide": "세 사람이 모여 서로 준비한 작은 선물을 건넨다", "mood": "좋음", "wait": (5*3600, 20*3600)}]},
    {"title": "작은 내기", "beats": [
        {"who": "ab", "guide": "{a}와 {b}가 재미있는 작은 내기를 정한다", "mood": "티격", "wait": (5*3600, 12*3600)},
        {"who": "ac", "guide": "{a}가 {c}에게 내기를 잘해 볼 요령을 묻는다", "mood": "좋음", "wait": (6*3600, 16*3600)},
        {"who": "abc", "guide": "세 사람이 모여 결과를 확인하고 웃으며 다음 약속을 한다", "mood": "좋음", "wait": (5*3600, 20*3600)}]},
    {"title": "잃어버린 물건 찾기", "beats": [
        {"who": "ab", "guide": "{a}가 소중한 물건을 못 찾아 {b}에게 함께 찾아 달라고 한다", "mood": "보통", "wait": (5*3600, 12*3600)},
        {"who": "bc", "guide": "{b}와 {c}가 물건을 마지막으로 본 곳을 떠올린다", "mood": "좋음", "wait": (6*3600, 16*3600)},
        {"who": "abc", "guide": "세 사람이 힘을 모아 물건을 찾고 서로 고마워한다", "mood": "좋음", "wait": (5*3600, 20*3600)}]},
    {"title": "함께 배우는 취미", "beats": [
        {"who": "ab", "guide": "{a}가 좋아하는 취미를 {b}에게 알려 준다", "mood": "좋음", "wait": (5*3600, 12*3600)},
        {"who": "bc", "guide": "{b}가 {c}와 함께 연습하며 자기만의 방법을 찾는다", "mood": "좋음", "wait": (6*3600, 16*3600)},
        {"who": "abc", "guide": "세 사람이 함께 취미를 나누고 서로의 솜씨를 칭찬한다", "mood": "좋음", "wait": (5*3600, 20*3600)}]},
    {"title": "마을 잔치 준비", "beats": [
        {"who": "ab", "guide": "{a}와 {b}가 마을에 어울릴 잔치 분위기를 상상한다", "mood": "좋음", "wait": (5*3600, 12*3600)},
        {"who": "ac", "guide": "{a}와 {c}가 잔치에 둘 작은 장식을 함께 만든다", "mood": "좋음", "wait": (6*3600, 16*3600)},
        {"who": "abc", "guide": "세 사람이 준비한 것을 모아 즐거운 잔치를 연다", "mood": "좋음", "wait": (5*3600, 20*3600)}]},
)
_lock = threading.RLock()

def _empty():
    return {"active": [], "last_start": 0.0, "recent": []}

def _load():
    try:
        with open(FILE, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("active"), list):
            ok = [s for s in d["active"] if 0 <= s["kind"] < len(KINDS) and 0 <= s["step"] < len(KINDS[s["kind"]]["beats"])]
            return {"active": ok, "last_start": float(d.get("last_start") or 0), "recent": list(d.get("recent") or [])[-3:]}
    except FileNotFoundError:
        pass
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        try:
            os.replace(FILE, FILE + ".bad")
        except OSError:
            pass
    return _empty()

_state = _load()

def _save():
    try:
        os.makedirs(os.path.dirname(FILE), mode=0o700, exist_ok=True)
        with open(FILE + ".tmp", "w", encoding="utf-8") as f:
            json.dump(_state, f, ensure_ascii=False)
        os.replace(FILE + ".tmp", FILE)
    except OSError as e:
        print("[life] 이야기 저장 실패: %s" % type(e).__name__)

def prune(res, now=None):
    now = time.time() if now is None else now
    with _lock:
        old = len(_state["active"])
        _state["active"] = [s for s in _state["active"] if now - s["started"] < 10*86400
                            and all(n in res for n in (s["a"], s["b"], s["c"]))]
        if len(_state["active"]) != old:
            _save()

def maybe_start(names, res, now=None):
    import bonds
    now = time.time() if now is None else now
    with _lock:
        if len(_state["active"]) >= MAX_ACTIVE or now - _state["last_start"] < START_GAP:
            return None
        used = {n for s in _state["active"] for n in (s["a"], s["b"], s["c"])}
        pairs = [(a, b, bonds.get(a, b, res, now)["score"]) for i, a in enumerate(names) for b in names[i+1:]
                 if a not in used and b not in used and bonds.get(a, b, res, now)["score"] >= 35]
        if not pairs:
            return None
        a, b, _ = random.choice(pairs)
        candidates = [n for n in names if n not in used and n not in (a, b)]
        if not candidates:
            candidates = [n for n in names if n not in (a, b)]
        if not candidates:
            return None
        c = random.choices(candidates, [max(1, bonds.get(a, n, res, now)["score"] + bonds.get(b, n, res, now)["score"]) for n in candidates])[0]
        recent = _state["recent"] + [s["kind"] for s in _state["active"]]
        kinds = [i for i in range(len(KINDS)) if i not in recent] or list(range(len(KINDS)))
        kind = random.choice(kinds)
        story = {"id": "%x-%x" % (int(now), random.randrange(1 << 24)), "kind": kind, "a": a, "b": b, "c": c,
                 "step": 0, "next": now, "fails": 0, "started": now, "notes": []}
        _state["active"].append(story)
        _state["last_start"] = now
        _state["recent"] = (_state["recent"] + [kind])[-3:]
        _save()
        return dict(story)

def due(names, now=None):
    now = time.time() if now is None else now
    names = set(names)
    with _lock:
        ready = []
        for s in _state["active"]:
            beat = KINDS[s["kind"]]["beats"][s["step"]]
            if s["next"] <= now and {s[x] for x in beat["who"]} <= names:      # 자는 사람이 있으면 다른 이야기부터
                ready.append((s["next"], s["started"], s["id"], s, beat))
        if not ready:
            return None
        s, beat = min(ready)[3:]
        people = {x: s[x] for x in "abc"}
        who = [people[x] for x in beat["who"]]
        return {"id": s["id"], "title": KINDS[s["kind"]]["title"], "step": s["step"] + 1,
                "total": len(KINDS[s["kind"]]["beats"]), "who": who,
                "guide": beat["guide"].format(**people), "mood": beat["mood"], "notes": list(s["notes"])}

def done(id, note="", now=None):
    now = time.time() if now is None else now
    with _lock:
        s = next((x for x in _state["active"] if x["id"] == id), None)
        if not s:
            return
        beat = KINDS[s["kind"]]["beats"][s["step"]]
        if note:
            s["notes"].append(str(note)[:80])
        s["step"] += 1
        s["fails"] = 0
        if s["step"] >= len(KINDS[s["kind"]]["beats"]):
            _state["active"].remove(s)
        else:
            s["next"] = now + random.uniform(*beat["wait"])
        _save()

def failed(id, now=None):
    now = time.time() if now is None else now
    with _lock:
        s = next((x for x in _state["active"] if x["id"] == id), None)
        if not s:
            return
        s["fails"] += 1
        if s["fails"] >= 4:
            _state["active"].remove(s)
        else:
            s["next"] = now + 3600
        _save()

def note(a, b):
    with _lock:
        return "요즘 작은 오해로 조금 서먹하다" if any(
            KINDS[s["kind"]]["title"] == "오해와 화해" and {a, b} == {s["a"], s["b"]} and s["step"] > 0
            for s in _state["active"]) else ""

def public():
    with _lock:
        return [{"title": KINDS[s["kind"]]["title"], "who": [s["a"], s["b"], s["c"]],
                 "step": s["step"] + 1, "total": len(KINDS[s["kind"]]["beats"])} for s in _state["active"]]

def _selftest():
    import tempfile
    global FILE, _state
    with tempfile.TemporaryDirectory() as d:
        FILE = os.path.join(d, "life_stories.json")
        _state = _empty()
        assert len(KINDS) >= 6 and all(3 <= len(k["beats"]) <= 5 for k in KINDS)
        assert maybe_start(["a", "b", "c"], {"a": {}, "b": {}, "c": {}}, 100000) is None
        import bonds
        bonds._data = {}
        res = {"a": {}, "b": {}, "c": {}}
        bonds._data["a|b"] = {"score": 50, "talks": 1, "last": 0, "memos": []}
        s = maybe_start(["a", "b", "c"], res, 100000)
        assert s and due(["a", "b", "c"], 100000)["step"] == 1
        done(s["id"], "첫 장면", 100001)
        assert _state["active"][0]["notes"] == ["첫 장면"]
        failed(s["id"], 200000)
        assert _state["active"][0]["fails"] == 1
        assert maybe_start(["a", "b", "c"], res, 100000 + START_GAP) is None          # 나오는 사람이 겹치면 시작 안 함
        _state["active"][0]["kind"], _state["active"][0]["step"] = 0, 0
        assert not note("a", "b")
        moods = []
        for i in range(4):
            t = 300000 + i * 86400
            x = due(["a", "b", "c"], t)
            assert not due(["a"], t) and x["step"] == i + 1 and "{" not in x["guide"]
            moods.append(x["mood"])
            done(x["id"], "장면 %d" % i, t)
            assert bool(note("b", "a")) == (i < 3)
        assert moods[0] == "다툼" and moods[-1] == "화해" and not public()
        s = maybe_start(["a", "b", "c"], res, 900000)
        assert s["kind"] not in _state["recent"][:-1] and _load()["active"][0]["id"] == s["id"]
        for _ in range(4):
            failed(s["id"], 900000)
        assert not public()
        maybe_start(["a", "b", "c"], res, 2000000)
        prune({"a": {}, "b": {}}, 2000000)
        assert not public()
        with open(FILE, "w") as f:
            f.write("{깨짐")
        assert _load() == _empty() and os.path.exists(FILE + ".bad")
    print("ok")

if __name__ == "__main__":
    if "--test" in sys.argv:
        _selftest()
    else:
        for s in _state["active"]:
            print("%s: %s %d/%d %s" % (s["id"], KINDS[s["kind"]]["title"], s["step"] + 1,
                                      len(KINDS[s["kind"]]["beats"]), " · ".join((s["a"], s["b"], s["c"]))))
