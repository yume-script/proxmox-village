# -*- coding: utf-8 -*-
"""주민 잡담에 섞을 오늘 뉴스 제목(life.py 가 쓴다). 생활·문화·여행 RSS 에서 제목만 받아 생활 이야기만 고른다.

부고·인사·경기 결과표, 사건·사고·재난·전쟁·정치·경제·행정·기업 홍보, 연예인 사생활 기사는 잡담거리로 쓰지 않는다.
제목은 바깥에서 온 글이라 자료로만 다룬다(지시로 읽지 않게 프롬프트에 적는다).

  PROXMOX_VILLAGE_LIFE_NEWS   RSS 주소들, 쉼표로 (기본은 아래 FEEDS, "off" 면 안 씀)
"""
import html
import os
import random
import re
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

_env = os.getenv("PROXMOX_VILLAGE_LIFE_NEWS", "").strip()
FEEDS = [] if _env == "off" else [("", u.strip()) for u in _env.split(",") if u.strip()] or [
    ("경향신문", "https://www.khan.co.kr/rss/rssdata/life_news.xml"),
    ("연합뉴스", "https://www.yna.co.kr/rss/culture.xml"),
    ("한국경제", "https://www.hankyung.com/feed/life"),
    ("동아일보", "https://rss.donga.com/lifeinfo.xml"),
    ("동아일보", "https://rss.donga.com/travel.xml"),
    ("동아일보", "https://rss.donga.com/health.xml")]
REFRESH = 3600
MAX_AGE = 24 * 3600
SKIP = re.compile(
    r"^\s*[\[<(]|부고|별세|사망|숨[져진지]|시신|유족|빈소|추모|참사|사고|화재|폭발|붕괴|추락|침몰|지진|홍수|재난|부상|중태|환자|확진|감염|"
    r"살인|살해|폭행|성폭|성추행|성범죄|마약|음주|도박|사기|횡령|범죄|범행|경찰|검찰|체포|구속|기소|재판|징역|법원|판결|소송|고소|고발|수사|의혹|논란|갑질|해킹|유출|자살|극단|"
    r"전쟁|공습|미사일|폭격|휴전|키이우|러시아|우크라|이스라엘|가자|북한|테러|난민|"
    r"대통령|국회|의원|여당|야당|민주당|국민의힘|정당|총선|대선|탄핵|계엄|장관|노조|파업|시위|집회|"
    r"결혼|이혼|임신|출산|열애|결별|파경|불륜|투병|퇴출|해고|파산|부도")
# 정치·경제·행정·기업 홍보
DRY = re.compile(
    r"반대|개편|이전계획|기관|매장|주차장|정부|정책|제도|법안|개정|규제|예산|세금|행정|도지사|시장[ ,·…]|군수|구청장|시의회|도의회|공공기관|유치|협약|MOU|공모|선정|지정|취임|선임|인사|수상|표창|기부|"
    r"주가|코스피|코스닥|증시|금리|환율|물가|부동산|분양|매출|실적|영업이익|투자|수출|관세|은행|금융|농협|그룹|브랜드|제약|임상|허가|출시|신약|병원|의료|보험|반도체|서버|조계종|총무원|외신|美|中|北|日|러[ ·]|美")
# 이 가운데 하나는 있어야 생활 이야기로 본다
LIFE = re.compile(
    r"축제|여행|나들이|둘레길|산책|공원|바다|숲|온천|캠핑|등산|한옥|골목|전통시장|음식|맛집|밥|묵은쌀|요리|레시피|김치|국수|라면|커피|빵|디저트|과일|제철|간식|"
    r"날씨|추위|한파|첫눈|함박눈|겨울|봄|여름|가을|크리스마스|성탄|산타|캐럴|설날|새해|반려|강아지|고양이|멍냥|동물|"
    r"운동|걷기|수면|숙면|꿀잠|피부|주름|탈모|모발|비법|습관|건강|취미|살림|청소|정리|육아|어린이|사우나|목욕|패션|장난감|유행|트렌드|"
    r"책|서점|도서관|동화|전시|공연|영화|드라마|음악|뮤지컬|연극|발레|박물관|미술관|그림|클래식|별자리|추억")
_cache = {"ts": 0.0, "items": []}


def _when(it):
    s = (it.findtext("pubDate") or it.findtext("{http://purl.org/dc/elements/1.1/}date") or "").strip()
    d = datetime.fromisoformat(s) if s[:4].isdigit() else parsedate_to_datetime(s)
    return (d if d.tzinfo else d.replace(tzinfo=timezone(timedelta(hours=9)))).timestamp()


def parse(raw, now, source=""):
    """RSS → [{title, link, source}] (하루 안의 생활 이야기만)"""
    if b"<!ENTITY" in raw[:4096]:
        return []
    out = []
    for it in ET.fromstring(raw).iter("item"):
        title = " ".join(html.unescape(it.findtext("title") or "").split())
        link = (it.findtext("link") or "").strip()
        try:
            age = now - _when(it)
        except (TypeError, ValueError):
            continue
        if 10 <= len(title) <= 80 and -3600 < age < MAX_AGE and LIFE.search(title) and not SKIP.search(title) and not DRY.search(title):
            out.append({"title": title, "link": link if link.startswith("https://") else "", "source": source})
    return out


def _refresh(now):
    _cache["ts"] = now                 # 실패해도 한 시간 뒤에 다시
    items, seen = [], set()
    for source, url in FEEDS:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (RSS reader)"})
            with urllib.request.urlopen(req, timeout=8) as r:
                got = parse(r.read(1_500_000), now, source)
        except Exception as e:  # noqa: BLE001  — 뉴스가 없으면 다른 이야기를 한다
            print(f"[life] 뉴스 받기 실패: {type(e).__name__}")
            continue
        for x in got[:20]:
            if x["title"] not in seen:
                seen.add(x["title"])
                items.append(x)
    if items:
        _cache["items"] = items
    elif now - _cache.get("ok", 0) > MAX_AGE:
        _cache["items"] = []
    if items:
        _cache["ok"] = now


def pick(used=(), now=None):
    """아직 이야기하지 않은 오늘 뉴스 하나 {title, link, source}. 없으면 None."""
    now = now or time.time()
    if FEEDS and now - _cache["ts"] > REFRESH:
        _refresh(now)
    left = [x for x in _cache["items"] if x["title"] not in used]
    return random.choice(left) if left else None


if __name__ == "__main__":
    t = 1798118400.0
    item = "<item><title><![CDATA[%s]]></title><link>https://x/%d</link><pubDate>%s</pubDate></item>"
    raw = ("<rss><channel>" + "".join(item % (s, i, d) for i, (s, d) in enumerate((
        ("담양 산타축제 개막…크리스마스 낭만 가득", "Thu, 24 Dec 2026 18:54:55 +0900"),
        ("[부고] 아무개 씨 모친상 알림입니다", "Thu, 24 Dec 2026 18:54:55 +0900"),
        ("배우 아무개, 결혼 발표하고 활동 계속", "Thu, 24 Dec 2026 18:54:55 +0900"),
        ("시장, 겨울 축제 예산 확대 정책 발표", "Thu, 24 Dec 2026 18:54:55 +0900"),
        ("코스피 하락 마감, 외국인 매도 이어져", "Thu, 24 Dec 2026 18:54:55 +0900"),
        ("지난주에 열린 축제 이야기 모아 보기", "Thu, 17 Dec 2026 18:54:55 +0900")))) + "</channel></rss>").encode()
    got = parse(raw, t)
    assert [x["link"] for x in got] == ["https://x/0"], got
    assert parse(raw.replace(b"<pubDate>Thu, 24 Dec 2026 18:54:55 +0900</pubDate>", b"<date xmlns='http://purl.org/dc/elements/1.1/'>2026-12-24T18:54:55+09:00</date>"), t)
    _cache.update(ts=t, items=got)
    assert pick(now=t)["title"].startswith("담양") and pick([got[0]["title"]], now=t) is None
    print("ok")
