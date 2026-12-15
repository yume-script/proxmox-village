#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Proxmox Village 실행 런처.

    python3 run.py

서버를 띄우고 기본 브라우저로 마을 화면을 연다. 브라우저를 열지 않으려면
--no-browser 를 붙인다. 설정은 모두 환경 변수로 한다(server.py 상단 주석 참고).
"""
import sys
import threading
import time
import webbrowser

import server


def main():
    open_browser = "--no-browser" not in sys.argv
    url = f"http://{server.BIND_HOST}:{server.PORT}/"
    if open_browser:
        def _open():
            time.sleep(0.8)
            try:
                webbrowser.open(url)
            except Exception:
                pass
        threading.Thread(target=_open, daemon=True).start()
    server.main()


if __name__ == "__main__":
    main()
