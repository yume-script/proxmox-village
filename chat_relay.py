"""
대화 창 → 디스코드 중계 (한 방향).

마을 '대화 창'에 쌓이는 이야기 — 주민 회의(ask), 주민이 스스로 말한 것(narrate), 크론·업데이트 보고(cron_done),
G.A.S통신(gas_report) — 를 디스코드 웹훅으로 보낸다. 디스코드에서 마을로는 아무것도 오지 않는다.

- 모아 보내기: 이벤트를 바로 보내지 않고 FLUSH_SEC(기본 10초)마다 한 메시지로 묶는다 (웹훅 속도 제한 대비, 2000자 넘으면 나눔).
- 빼는 것: 비서 운영 알림(ops_note — secretary.py 가 이미 같은 웹훅으로 보냄), 디스코드 /마을 질문의 중계(source=ask_relay —
  봇이 그 자리에서 이미 답함), 편지 연출(mail).
- 멘션은 막는다 (allowed_mentions 비움).

[환경 변수]
  PROXMOX_VILLAGE_CHAT_RELAY          1이면 켬 (기본 0). 이 마을에서 생긴 이벤트만 보낸다 — 이웃(peer) 마을 것은 그 마을이 보낸다.
  PROXMOX_VILLAGE_CHAT_WEBHOOK        보낼 웹훅 (비면 PROXMOX_VILLAGE_DISCORD_WEBHOOK)
  PROXMOX_VILLAGE_CHAT_RELAY_SEC      모아 보내는 간격 초 (기본 10)
  PROXMOX_VILLAGE_CHAT_RELAY_KINDS    보낼 종류 (기본 "ask,narrate,cron_done,gas_report")
  PROXMOX_VILLAGE_CHAT_NAME           웹훅 표시 이름 (기본 "🏡 마을 대화창")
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
KINDS = {k.strip() for k in os.getenv("PROXMOX_VILLAGE_CHAT_RELAY_KINDS", "ask,narrate,cron_done,gas_report").split(",") if k.strip()}
NAME = os.getenv("PROXMOX_VILLAGE_CHAT_NAME", "🏡 마을 대화창").strip() or "🏡 마을 대화창"
SKIP_SOURCES = {"ask_relay"}
LIMIT = 1900

_lock = threading.Lock()
_queue: list = []
_started = False


def _clean(s) -> str:
    return " ".join(str(s or "").replace("@", "@\u200b").split())


def format_event(ev: dict) -> str:
    """이벤트 하나 → 디스코드 한두 줄. 보낼 것이 아니면 ""."""
    if ev.get("kind") not in KINDS or ev.get("source") in SKIP_SOURCES:
        return ""
    say = _clean(ev.get("say"))
    if not say:
        return ""
    icon = _clean(ev.get("icon"))
    frm, to = _clean(ev.get("from")) or "주민", _clean(ev.get("to"))
    head = f"{icon} **{frm}**" + (f" → {to}" if to and to not in ("모두",) else "")
    line = f"{head}: {say}"
    if ev.get("link"):
        line += f" <{_clean(ev['link'])}>"
    if ev.get("reply"):
        line += f"\n> ↳ {_clean(ev['reply'])}"
    return line[:LIMIT]


def offer(ev: dict) -> None:
    """server.add_event 가 이벤트마다 부른다 (빠르게 돌아온다 — 보내기는 스레드가)."""
    if not (ENABLED and WEBHOOK):
        return
    line = format_event(ev)
    if line:
        with _lock:
            _queue.append(line)
            del _queue[:-200]          # 디스코드가 오래 막혀도 메모리는 제한


def _chunks(lines: list) -> list:
    out, cur = [], ""
    for ln in lines:
        if cur and len(cur) + 1 + len(ln) > LIMIT:
            out.append(cur)
            cur = ""
        cur = f"{cur}\n{ln}" if cur else ln
    if cur:
        out.append(cur)
    return out


def _post(content: str, post=None) -> bool:
    if post is not None:
        return bool(post(content))
    body = json.dumps({"username": NAME, "content": content, "allowed_mentions": {"parse": []}}).encode("utf-8")
    req = urllib.request.Request(WEBHOOK, data=body, method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "village-chat-relay"})
    try:
        with urllib.request.urlopen(req, timeout=10):
            return True
    except urllib.error.HTTPError as e:
        if e.code == 429:              # 속도 제한 - 다음 번에 다시
            return False
        print(f"[대화 중계] 웹훅 오류 HTTP {e.code}")
        return True                    # 다른 오류는 버린다 (같은 글로 계속 막히지 않게)
    except (OSError, socket.timeout) as e:
        print(f"[대화 중계] 보내기 실패: {type(e).__name__}")
        return False


def flush(post=None) -> int:
    """모인 줄을 보내고 보낸 메시지 수를 돌려준다. 실패한 묶음은 앞에 되돌려 둔다."""
    with _lock:
        lines, _queue[:] = list(_queue), []
    sent = 0
    chunks = _chunks(lines)
    for i, c in enumerate(chunks):
        if not _post(c, post):
            rest = "\n".join(chunks[i:]).split("\n")
            with _lock:
                _queue[:0] = rest
            break
        sent += 1
        time.sleep(0.5)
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
