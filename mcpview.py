"""한 주민이 MCP 도구 여러 개를 함께 부르고, 결과를 읽기 쉬운 글로 정리한다 (상태 창·대화 문맥용).

apps.json 의 status.mcp 에 tool 대신 tools 를 적는다:
  "tools": [{"tool": "get_status", "args": {}, "title": "상태", "lines": ["버전 {version}", "작업 {jobs.total|0}개"]},
            {"tool": "recent_errors", "title": "오류", "each": "errors", "line": "{plugin}: {message} ({count}번)", "max": 5, "empty": "없어요"}]
  {경로} 는 결과 속 값(점으로 이어진 경로), {경로|기본값} 은 값이 없을 때 쓸 말. each 는 목록마다 한 줄씩.
"""
import json
import re
from concurrent.futures import ThreadPoolExecutor

MAX_TOOLS = 8


def _dig(data, path):
    for part in path.split("."):
        if isinstance(data, dict) and part in data:
            data = data[part]
        elif isinstance(data, list) and part.isdigit() and int(part) < len(data):
            data = data[int(part)]
        else:
            return None
    return data


def fill(template, data):
    def one(m):
        v = _dig(data, m[1].strip())
        if v is None or v == "" or v == []:
            return m[2] if m[2] is not None else ""
        if isinstance(v, bool):
            return "예" if v else "아니요"
        return ", ".join(map(str, v)) if isinstance(v, list) else str(v)
    return re.sub(r"\{([^{}|]+)(?:\|([^{}]*))?\}", one, str(template)).strip()


def section(spec, ok, text):
    head = "■ " + str(spec.get("title") or spec.get("tool"))
    try:
        data = json.loads(text) if ok else None
    except (ValueError, TypeError):
        data = None
    if not isinstance(data, (dict, list)):
        return head + "\n  조회하지 못했어요"
    out = [x for x in (fill(t, data) for t in spec.get("lines") or []) if x]
    if spec.get("each"):
        rows = _dig(data, str(spec["each"]))
        rows = [fill(spec.get("line") or "", r) for r in (rows if isinstance(rows, list) else [])[:int(spec.get("max") or 5)]]
        out += ["· " + r for r in rows if r] or [str(spec.get("empty") or "없어요")]
    return "\n".join([head] + ["  " + x for x in out])


def collect(mcp, call, timeout):
    """mcp: status.mcp 설정, call(설정, timeout) -> (ok, text). 하나라도 되면 성공으로 보고, 안 된 것은 그 자리에 적는다"""
    specs = [s for s in mcp.get("tools") or [] if isinstance(s, dict) and s.get("tool")][:MAX_TOOLS]
    if not specs:
        return False, "mcp 설정에 tools 가 없습니다"
    base = {k: v for k, v in mcp.items() if k not in ("tools", "tool", "args", "arguments")}

    def one(s):
        return call({**base, "tool": s["tool"], "arguments": s.get("args") or {}}, timeout)
    first = one(specs[0])                    # 연결(세션)은 처음 한 번만 만든다
    with ThreadPoolExecutor(4) as pool:
        got = [first] + list(pool.map(one, specs[1:]))
    if not any(ok for ok, _ in got):
        return False, got[0][1]
    return True, "\n\n".join(section(s, ok, text) for s, (ok, text) in zip(specs, got))


if __name__ == "__main__":
    D = {"a": {"b": 3, "z": 0}, "l": [{"n": "가", "c": 2}, {"n": "나"}], "bad": ["x", "y"], "no": []}
    assert fill("{a.b}개 {a.q|0} {a.z} {bad} {no|없음} {l.0.n} {q}", D) == "3개 0 0 x, y 없음 가"
    S = [{"tool": "t1", "title": "하나", "lines": ["값 {a.b}"], "each": "l", "line": "{n} {c|?}", "max": 5}, {"tool": "t2", "title": "둘"}, {"tool": "t3", "each": "no", "line": "x", "empty": "깨끗해요"}]
    seen = []

    def fake(m, t):
        seen.append(m)
        return (False, "거절") if m["tool"] == "t2" else (True, json.dumps(D))
    ok_, text_ = collect({"url": "u", "headers": {"A": "비밀"}, "tools": S}, fake, 1)
    assert ok_ and text_ == "■ 하나\n  값 3\n  · 가 2\n  · 나 ?\n\n■ 둘\n  조회하지 못했어요\n\n■ t3\n  깨끗해요", text_
    assert all("tools" not in m and m["url"] == "u" for m in seen) and "비밀" not in text_
    assert collect({"url": "u", "tools": S}, lambda m, t: (False, "끊김"), 1) == (False, "끊김")
    assert collect({"url": "u", "tools": []}, fake, 1)[0] is False
    print("ok")
