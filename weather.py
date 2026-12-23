# -*- coding: utf-8 -*-
"""날씨 현황판 — Open-Meteo(키 불필요)에서 현재 날씨를 받아 /api/weather 로 내준다.

브라우저가 몇 개든 밖으로 나가는 요청은 10분에 한 번. 실패하면 1분 쉬고, 그동안은 직전 값을 보여 준다.

  PROXMOX_VILLAGE_WEATHER_NAME  판에 적는 지역 이름 (기본 광주)
  PROXMOX_VILLAGE_WEATHER_LAT   위도 (기본 35.1595 — 광주광역시청)
  PROXMOX_VILLAGE_WEATHER_LON   경도 (기본 126.8526)
"""
import json
import os
import threading
import time
import urllib.request


def _float(key, default):
    try:
        return float(os.getenv(key, "").strip() or default)
    except ValueError:
        return default


NAME = os.getenv("PROXMOX_VILLAGE_WEATHER_NAME", "").strip() or "광주"
URL = ("https://api.open-meteo.com/v1/forecast"
       f"?latitude={_float('PROXMOX_VILLAGE_WEATHER_LAT', 35.1595)}"
       f"&longitude={_float('PROXMOX_VILLAGE_WEATHER_LON', 126.8526)}"
       "&current=temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,"
       "wind_speed_10m,precipitation,is_day"
       "&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max"
       "&wind_speed_unit=ms&timezone=Asia%2FSeoul&forecast_days=1")
CACHE_TTL = 600      # 새로 받는 간격(초)
RETRY = 60           # 실패한 뒤 쉬는 시간
STALE_AFTER = 5400   # 이보다 오래된 값은 '지난 값'으로 표시

_lock = threading.Lock()   # 받는 중인 스레드는 하나만
_last = None               # 마지막으로 받은 값
_next = 0.0                # 다음에 받을 시각


def _get_weather_code(code, is_day):
    codes = {
        0: ("맑음", "☀️" if is_day else "🌙"),
        1: ("대체로 맑음", "🌤️" if is_day else "🌙"),
        2: ("구름 조금", "⛅" if is_day else "☁️"),
        3: ("흐림", "☁️"),
        45: ("안개", "🌫️"), 48: ("안개", "🌫️"),
        51: ("이슬비", "🌦️"), 53: ("이슬비", "🌦️"), 55: ("이슬비", "🌦️"),
        56: ("어는 이슬비", "🌧️"), 57: ("어는 이슬비", "🌧️"),
        61: ("약한 비", "🌧️"), 63: ("비", "🌧️"), 65: ("강한 비", "🌧️"),
        66: ("어는 비", "🌧️"), 67: ("어는 비", "🌧️"),
        71: ("약한 눈", "🌨️"), 73: ("눈", "🌨️"), 75: ("많은 눈", "❄️"),
        77: ("싸락눈", "🌨️"),
        80: ("소나기", "🌦️"), 81: ("소나기", "🌦️"), 82: ("강한 소나기", "⛈️"),
        85: ("소낙눈", "🌨️"), 86: ("소낙눈", "🌨️"),
        95: ("뇌우", "⛈️"), 96: ("뇌우", "⛈️"), 99: ("뇌우", "⛈️"),
    }
    return codes.get(code, ("—", "🌡️"))


def _fetch():
    with urllib.request.urlopen(URL, timeout=6) as r:
        data = json.loads(r.read().decode("utf-8"))
    cur, day = data["current"], data["daily"]
    is_day = bool(cur["is_day"])
    text, icon = _get_weather_code(cur["weather_code"], is_day)
    return {
        "ok": True, "name": NAME, "text": text, "icon": icon, "code": cur["weather_code"], "is_day": is_day,
        "temp": cur["temperature_2m"], "feels": cur["apparent_temperature"],
        "humidity": cur["relative_humidity_2m"], "wind": cur["wind_speed_10m"], "rain": cur["precipitation"],
        "max": day["temperature_2m_max"][0], "min": day["temperature_2m_min"][0],
        "pop": day["precipitation_probability_max"][0],
        "time": cur["time"][11:16], "ts": time.time(),
    }


def snapshot():
    global _last, _next
    # 직전 값이 있으면 다른 스레드가 받는 동안 기다리지 않는다.
    if time.time() >= _next and _lock.acquire(blocking=_last is None):
        try:
            if time.time() >= _next:
                try:
                    _last = _fetch()
                    _next = time.time() + CACHE_TTL
                except Exception:  # noqa: BLE001  (연결 실패·형식 변경 — 판에는 직전 값)
                    _next = time.time() + RETRY
        finally:
            _lock.release()
    if _last is None:
        return {"ok": False, "name": NAME}
    return {**_last, "stale": time.time() - _last["ts"] > STALE_AFTER}
