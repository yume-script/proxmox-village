"""
대화 창 → 디스코드 중계 (한 방향).

마을 '대화 창'에 쌓이는 이야기 — 주민 회의(ask), 주민이 스스로 말한 것(narrate), 크론·업데이트 보고(cron_done),
G.A.S통신(gas_report) — 를 디스코드 웹훅으로 보낸다. 디스코드에서 마을로는 아무것도 오지 않는다.

- 모아 보내기: 이벤트를 바로 보내지 않고 FLUSH_SEC(기본 10초)마다 한 메시지로 묶는다 (웹훅 속도 제한 대비, 2000자 넘으면 나눔).
- 대답(reply)은 대답한 주민 이름으로 따로 보낸다.
- 직접 대화: 사람이 주민 창에서 나눈 대화(POST /api/chat)는 server.py 가 offer_chat 으로 바로 넣는다.
- 빼는 것: 비서 운영 알림(ops_note — secretary.py 가 이미 같은 웹훅으로 보냄), 디스코드 /마을 질문의 중계(source=ask_relay —
  봇이 그 자리에서 이미 답함), 편지 연출(mail).
- 체계대로 올라온 보고(chain.py)는 앱이 아니라 비서 이름으로 한 번만 보낸다.
- 멘션은 막는다 (allowed_mentions 비움).

[환경 변수]
  PROXMOX_VILLAGE_CHAT_RELAY          1이면 켬 (기본 0). 이 마을에서 생긴 이벤트만 보낸다 — 이웃(peer) 마을 것은 그 마을이 보낸다.
  PROXMOX_VILLAGE_CHAT_WEBHOOK        보낼 웹훅 (비면 PROXMOX_VILLAGE_DISCORD_WEBHOOK)
  PROXMOX_VILLAGE_CHAT_RELAY_SEC      모아 보내는 간격 초 (기본 10)
  PROXMOX_VILLAGE_CHAT_RELAY_KINDS    보낼 종류 (기본 "ask,narrate,cron_done,gas_report,life" — life 는 주민끼리의 잡담.
                                      잡담은 life.py 가 고른 것만 간다: PROXMOX_VILLAGE_LIFE_SHARE)
  PROXMOX_VILLAGE_CHAT_USER           직접 대화에서 말한 사람의 표시 이름 (기본 "나", 집 밖 접속은 "외부 방문자")
  PROXMOX_VILLAGE_CHAT_NAME           말한 주민 이름을 못 쓸 때의 웹훅 표시 이름 (기본 "🏡 마을 대화창")

[보내는 이름·아바타] 메시지마다 웹훅 username 을 말한 주민(캐릭터) 이름으로, avatar_url 을 그 주민 캐릭터의
  초상화(web/art/<char>/portrait.png, 공개 GitHub raw 주소)로 바꿔 보낸다. 같은 주민이 이어서 한 말은 한 메시지로 묶는다.
  PROXMOX_VILLAGE_CHAT_AVATAR_URL  초상화 주소 틀 ({char} 자리에 캐릭터, 빈 값이면 아바타를 안 바꿈)
"""
from __future__ import annotations

import json
import os
import socket
import threading
import time
import urllib.error
import urllib.request
from functools import partial

print = partial(print, flush=True)  # noqa: A001

ENABLED = os.getenv("PROXMOX_VILLAGE_CHAT_RELAY", "0").strip().lower() in ("1", "true", "yes")
WEBHOOK = (os.getenv("PROXMOX_VILLAGE_CHAT_WEBHOOK", "").strip()
           or os.getenv("PROXMOX_VILLAGE_DISCORD_WEBHOOK", "").strip())
try:
    FLUSH_SEC = max(3, int(os.getenv("PROXMOX_VILLAGE_CHAT_RELAY_SEC", "10")))
except ValueError:
    FLUSH_SEC = 10
KINDS = {k.strip() for k in os.getenv("PROXMOX_VILLAGE_CHAT_RELAY_KINDS", "ask,narrate,cron_done,gas_report,life").split(",") if k.strip()}
NAME = os.getenv("PROXMOX_VILLAGE_CHAT_NAME", "🏡 마을 대화창").strip() or "🏡 마을 대화창"
SKIP_SOURCES = {"ask_relay"}
USER_NAME = os.getenv("PROXMOX_VILLAGE_CHAT_USER", "나").strip() or "나"      # 마을 화면에서 직접 말한 사람의 표시 이름
GUEST_NAME = "외부 방문자"                                                    # 집 밖(인터넷)에서 들어와 말한 사람
AVATAR_URL = os.getenv("PROXMOX_VILLAGE_CHAT_AVATAR_URL",
                       "https://raw.githubusercontent.com/yume-script/proxmox-village/main/web/art/{char}/portrait.png").strip()
_char_of = None       # 이름 -> 캐릭터(char) 를 돌려주는 함수 (server.py 가 set_char_lookup 으로 넣어 줌)


def set_char_lookup(fn) -> None:
    global _char_of
    _char_of = fn


def avatar_for(name: str) -> str:
    """주민 이름의 캐릭터 초상화 공개 주소. 모르면 ""."""
    if not AVATAR_URL or not _char_of:
        return ""
    try:
        ch = _char_of(name)
    except Exception:  # noqa: BLE001
        return ""
    if not ch or not all(c.isalnum() or c in "_-" for c in str(ch)):
        return ""
    return AVATAR_URL.replace("{char}", str(ch))
LIMIT = 1900

_lock = threading.Lock()
_queue: list = []
_started = False


def _clean(s) -> str:
    return " ".join(str(s or "").replace("@", "@\u200b").split())


def speaker(ev: dict) -> str:
    """웹훅 username 으로 쓸 이름 (디스코드 규칙: 1~80자, 'discord'·'clyde' 는 못 씀)."""
    n = _clean(ev.get("from")).replace("\u200b", "")[:80]
    low = n.lower()
    if not n or "discord" in low or "clyde" in low or n in ("everyone", "here"):
        return NAME
    return n


def format_event(ev: dict) -> str:
    """이벤트 하나 → 디스코드 한두 줄(말한 이름은 username 으로 가므로 빼고). 보낼 것이 아니면 ""."""
    chained = ev.get("kind") == "ops_note" and ev.get("source") == "chain" and ev.get("share") is True      # 체계대로 올라온 보고를 비서가 모두에게
    if ev.get("share") is False or not chained and (ev.get("kind") not in KINDS or ev.get("source") in SKIP_SOURCES):
        return ""
    say = _clean(ev.get("say"))
    if not say:
        return ""
    icon = _clean(ev.get("icon"))
    to = _clean(ev.get("to"))
    head = (f"{icon} " if icon and not say.startswith(icon) else "") + (f"→ **{to}** " if to and to not in ("모두",) else "")
    line = f"{head}{say}"
    if ev.get("link"):
        line += f" <{_clean(ev['link'])}>"
    return line[:LIMIT]


def offer(ev: dict) -> None:
    """server.add_event 가 이벤트마다 부른다 (빠르게 돌아온다 — 보내기는 스레드가)."""
    if not (ENABLED and WEBHOOK):
        return
    if ev.get("kind") == "life" and ev.get("share") is False:
        return
    if ev.get("kind") == "life" and "life" in KINDS:      # 잡담: 한 줄씩 말한 주민 이름으로, 진짜 보고와 헷갈리지 않게 💭
        rows = [(speaker({"from": x.get("who")}), f"💭 {_clean(x.get('say'))}"[:LIMIT]) for x in ev.get("lines") or [] if _clean(x.get("say"))]
        if rows and ev.get("story"):
            rows.insert(0, (rows[0][0], f"-# {_clean(ev['story'])}"))
        if rows and ev.get("news"):
            src = f" ({_clean(ev['source'])})" if ev.get("source") else ""
            rows.append((rows[-1][0], f"-# 📰 {_clean(ev['news'])}{src}" + (f" <{_clean(ev['link'])}>" if ev.get("link") else "")))
        if rows and ev.get("bond"):
            rows.append((rows[-1][0], f"-# 💞 {_clean(ev['bond'])}"))
        with _lock:
            _queue.extend(rows)
            del _queue[:-200]
        return
    line = format_event(ev)
    if line:
        with _lock:
            _queue.append((speaker(ev), line))
            # 대답(reply)은 대답한 주민(to) 이름으로 따로 보낸다.
            rep = _clean(ev.get("reply"))
            if rep and ev.get("to"):
                _queue.append((speaker({"from": ev.get("to")}), f"↳ → **{_clean(ev.get('from'))}** {rep}"[:LIMIT]))
            del _queue[:-200]          # 디스코드가 오래 막혀도 메모리는 제한


def offer_chat(name: str, text: str, reply: str, ok: bool = True, guest: bool = False) -> None:
    """마을 화면에서 사람이 주민과 직접 나눈 대화 한 번(질문+답). 이벤트를 거치지 않아 화면에 두 번 뜨지 않고,
    줄바꿈과 긴 글을 그대로 보낸다(LIMIT 를 넘으면 나눠서)."""
    text = str(text or "").strip().replace("@", "@\u200b")
    if not (ENABLED and WEBHOOK) or not text:
        return
    ans = str(reply or "").strip().replace("@", "@\u200b") or "(빈 응답)"
    if not ok:
        ans = "⚠ 답하지 못했어요"
    pairs = ((speaker({"from": GUEST_NAME if guest else USER_NAME}), f"→ **{_clean(name)}** {text}"),
             (speaker({"from": name}), f"↳ {ans}"))
    with _lock:
        for who, body in pairs:
            _queue.extend((who, body[i:i + LIMIT]) for i in range(0, len(body), LIMIT))
        del _queue[:-200]


def _chunks(items: list) -> list:
    """[(이름, 줄)] → [(이름, 메시지)]: 같은 이름이 이어지면 한 메시지로(2000자 안), 이름이 바뀌면 새 메시지."""
    out = []
    for name, ln in items:
        if out and out[-1][0] == name and len(out[-1][1]) + 1 + len(ln) <= LIMIT:
            out[-1] = (name, out[-1][1] + "\n" + ln)
        else:
            out.append((name, ln))
    return out


def _post(name: str, content: str, post=None) -> bool:
    if post is not None:
        return bool(post(name, content))
    d = {"username": name, "content": content, "allowed_mentions": {"parse": []}}
    av = avatar_for(name)
    if av:
        d["avatar_url"] = av
    body = json.dumps(d).encode("utf-8")
    req = urllib.request.Request(WEBHOOK, data=body, method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "village-chat-relay"})
    try:
        with urllib.request.urlopen(req, timeout=10):
            return True
    except urllib.error.HTTPError as e:
        if e.code == 429:              # 속도 제한 - 다음 번에 다시
            return False
        if e.code == 400 and name != NAME:   # 이름을 디스코드가 거절하면 기본 이름으로 한 번 더
            return _post(NAME, f"**{name}**: {content}"[:2000], post)
        print(f"[대화 중계] 웹훅 오류 HTTP {e.code}")
        return True                    # 다른 오류는 버린다 (같은 글로 계속 막히지 않게)
    except (OSError, socket.timeout) as e:
        print(f"[대화 중계] 보내기 실패: {type(e).__name__}")
        return False


def flush(post=None) -> int:
    """모인 줄을 말한 주민별 메시지로 보내고 보낸 수를 돌려준다. 실패한 것부터는 앞에 되돌려 둔다."""
    with _lock:
        items, _queue[:] = list(_queue), []
    sent = 0
    msgs = _chunks(items)
    for i, (name, c) in enumerate(msgs):
        if not _post(name, c, post):
            rest = [(n, ln) for n, m in msgs[i:] for ln in m.split("\n")]
            with _lock:
                _queue[:0] = rest
            break
        sent += 1
        time.sleep(0.5)                # 웹훅 한도(약 초당 5개) 아래로
    return sent


def start() -> bool:
    global _started
    if not (ENABLED and WEBHOOK) or _started:
        return False
    _started = True

    def _loop():
        while True:
            time.sleep(FLUSH_SEC)
            try:
                flush()
            except Exception as e:  # noqa: BLE001
                print(f"[대화 중계] 오류: {type(e).__name__}: {e}")

    threading.Thread(target=_loop, name="village-chat-relay", daemon=True).start()
    return True
