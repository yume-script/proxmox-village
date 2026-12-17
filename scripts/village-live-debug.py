#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""머리 위 '재생중' 뱃지가 왜 안 뜨는지 호스트에서 진단한다.

apps.json 의 status.live 가 켜진 앱마다:
  1) 상태 조회(MCP/HTTP)가 응답을 받았는지,
  2) 받은 JSON 의 '구조'(키 이름만, 값은 마스킹),
  3) live 자동 감지 필드가 맞았는지,
  4) 최종 live(true/false) 와 제목 추출 성공 여부
를 출력한다.

실제 제목/사용자명/IP 같은 문자열 '값'은 찍지 않고 타입·길이만 보여주므로
출력 전체를 그대로 붙여넣어 공유해도 안전하다.

사용:  cd proxmox-village && python3 scripts/village-live-debug.py
        (특정 앱만:  python3 scripts/village-live-debug.py 앱이름 ...)
"""
import importlib.util
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.dirname(HERE)


def _load_server():
    sys.path.insert(0, PROJ)
    spec = importlib.util.spec_from_file_location("srv", os.path.join(PROJ, "server.py"))
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except SystemExit:
        pass
    return mod


def mask(v, depth=0):
    """값을 구조만 남기고 마스킹: dict→키별 타입, list→길이+첫 원소 구조,
    문자열→str(len=N), 숫자/불리언→그대로(안전)."""
    if isinstance(v, dict):
        if depth >= 7:
            return "{...%d keys...}" % len(v)
        return {k: mask(val, depth + 1) for k, val in list(v.items())[:40]}
    if isinstance(v, list):
        head = mask(v[0], depth + 1) if v else None
        return "[%d items] first=%s" % (len(v), head)
    if isinstance(v, str):
        return "str(len=%d)" % len(v)
    if isinstance(v, bool) or v is None or isinstance(v, (int, float)):
        return v
    return type(v).__name__


def main():
    srv = _load_server()
    try:
        import appsource
        cfg = appsource.load_apps(srv.APPS_PATH)
    except Exception as ex:  # noqa: BLE001
        print("apps.json 로드 실패:", ex)
        return 1
    want = set(a.lower() for a in sys.argv[1:])
    rows = [c for c in cfg if isinstance(c.get("status"), dict)]
    if want:
        rows = [c for c in rows if str(c.get("name", "")).lower() in want]
    if not rows:
        print("status 설정이 있는 앱이 없습니다. (apps.json 의 각 앱에 status.live 가 있는지 확인)")
        return 0

    print("APPS_PATH =", srv.APPS_PATH)
    print("자동 감지 필드:", ", ".join(srv._LIVE_AUTO_FIELDS))
    print("=" * 60)
    for c in rows:
        name = c.get("name")
        st = c.get("status") or {}
        live_cfg = st.get("live")
        live_on = live_cfg not in (None, False)
        transport = "mcp" if isinstance(st.get("mcp"), dict) else (
            "http" if isinstance(st.get("http"), dict) else "(없음)")
        print("■ 앱:", name)
        print("  status.live 설정:", json.dumps(live_cfg, ensure_ascii=False),
              "→ live 추적", "켜짐" if live_on else "꺼짐(뱃지는 CPU 기준으로만 뜸)")
        print("  상태 조회 방식:", transport)
        if transport == "(없음)":
            print("  ⚠ status.mcp 도 status.http 도 없어 조회할 수 없음.")
            print("-" * 60)
            continue

        if isinstance(st.get("mcp"), dict):
            st_ok, text = srv.mcp_tool_call(st["mcp"], srv.STATUS_TIMEOUT)
        else:
            st_ok, text = srv.http_status_fetch(st["http"], srv.STATUS_TIMEOUT)
        if not st_ok:
            print("  ⚠ 조회 실패:", text)   # 상태코드·사유 포함(값 마스킹 아님 — 서버 메시지)
            print("-" * 60)
            continue
        print("  응답 길이:", len(text), "bytes")
        try:
            data = json.loads(text)
            print("  JSON 구조(값 마스킹):")
            print("   ", json.dumps(mask(data), ensure_ascii=False)[:1200])
        except ValueError:
            print("  ⚠ JSON 파싱 실패 — 앞부분:", repr(text[:120]))
            print("-" * 60)
            continue

        if isinstance(data, dict):
            hits = []
            for f in srv._LIVE_AUTO_FIELDS:
                ok, val = srv._dig(data, f)
                if ok:
                    hits.append("%s=%s" % (f, "truthy" if srv._truthy(val) else "falsy"))
            print("  자동감지 매칭:", ", ".join(hits) if hits else "(어느 필드도 없음 ← 형식 미지원 가능성)")

        live_val = srv._eval_live(st, text) if live_on else None
        title = srv._now_title(text) if (live_on and live_val) else ""
        print("  ⇒ 최종 live =", live_val, "| 제목 추출:",
              ("성공(len=%d)" % len(title)) if title else "없음")
        print("-" * 60)
    print("힌트: live=False 인데 실제 재생 중이면, 위 'JSON 구조'에서 재생 여부를 나타내는")
    print("      필드를 찾아 apps.json 의 status.live={\"field\":\"그필드경로\"} 로 지정하세요.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
