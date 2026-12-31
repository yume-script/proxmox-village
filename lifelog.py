#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""주민 잡담 기록과 대화 지킴이. life.py 가 말하기 전에 여기서 검사하고, 말한 것과 버린 것을 모두 남긴다.

막는 것
  되풀이    최근 대화와 비슷한 말, 최근에 자주 나온 낱말을 또 쓰는 말, 한 대화 안에서 같은 말
  이상한 말  서버를 만졌다는 말, AI·프롬프트 이야기, 험한 말, 한국어가 아닌 말, 이름표가 섞인 말
연달아 STRIKES 번 걸리면 REST_SEC 동안 쉰다(대화가 이상한 쪽으로 흐를 때 스스로 멈춤).

기록: data/life_talks.jsonl (KEEP 개까지, 이 컴퓨터 안에만). 보는 법:
  python3 lifelog.py              요약(말한 수·버린 까닭·자주 나온 낱말·짝)과 최근 대화
  python3 lifelog.py --tail 30    최근 30개 (버린 것 포함)
  python3 lifelog.py --check      지난 대화를 지금 규칙으로 다시 검사
"""
import collections
import json
import os
import re
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.join(os.getenv("PROXMOX_VILLAGE_DATA", "").strip() or os.path.join(HERE, "data"), "life_talks.jsonl")
KEEP = 2000
RECENT, NEAR = 150, 40   # 비슷한 말을 견줄 최근 대화 수. 최근 NEAR 개는 깐깐하게(SIMILAR), 그 전 것은 느슨하게(SIMILAR_OLD)
SIMILAR = 0.30           # 이만큼 겹치면 같은 이야기로 본다(시험: 같은 이야기 0.22~0.58, 다른 이야기 0.18 이하)
SIMILAR_OLD = 0.42
WORD_TALKS, WORD_MAX = 10, 3     # 최근 10개 대화 중 3개 넘게 나온 낱말은 한동안 쓰지 않는다
TOPIC_TALKS = 8          # 같은 상태 소재는 대화 8개가 지나야 다시 쓴다
STRIKES, REST_SEC = 4, 3 * 3600

_lock = threading.Lock()
_rows = None
_quiet_until = 0.0

BAD = [
    ("서버를 만졌다는 말", re.compile(r"(재시작|재부팅|삭제|초기화|업데이트|종료|차단|설정)\S{0,3}\s?(했|할게|하겠|해\s?뒀|해\s?놨|바꿨|바꿀게|바꾸겠|시켰|시킬게)")),
    ("AI 이야기", re.compile(r"인공지능|언어\s?모델|프롬프트|JSON|\bAI\b|시스템 메시지|지시(문|사항)", re.I)),
    ("험한 말", re.compile(r"시발|씨발|병신|개새|새끼|꺼져|닥쳐|죽어|죽여|죽고|자살|섹스|야동")),
    ("이름표가 섞인 말", re.compile(r"^\s*\S{1,12}\s*[:：]|[\[\]{}<>]")),
]
_EMPTY = re.compile(r"(궁금(하|해지)|흥미롭|기대되)(네요?|군요?|는군요?|는걸요?)$")      # 마지막 말이 이러면 이야기가 끊긴다
STOP = set("오늘 정말 우리 너무 아주 조금 역시 그럼 그래 그건 이제 벌써 지금 다들 참 더 좀 잘 네 제가 저는 나는 내가 선배 선배님 후배님 "
           "모두 항상 함께 같이 그렇게 이렇게 있는 있어요 없어요 좋아요 거예요 하지만 그래도 덕분에 마을".split())
_JOSA = re.compile(r"(에서|에게|한테|까지|부터|보다|처럼|이랑|으로|이라|라고|은|는|이|가|을|를|도|만|의|에|와|과|랑|로|야|님)$")


def _load():
    global _rows
    if _rows is None:
        _rows = []
        try:
            with open(FILE, encoding="utf-8") as f:
                for line in f:
                    try:
                        r = json.loads(line)
                        if isinstance(r, dict) and isinstance(r.get("lines"), list):
                            _rows.append(r)
                    except ValueError:
                        continue
        except OSError:
            pass
    return _rows


def people(r):
    return [x for x in (r["a"], r["b"], r.get("c")) if x]


def said(n=None):
    """실제로 말한 대화(오래된 것부터)."""
    rows = [r for r in _load() if not r.get("why")]
    return rows if n is None else rows[-n:]


def add(a, b, lines, topics=(), why="", now=None, extra=None):
    """대화 하나를 남긴다. why 가 있으면 버린 대화."""
    global _rows, _quiet_until
    now = now or time.time()
    row = {"ts": round(now), "a": a, "b": b, "lines": lines, "topics": list(topics), "why": why, **(extra or {})}
    with _lock:
        rows = _load()
        rows.append(row)
        try:
            os.makedirs(os.path.dirname(FILE), mode=0o700, exist_ok=True)
            if len(rows) > KEEP * 1.2:
                _rows = rows = rows[-KEEP:]
                with open(FILE + ".tmp", "w", encoding="utf-8") as f:
                    f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
                os.replace(FILE + ".tmp", FILE)
            else:
                with open(FILE, "a", encoding="utf-8") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError as e:
            print(f"[life] 대화 기록 실패: {type(e).__name__}")
        last = rows[-STRIKES:]
        if why and len(last) == STRIKES and all(r.get("why") for r in last):
            _quiet_until = now + REST_SEC
            print("[life] 이상한 대화가 이어져 잠시 쉼")


def resting(now=None):
    return (now or time.time()) < _quiet_until


# ---- 되풀이 -----------------------------------------------------------------
def _grams(s):
    s = re.sub(r"[^가-힣a-zA-Z0-9]", "", s).lower()
    return {s[i:i + 2] for i in range(len(s) - 1)}


def similar(x, y):
    """0~1. 짧은 쪽이 긴 쪽에 얼마나 들어 있는지와 전체가 겹치는 정도의 평균."""
    a, b = _grams(x), _grams(y)
    if not a or not b:
        return 0.0
    n = len(a & b)
    return (n / min(len(a), len(b)) + n / len(a | b)) / 2


def words(text, names=()):
    out = set()
    for w in re.findall(r"[가-힣]{2,}", text):
        w = _JOSA.sub("", w) if len(w) > 2 else w
        if len(w) >= 2 and w not in STOP and not any(w in n or n in w for n in names):
            out.add(w)
    return out


def _names():
    return {x for r in _load()[-200:] for x in people(r)}


def worn_words(least=2):
    """최근 대화에 거듭 나온 낱말(많이 나온 것부터). 프롬프트에서 쓰지 말라고 알려 준다."""
    names, c = _names(), collections.Counter()
    for r in said(WORD_TALKS):
        c.update(words(" ".join(x["say"] for x in r["lines"]), names))
    return [w for w, n in c.most_common() if n >= least][:15]


def fresh_topic(label, name):
    """그 주민의 그 상태 소재를 최근에 쓰지 않았나."""
    return all([name, label] not in r.get("topics", []) for r in said(TOPIC_TALKS))


def check(lines, a, b, past=None, about="", loose=False):
    """말해도 되면 '', 아니면 버릴 까닭. about: 이야깃거리 글(AI 뉴스라면 AI 이야기를 해도 된다)
    loose: 며칠 이어지는 이야기의 장면. 앞 장면과 같은 낱말이 나오는 것이 당연하므로 느슨하게 본다."""
    says = [x["say"] for x in lines]
    for s in says:
        for why, pat in BAD:
            if pat.search(s) and not (why == "AI 이야기" and pat.search(about)):
                return why
        letters = re.findall(r"[^\W\d_]", s)
        if letters and sum("가" <= ch <= "힣" for ch in letters) < len(letters) * 0.6:
            return "한국어가 아닌 말"
    for i, s in enumerate(says):
        if any(similar(s, t) >= 0.6 for t in says[:i]):
            return "한 대화 안에서 되풀이"
    if says and _EMPTY.search(re.sub(r"[^가-힣]+$", "", says[-1])):
        return "빈 맞장구"
    past = said(RECENT) if past is None else past
    for i, r in enumerate(past):
        limit = SIMILAR if len(past) - i <= NEAR and not loose else SIMILAR_OLD
        for old in r["lines"]:
            if any(len(_grams(s)) >= 6 and similar(s, old["say"]) >= limit for s in says):
                return "지난 대화와 비슷함"
    if len(past) >= WORD_MAX and not loose:
        names, c = _names() | {a, b} | {x["who"] for x in lines}, collections.Counter()
        for r in past[-WORD_TALKS:]:
            c.update(words(" ".join(x["say"] for x in r["lines"]), names))
        worn = [w for w in words(" ".join(says), names) if c[w] >= WORD_MAX]
        if len(worn) >= (3 if len(says) >= 5 else 2):
            return "자주 나온 이야기: " + ", ".join(sorted(worn)[:4])
    return ""


def _selftest():
    import tempfile
    global FILE, _rows, _quiet_until
    with tempfile.TemporaryDirectory() as d:
        FILE, _rows = os.path.join(d, "x", "t.jsonl"), None
        two = lambda x, y: [{"who": "A", "say": x}, {"who": "B", "say": y}]
        one = two("벌써 스캔이 63%까지 찼어요! 먼저 끝낼 테니까 지켜봐 주세요!", "여유를 좀 가지라고, 후배님.")
        assert check(one, "A", "B") == ""
        add("A", "B", one, [["A", "스캔"]])
        assert check(two("벌써 스캔 63%야! 먼저 끝낼 거야!", "대단하네"), "A", "B") == "지난 대화와 비슷함"
        assert check(two("오늘은 호박죽이 먹고 싶네요.", "저는 군고구마가 좋더라고요."), "A", "B") == ""
        for s, why in (("제가 서버를 재시작했어요", "서버를 만졌다는 말"), ("나는 인공지능이라 몰라", "AI 이야기"),
                       ("what are you talking about", "한국어가 아닌 말"), ("A: 안녕하세요", "이름표가 섞인 말")):
            assert check(two(s, "그렇군요"), "A", "B") == why, s
        assert check(two("군고구마가 참 좋더라고요", "군고구마 참 좋더라고요!"), "A", "B") == "한 대화 안에서 되풀이"
        assert check(two("어제 산책은 어땠어?", "글쎄, 다음이 참 궁금해지네요!"), "A", "B") == "빈 맞장구"
        assert check(two("새로 산 빗자루가 궁금하네요.", "손잡이를 직접 깎았지."), "A", "B") == ""
        assert not fresh_topic("스캔", "A") and fresh_topic("스캔", "B")
        for i, s in enumerate(("고양이가 담장 위에서 낮잠을 자더라", "고양이가 생선 가게 앞에 앉아 있데", "고양이가 우체통에 올라갔지 뭐야")):
            add("A", "B", two(s, "담장 너머 노을 봤어?" if i else "노을이 담장에 걸렸네"))
        assert "고양이" in worn_words()
        cat = two("고양이가 담장에서 또 졸고 있네", "우리도 저렇게 쉬어 볼까")
        assert check(cat, "A", "B") and not check(cat, "A", "B", loose=True)
        old = [{"a": "A", "b": "B", "c": "C", "lines": two("아침마다 따뜻한 보리차를 한 잔 끓여 마셔", "그래")}]
        far = [{"a": "A", "b": "B", "lines": []}] * NEAR
        assert people(old[0]) == ["A", "B", "C"] and check(two("아침마다 따뜻한 보리차를 한 잔 끓여 마셔", "음"), "A", "B", old + far) == "지난 대화와 비슷함"
        _rows = None
        assert len(said()) == 4                            # 파일에서 다시 읽기
        for _ in range(STRIKES):
            add("A", "B", one, why="지난 대화와 비슷함", now=1000)
        assert resting(1001) and not resting(1001 + REST_SEC) and len(said()) == 4
    print("ok")


# ---- 보기 -------------------------------------------------------------------
def _show(r):
    t = time.strftime("%m-%d %H:%M", time.localtime(r["ts"]))
    print("%s  %s%s%s" % (t, " ↔ ".join(people(r)), "   " + r["story"] if r.get("story") else "", "   ✗ " + r["why"] if r.get("why") else ""))
    for x in r["lines"]:
        print("    %s: %s" % (x.get("who"), x.get("say")))


def _main(argv):
    if "--test" in argv:
        return _selftest()
    rows = _load()
    if "--check" in argv:
        ok, bad = said(), 0
        for i, r in enumerate(ok):
            why = check(r["lines"], r["a"], r["b"], ok[max(0, i - RECENT):i], r.get("news") or "", bool(r.get("story")))
            if why:
                bad += 1
                _show(dict(r, why=why))
        print("말한 대화 %d개 중 지금 규칙에 걸리는 것 %d개" % (len(ok), bad))
        return
    n = int(argv[argv.index("--tail") + 1]) if "--tail" in argv[:-1] else 0
    if not n:
        cut = collections.Counter(re.sub(r":.*", "", r["why"]) for r in rows if r.get("why"))
        print("말한 대화 %d개 · 버린 대화 %d개" % (len(said()), sum(cut.values())))
        print("버린 까닭: " + (", ".join("%s %d" % x for x in cut.most_common()) or "없음"))
        print("자주 만난 짝: " + (", ".join("%s %d" % x for x in collections.Counter(" ↔ ".join(sorted(people(r))) for r in said()).most_common(5)) or "없음"))
        print("요즘 거듭 나온 낱말(쓰지 말라고 알려 줌): " + (", ".join(worn_words()) or "없음") + "\n")
    for r in rows[-(n or 8):]:
        _show(r)


if __name__ == "__main__":
    _main(sys.argv[1:])
