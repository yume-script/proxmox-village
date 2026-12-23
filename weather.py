# -*- coding: utf-8 -*-
"""날씨 현황판 — 네이버 날씨 페이지에서 현재 날씨를 읽어 /api/weather 로 내준다.

페이지 안의 `var blockApiResult = {...}` JSON 을 쓴다(화면 태그보다 덜 바뀐다). 네이버가 구조를 바꾸면
로그(journalctl)에 '날씨 받기 실패'가 남고, 판에는 직전 값이 '지난 값'으로 보인다.
브라우저가 몇 개든 네이버로 가는 요청은 10분에 한 번, 실패하면 5분 쉰다.

  PROXMOX_VILLAGE_WEATHER_NAME  판에 적는 지역 이름 (기본 광주)
  PROXMOX_VILLAGE_WEATHER_CODE  네이버 지역 코드 = weather.naver.com/today/<코드>
                                (기본 18210101 — 동구 대인동, 네이버가 '광주 날씨'에 쓰는 기준)
"""
import gzip
import json
import os
import threading
import time
import urllib.request

NAME = os.getenv("PROXMOX_VILLAGE_WEATHER_NAME", "").strip() or "광주"
CODE = os.getenv("PROXMOX_VILLAGE_WEATHER_CODE", "").strip() or "18210101"
URL = "https://weather.naver.com/today/" + CODE
CACHE_TTL = 600      # 새로 받는 간격(초)
RETRY = 300          # 실패한 뒤 쉬는 시간
STALE_AFTER = 5400   # 이보다 오래된 값은 '지난 값'으로 표시

_lock = threading.Lock()   # 받는 중인 스레드는 하나만
_last = None               # 마지막으로 받은 값
_next = 0.0                # 다음에 받을 시각


# 날씨 글(wetrTxt)에 이 말이 들어 있으면 그 그림. 위에서부터 먼저 맞는 것.
ICONS = [("뇌우", "⛈️"), ("낙뢰", "⛈️"), ("번개", "⛈️"), ("눈", "🌨️"), ("소나기", "🌦️"), ("빗방울", "🌦️"), ("비", "🌧️"),
         ("안개", "🌫️"), ("박무", "🌫️"), ("연무", "🌫️"), ("황사", "😷"), ("흐", "☁️"), ("구름많", "🌥️"),
         ("구름조금", "🌤️"), ("맑", "☀️")]
NIGHT = {"🌥️": "☁️", "🌤️": "🌙", "☀️": "🌙"}


def _icon(text, is_day):
    icon = next((i for word, i in ICONS if word in text.replace(" ", "")), "🌡️")
    return icon if is_day else NIGHT.get(icon, icon)


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):      # 네이버는 값이 없으면 "-" 나 null
        return None


def parse(html):
    """페이지 → 현황판 값. 지역이 다르거나 현재 기온이 없으면 예외."""
    mark = "var blockApiResult = "
    data = json.JSONDecoder().raw_decode(html, html.index(mark) + len(mark))[0]["results"]["choiceResult"]

    def block(name):                     # 키 이름이 "weeklyFcast~~1" 꼴
        return next(v for k, v in data.items() if k.split("~~")[0] == name)

    now = block("nowSynthesisFcast")["nowFcast"]
    if now["naverRgnCd"] != CODE:        # 모르는 코드면 네이버가 접속 위치의 동네를 준다
        raise ValueError(f"지역 코드 {CODE} 가 없음")
    stamp = now["fcastYmdt"]             # 20261223183000
    hour = int(stamp[8:10])
    text = now["wetrTxt"]
    day = next((d for d in block("weeklyFcast")["domesticWeeklyFcastList"] if d["aplYmd"] == stamp[:8]), {})
    pops = [_num(day.get(k)) for k in (("amRainProb", "pmRainProb") if hour < 12 else ("pmRainProb",))]
    pops = [p for p in pops if p is not None]
    try:
        sun = next(d for d in block("sunRiseSet")["sunRiseSetList"] if d["aplYmd"] == stamp[:8])
        rise, sset = (f"{sun[k][:2]}:{sun[k][2:4]}" for k in ("sriseTm", "ssetTm"))
    except (StopIteration, KeyError, TypeError):   # 해 시각이 없어도 날씨는 보여 준다
        rise = sset = None
    is_day = (rise or "07:00") <= f"{stamp[8:10]}:{stamp[10:12]}" < (sset or "18:00")
    out = {
        "ok": True, "name": NAME, "area": f"{now['mareaNm']} {now['sareaNm']}".strip(),
        "text": text, "icon": _icon(text, is_day), "is_day": is_day, "sunrise": rise, "sunset": sset,
        "temp": _num(now["tmpr"]), "feels": _num(now.get("stmpr")), "humidity": _num(now.get("humd")),
        "wind": _num(now.get("windSpd")), "rain": _num(now.get("oneHourRainAmt")),
        "max": _num(day.get("maxTmpr")), "min": _num(day.get("minTmpr")), "pop": max(pops) if pops else None,
        "time": f"{stamp[8:10]}:{stamp[10:12]}", "ts": time.time(),
    }
    if out["temp"] is None:
        raise ValueError("현재 기온이 없음")
    return out


def _fetch():
    req = urllib.request.Request(URL, headers={"User-Agent": "proxmox-village/1.0", "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(req, timeout=8) as r:
        body = r.read()
        if r.headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
    return parse(body.decode("utf-8", "replace"))


def snapshot():
    global _last, _next
    # 직전 값이 있으면 다른 스레드가 받는 동안 기다리지 않는다.
    if time.time() >= _next and _lock.acquire(blocking=_last is None):
        try:
            if time.time() >= _next:
                try:
                    _last = _fetch()
                    _next = time.time() + CACHE_TTL
                except Exception as e:  # noqa: BLE001  (연결 실패·형식 변경 — 판에는 직전 값)
                    print(f"  날씨 받기 실패: {type(e).__name__}: {e}", flush=True)
                    _next = time.time() + RETRY
        finally:
            _lock.release()
    if _last is None:
        return {"ok": False, "name": NAME}
    return {**_last, "stale": time.time() - _last["ts"] > STALE_AFTER}
