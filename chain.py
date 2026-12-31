#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""지휘 체계: 비서 ↔ 서버 관리자(zeeps·hub·media·game …) ↔ 담당 앱.

누가 누구의 상관인지는 대응 문서(data/runbooks/<주민>.md)의 '상관: 이름' 한 줄이 정한다. 문서가 없으면 아무 일도 하지 않는다.
  보고(up)     마을 의사 → zeeps → 비서 → 모두.  앱이 낸 경보·실패와 village-tell 로 한 보고에 쓴다. 평소의 '끝났어요'는 올리지 않는다.
  지시(order)  비서 → media → PLEX.  이미 실행한 조치를 체계대로 남기고 보여 준다.
말을 전할 뿐 실행을 막거나 늦추지 않는다(안전 조치는 먼저 하고 보고한다).

  python3 chain.py          지금 체계 보기
  python3 chain.py --test
"""
import sys

import runbook

SOURCE = "chain"                       # 여기서 만든 이벤트. 다시 올리지 않는다
ALARM = ("⚠", "⛔", "🚨", "❌", "🧯")
TELL = "claude-bridge"                 # village-tell say 가 붙이는 출처


def path(name):
    """[본인, 상관, …, 맨 위]. 상관이 없으면 [본인]."""
    out = [str(name or "")]
    while out[-1] and len(out) < 6:
        up = runbook.boss(out[-1])
        if not up or up in out:
            break
        out.append(up)
    return out


def _short(s, n=160):
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[:n - 1] + "…"


def wants(ev):
    """체계대로 올릴 보고인가."""
    return (ev.get("kind") == "cron_done" and ev.get("source") != SOURCE and len(path(ev.get("from"))) > 1
            and (ev.get("source") == TELL or str(ev.get("icon") or "").startswith(ALARM)))


def up(who, say, icon, add_event, share=True, first=False):
    """who 의 보고를 한 계단씩 올리고, 맨 위(비서)가 모두에게 알린다. first: 본인 → 상관 구간도 새로 보여 준다."""
    p, say = path(who), _short(say, 600)
    if len(p) < 2:
        return False
    for i in range(0 if first else 1, len(p) - 1):
        add_event({"from": p[i], "to": p[i + 1], "kind": "relay", "icon": "📨", "source": SOURCE,
                   "say": say if i == 0 else "%s 보고입니다. %s" % (who, _short(say))})
    if share is not None:
        add_event({"from": p[-1], "to": "모두", "kind": "ops_note", "icon": icon or "📢", "source": SOURCE, "share": bool(share),
                   "say": "%s [%s] %s" % (icon or "📢", " → ".join(p[:-1]), say)})
    return True


def order(who, say, add_event):
    """맨 위에서 who 까지 지시를 내려보낸 것으로 남긴다."""
    p = path(who)[::-1]
    for a, b in zip(p, p[1:]):
        add_event({"from": a, "to": b, "kind": "relay", "icon": "📣", "source": SOURCE, "say": _short(say)})
    return len(p) > 1


def line(who, down=False):
    """'보고: PLEX → media → 비서' / '지시: 비서 → media → PLEX'. 상관이 없으면 ''."""
    p = path(who)
    return "" if len(p) < 2 else ("지시: " + " → ".join(p[::-1]) if down else "보고: " + " → ".join(p))


def service(text):
    """운영 알림 '⛔ **이름** …' 의 담당 주민."""
    parts = str(text).split("**")
    return runbook.owner(parts[1]) if len(parts) > 2 else ""


def note(text, add_event):
    """비서가 직접 알아낸 일(응답 없음·회복·다시 시작)을 담당 주민의 체계로도 남긴다. 알림은 비서가 이미 보내므로 여기서는 안 한다."""
    who, body = service(text), str(text).splitlines()[0].replace("*", "").replace("`", "") if text else ""
    if not who:
        return ""
    down = body.startswith("🔧")
    if down:
        order(who, body, add_event)
    else:
        up(who, body, "", add_event, share=None, first=True)
    return line(who, down)


def _selftest():
    import os
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        runbook.DIR = d
        for n, b in (("비서", ""), ("zeeps", "비서"), ("의사", "zeeps"), ("PLEX", "media"), ("media", "비서"), ("고리", "고리2"), ("고리2", "고리")):
            with open(os.path.join(d, n + ".md"), "w", encoding="utf-8") as f:
                f.write("# %s\n별명: %s서비스\n%s\n## 먼저 할 일\n상관: 엉뚱\n" % (n, n, "상관: " + b if b else ""))
        assert path("의사") == ["의사", "zeeps", "비서"] and path("비서") == ["비서"] and path("없음") == ["없음"] and path("고리") == ["고리", "고리2"]
        ev = {"kind": "cron_done", "from": "의사", "icon": "⚠️", "say": "뜨거워요"}
        assert wants(ev) and not wants(dict(ev, icon="✅")) and wants(dict(ev, icon="✅", source=TELL)) and not wants(dict(ev, source=SOURCE)) and not wants(dict(ev, **{"from": "없음"}))
        out = []
        assert up("의사", "뜨거워요", "⚠️", out.append)
        assert [(x["from"], x["to"], x["kind"]) for x in out] == [("zeeps", "비서", "relay"), ("비서", "모두", "ops_note")]
        assert out[-1]["say"] == "⚠️ [의사 → zeeps] 뜨거워요" and out[-1]["share"] and not any(wants(x) for x in out)
        out.clear()
        assert note("🔧 **PLEX서비스** 다시 시작했어요\n둘째", out.append) == "지시: 비서 → media → PLEX"
        assert [(x["from"], x["to"]) for x in out] == [("비서", "media"), ("media", "PLEX")] and "둘째" not in out[0]["say"]
        out.clear()
        assert note("⛔ **PLEX서비스** 응답 없음", out.append) == "보고: PLEX → media → 비서" and [x["from"] for x in out] == ["PLEX", "media"]
        assert note("⛔ **모름** 응답 없음", out.append) == "" and note("요약", out.append) == "" and len(out) == 2
    print("ok")


def _main():
    def show(n, depth):
        print("  " * depth + n)
        for x in runbook.names():
            if runbook.boss(x) == n:
                show(x, depth + 1)
    for n in runbook.names():
        if not runbook.boss(n):
            show(n, 0)


if __name__ == "__main__":
    _selftest() if "--test" in sys.argv else _main()
