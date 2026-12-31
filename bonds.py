#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""주민 사이의 친밀도와 기억(life.py 가 쓴다). 잡담을 나눌 때마다 조금씩 쌓이고, 오래 안 만나면 조금 식는다.

처음 값은 성격 파일에서 온다: friends 는 친구(50), rivals 는 맞수(35), 나머지는 얼굴만 아는 사이(10).
식어도 처음 값 아래로는 내려가지 않는다. 기억은 짝마다 한 줄씩 MEMOS 개까지.

기록: data/life_bonds.json (이 컴퓨터 안에만). 보는 법:
  python3 bonds.py              가까운 짝 20
  python3 bonds.py 샤이니        그 주민의 사이와 기억
"""
import json
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.join(os.getenv("PROXMOX_VILLAGE_DATA", "").strip() or os.path.join(HERE, "data"), "life_bonds.json")
STAGES = ((90, "둘도 없는 사이"), (70, "단짝"), (45, "친구"), (20, "이웃"), (0, "얼굴만 아는 사이"))
FRIEND, RIVAL, STRANGER = 50, 35, 10
GAIN = {"좋음": 5, "보통": 3, "티격": -2, "다툼": -8, "화해": 9}      # 다툼·화해는 이어지는 이야기(lifestory.py)만 쓴다
FIRST = 10                    # 처음 이야기를 나눈 날
MEMOS = 8
COOL_AFTER, COOL_EVERY = 14 * 86400, 4 * 86400      # 2주 넘게 안 만나면 4일에 1씩 식는다

_lock = threading.RLock()
_data = None


def _key(a, b):
    return "|".join(sorted((a, b)))


def _load():
    global _data
    if _data is None:
        try:
            with open(FILE, encoding="utf-8") as f:
                d = json.load(f)
            _data = {k: v for k, v in d.items() if isinstance(v, dict) and "score" in v and k.count("|") == 1}
        except FileNotFoundError:
            _data = {}
        except (OSError, ValueError, AttributeError) as e:
            print(f"[life] 친밀도 파일을 못 읽음: {type(e).__name__}")
            try:                      # 망가진 파일을 덮어쓰지 않게 옆에 남긴다
                os.replace(FILE, FILE + ".bad")
            except OSError:
                pass
            _data = {}
    return _data


def _save():
    try:
        os.makedirs(os.path.dirname(FILE), mode=0o700, exist_ok=True)
        with open(FILE + ".tmp", "w", encoding="utf-8") as f:
            json.dump(_data, f, ensure_ascii=False)
        os.replace(FILE + ".tmp", FILE)
    except OSError as e:
        print(f"[life] 친밀도 저장 실패: {type(e).__name__}")


def is_rival(a, b, res):
    return b in (res.get(a, {}).get("rivals") or []) or a in (res.get(b, {}).get("rivals") or [])


def base(a, b, res):
    if b in (res.get(a, {}).get("friends") or []) or a in (res.get(b, {}).get("friends") or []):
        return FRIEND
    return RIVAL if is_rival(a, b, res) else STRANGER


def stage(score, rival=False):
    name = next(n for least, n in STAGES if score >= least)
    if not rival:
        return name
    return "미운 정 든 맞수" if score >= 70 else "티격태격 맞수"


def get(a, b, res, now=None):
    """{score, stage, talks, last, memos}. 식은 것까지 셈해서."""
    now = now or time.time()
    low = base(a, b, res)
    with _lock:
        d = _load().get(_key(a, b)) or {}
        score, last, talks, memos = d.get("score", low), d.get("last", 0), d.get("talks", 0), list(d.get("memos") or [])
    if last and now - last > COOL_AFTER:
        score = max(min(score, low), score - int((now - last - COOL_AFTER) / COOL_EVERY))
    return {"score": score, "stage": stage(score, is_rival(a, b, res)), "talks": talks, "last": last, "memos": memos}


def met(a, b, res, mood="보통", memo="", now=None):
    """이야기를 나눴다. 사이가 한 단계 가까워졌으면 알릴 글, 아니면 ''."""
    now = now or time.time()
    with _lock:
        old = get(a, b, res, now)
        up = FIRST if not old["talks"] and old["score"] < 20 else GAIN.get(mood, GAIN["보통"])
        if mood == "티격" and is_rival(a, b, res):
            up = 3                    # 맞수는 티격태격하며 정이 든다
        if up > 0:
            up *= min(1, (110 - old["score"]) / 60)       # 가까울수록 천천히
            if old["last"] and time.localtime(old["last"])[:3] == time.localtime(now)[:3]:
                up /= 2               # 같은 날 또 만나면 절반
        score = round(max(0, min(100, old["score"] + up)), 1)
        memos = (old["memos"] + ([{"ts": round(now), "text": memo}] if memo else []))[-MEMOS:]
        _load()[_key(a, b)] = {"score": score, "talks": old["talks"] + 1, "last": round(now), "memos": memos}
        _save()
    new = stage(score, is_rival(a, b, res))
    return f"{a} ↔ {b}: {old['stage']} → {new}" if new != old["stage"] and score > old["score"] else ""


def weight(a, b, res, now=None):
    """이야기 상대로 뽑힐 무게. 가까울수록 자주, 오늘 이미 이야기했으면 드물게."""
    now = now or time.time()
    d = get(a, b, res, now)
    w = (max(d["score"], 5) / 10) ** 1.5
    return w * (0.2 if d["last"] and now - d["last"] < 12 * 3600 else 1)


def of(name, names, res, now=None, n=5):
    """그 주민의 가까운 사이 n 개 [{name, score, stage, talks, memo}] (모르는 사이는 뺀다)."""
    out = []
    for b in names:
        if b != name:
            d = get(name, b, res, now)
            if d["talks"] or d["score"] >= RIVAL:
                out.append({"name": b, "score": round(d["score"]), "stage": d["stage"], "talks": d["talks"],
                            "memo": d["memos"][-1]["text"] if d["memos"] else ""})
    return sorted(out, key=lambda x: (-x["score"], -x["talks"], x["name"]))[:n]


def _main(argv):
    import life
    res = life.residents()
    if argv:
        for x in of(argv[0], res, res, n=40):
            print("%3d  %-10s %s · 대화 %d번" % (x["score"], x["stage"], x["name"], x["talks"]))
            for m in get(argv[0], x["name"], res)["memos"]:
                print("       %s %s" % (time.strftime("%m-%d", time.localtime(m["ts"])), m["text"]))
        return
    rows = [(get(*k.split("|"), res), k) for k in _load()]
    print("이야기를 나눠 본 짝 %d" % len(rows))
    for d, k in sorted(rows, key=lambda x: -x[0]["score"])[:20]:
        print("%3d  %-10s %s · 대화 %d번%s" % (d["score"], d["stage"], k.replace("|", " ↔ "), d["talks"], " · " + d["memos"][-1]["text"] if d["memos"] else ""))


def _selftest():
    import tempfile
    global FILE, _data
    res = {"A": {"friends": ["B"]}, "B": {"rivals": ["C"]}, "C": {}, "D": {}}
    with tempfile.TemporaryDirectory() as d:
        FILE, _data = os.path.join(d, "x", "b.json"), None
        t = time.mktime((2026, 12, 1, 12, 0, 0, 0, 0, -1))
        assert get("B", "A", res, t)["stage"] == "친구" and get("C", "B", res, t)["stage"] == "티격태격 맞수" and get("A", "D", res, t)["score"] == 10
        assert "이웃" in met("A", "D", res, "좋음", "둘레길에 같이 가기로 함", t) and get("D", "A", res, t)["memos"][0]["text"]
        s = get("A", "D", res, t)["score"]
        assert met("D", "A", res, "좋음", now=t + 60) == "" and get("A", "D", res, t)["score"] == s + 2.5       # 같은 날은 절반
        met("A", "B", res, "티격", now=t)
        assert get("A", "B", res, t)["score"] == 48
        met("B", "C", res, "티격", now=t)
        assert get("B", "C", res, t)["score"] == 38
        met("A", "C", res, now=t)
        s2 = get("A", "C", res, t)["score"]
        assert met("A", "C", res, "다툼", now=t) == "" and get("A", "C", res, t)["score"] == s2 - 8
        _data.pop("A|C")
        assert get("A", "D", res, t + 60 * 86400)["score"] < s + 2.5 and get("A", "D", res, t + 900 * 86400)["score"] == 10 and get("A", "B", res, t + 900 * 86400)["score"] == 48
        for i in range(60):
            met("A", "B", res, "좋음", "기억 %s" % i, t + (i + 1) * 86400)
        assert 90 <= get("A", "B", res, t + 61 * 86400)["score"] <= 100 and len(get("A", "B", res)["memos"]) == MEMOS
        assert weight("A", "B", res, t + 70 * 86400) > weight("A", "C", res, t)
        _data = None
        assert get("A", "B", res, t + 61 * 86400)["talks"] == 61 and [x["name"] for x in of("A", res, res, t + 61 * 86400)] == ["B", "D"]
        with open(FILE, "w") as f:
            f.write("{깨짐")
        _data = None
        assert get("A", "B", res)["score"] == 50 and os.path.exists(FILE + ".bad")
    print("ok")


if __name__ == "__main__":
    _selftest() if "--test" in sys.argv else _main(sys.argv[1:])
