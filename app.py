# -*- coding: utf-8 -*-
"""스텔 타임즈 (STELL TIMES) — 백엔드.

스텔라이브 멤버 14명의 치지직 생방송 현황, 공식/멤버 X, 공식/멤버 유튜브 새 영상,
스텔라이브 공식 공지를 모아 페이지에 JSON 으로 넘긴다.

- /api/load    : 페이지가 열릴 때 앱이 호출. 내용만 담는다(시각 같은 매번 바뀌는 값 없음).
- /api/live    : 실시간 생방송 현황 + fetched_at. 페이지가 다시 보일 때(visibilitychange) 호출.
- /api/refresh : 모든 소스를 강제로 다시 확인 + fetched_at + 소스 상태.

캐시는 DATA_DIR 안 SQLite 파일. 앱이 열리기 전 마지막 데이터가 있으면 그것을 쓰고,
네트워크가 실패하면 오래된 캐시 → 내장 시드 순으로 폴백한다.
"""
import email.utils
import html
import json
import os
import re
import sqlite3
import sys
import tempfile
import threading
import time
import webbrowser
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone

import requests
from flask import Flask, abort, jsonify, send_from_directory

def _is_frozen():
    """PyInstaller 등으로 묶인 단독 실행 파일 안에서 도는지."""
    return bool(getattr(sys, "frozen", False)) or bool(getattr(sys, "_MEIPASS", None))


def resource_dir():
    """화면(index.html)·manifest·sw.js·icons 가 들어 있는 폴더.

    - 일반 실행(python app.py): 이 파일이 있는 폴더.
    - PyInstaller --onefile: 묶은 리소스가 풀린 임시 폴더(sys._MEIPASS).
    """
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return meipass
    return os.path.dirname(os.path.abspath(__file__))


def user_data_dir():
    """캐시(SQLite)와 로그를 두는 사용자 폴더(실행 파일의 임시 풀림 폴더가 아닌 곳)."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA", "").strip() or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    elif sys.platform == "darwin":
        base = os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    else:
        base = os.environ.get("XDG_DATA_HOME", "").strip() or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "StellTimes")


def data_dir():
    """SQLite 캐시 폴더.

    - DATA_DIR 환경변수가 있으면 그곳.
    - 단독 실행 파일(PyInstaller)이면 읽기 전용에 가까운 임시 풀림 폴더(_MEIPASS) 대신
      사용자 폴더(%LOCALAPPDATA%\\StellTimes 등)에 둔다 — 앱을 껐다 켜도 캐시가 남는다.
    - 소스에서 바로 실행할 때는 기존처럼 시스템 임시 폴더.
    """
    env = os.environ.get("DATA_DIR", "").strip()
    if env:
        return env
    if _is_frozen():
        return user_data_dir()
    return os.path.join(tempfile.gettempdir(), "stell-times-data")


BASE_DIR = resource_dir()
RESOURCE_DIR = BASE_DIR
ICON_DIR = os.path.join(BASE_DIR, "icons")

app = Flask(__name__)
try:
    app.json.ensure_ascii = False
except Exception:  # 아주 오래된 Flask
    app.config["JSON_AS_ASCII"] = False

KST = timezone(timedelta(hours=9))
DATA_DIR = data_dir()
DB_PATH = os.path.join(DATA_DIR, "stell_times_cache.sqlite3")

UA = "Mozilla/5.0 (Linux; Android 13; StellTimes/1.0)"
LIVE_URL = "https://steldatabase.onrender.com/api/chzzk/batch-live"
SITE_URL = "https://steldatabase.onrender.com/api/site-data"
X_RSS = "https://teapawt.org/{handle}/rss"
YT_RSS = "https://www.youtube.com/feeds/videos.xml?channel_id={cid}"
NEWS_RSS = "https://stellive.me/news/rss"

# ---------------------------------------------------------------- 소스 TTL(초)
TTL = {
    "live": 30,
    "news": 600,
    "x:official": 300,
    "yt:official": 300,
    "site": 900,
    "x:m:*": 900,
    "yt:m:*": 900,
}
FAIL_RETRY = 75          # 실패한 소스는 이 간격 뒤에만 다시 시도
LOAD_BUDGET = 5.8        # /api/load 가 네트워크를 기다려 주는 최대 초 (요청 한도 10초)
LIVE_BUDGET = 4.0
REFRESH_BUDGET = 6.2

# ---------------------------------------------------------------- 멤버
# 치지직 채널 ID · X 핸들 · 유튜브 핸들/채널 ID는 steldatabase.onrender.com/members/<key> 의
# 공개 프로필 링크(sameAs)와 각 채널 페이지에서 2026-12-29에 확인한 값.
MEMBERS = [
    # 1기 에버리스 EVERYS
    {"key": "yuni", "name": "아야츠노 유니", "short": "유니", "gen": "1기", "unit": "EVERYS",
     "x": "AyatsunoYuni", "yt": "@ayatsunoyuni", "yt_id": "UClbYIn9LDbbFZ9w2shX3K0g", "chzzk": "45e71a76e949e16a34764deb962f9d9f"},
    {"key": "huya", "name": "사키하네 후야", "short": "후야", "gen": "1기", "unit": "EVERYS",
     "x": "SakihaneHuya", "yt": "@Sakihanechannel", "yt_id": "UC0YQnenKBCu5sGb7H61n6HA", "chzzk": "36ddb9bb4f17593b60f1b63cec86611d"},
    # 2기 유니버스 UNIVERSE
    {"key": "hina", "name": "시라유키 히나", "short": "히나", "gen": "2기", "unit": "UNIVERSE",
     "x": "Shirayukihina_", "yt": "@shirayukihina", "yt_id": "UC1afpiIuBDcjYlmruAa0HiA", "chzzk": "b044e3a3b9259246bc92e863e7d3f3b8"},
    {"key": "mashiro", "name": "네네코 마시로", "short": "마시로", "gen": "2기", "unit": "UNIVERSE",
     "x": "NenekoMashiro", "yt": "@neneko_mashiro", "yt_id": "UC_eeSpMBz8PG4ssdBPnP07g", "chzzk": "4515b179f86b67b4981e16190817c580"},
    {"key": "rize", "name": "아카네 리제", "short": "리제", "gen": "2기", "unit": "UNIVERSE",
     "x": "AkaneLize", "yt": "@akanelize", "yt_id": "UC7-m6jQLinZQWIbwm9W-1iw", "chzzk": "4325b1d5bbc321fad3042306646e2e50"},
    {"key": "tabi", "name": "아라하시 타비", "short": "타비", "gen": "2기", "unit": "UNIVERSE",
     "x": "ArahashiTabi", "yt": "@arahashitabi", "yt_id": "UCAHVQ44O81aehLWfy9O6Elw", "chzzk": "a6c4ddb09cdb160478996007bff35296"},
    # 3기 클리셰 CLICHÉ
    {"key": "shibuki", "name": "텐코 시부키", "short": "시부키", "gen": "3기", "unit": "CLICHÉ",
     "x": "TenkoShibuki", "yt": "@tenkoshibuki", "yt_id": "UCYxLMfeX1CbMBll9MsGlzmw", "chzzk": "64d76089fba26b180d9c9e48a32600d9"},
    {"key": "rin", "name": "아오쿠모 린", "short": "린", "gen": "3기", "unit": "CLICHÉ",
     "x": "AokumoRin", "yt": "@aokumorin", "yt_id": "UCQmcltnre6aG9SkDRYZqFIg", "chzzk": "516937b5f85cbf2249ce31b0ad046b0f"},
    {"key": "nana", "name": "하나코 나나", "short": "나나", "gen": "3기", "unit": "CLICHÉ",
     "x": "HanakoNana_", "yt": "@hanako_nana", "yt_id": "UCcA21_PzN1EhNe7xS4MJGsQ", "chzzk": "4d812b586ff63f8a2946e64fa860bbf5"},
    {"key": "riko", "name": "유즈하 리코", "short": "리코", "gen": "3기", "unit": "CLICHÉ",
     "x": "YuzuhaRiko", "yt": "@yuzuhariko", "yt_id": "UCj0c1jUr91dTetIQP2pFeLA", "chzzk": "8fd39bb8de623317de90654718638b10"},
    # 4기 어비스 ABYSS
    {"key": "toa", "name": "시즈키 토아", "short": "토아", "gen": "4기", "unit": "ABYSS",
     "x": "ShizukiToa_", "yt": "@ShizukiToa", "yt_id": "UClcSEuDF_g_6g4snw_nAavw", "chzzk": "2299fad4bebb504b0978e1ec08b2f7d3"},
    {"key": "ran", "name": "코가네 랑", "short": "랑", "gen": "4기", "unit": "ABYSS",
     "x": "CoganeRang", "yt": "@coganerang", "yt_id": "UCQ6LlsI7Bbj2yhSqLMI1gGA", "chzzk": "c657aa3592260a2b59669a72ec151936"},
    {"key": "hiyori", "name": "하나요 히요리", "short": "히요리", "gen": "4기", "unit": "ABYSS",
     "x": "HanayoHiyori", "yt": "@HanayoHiyori", "yt_id": "UCHAr9pWGS30akL4MQCQT4uQ", "chzzk": "49d2c3cf8f0b2843d934ec15e82bb54c"},
    {"key": "mary", "name": "토키노 메리", "short": "메리", "gen": "4기", "unit": "ABYSS",
     "x": "TokinoMary", "yt": "@TokinoMaryChannel", "yt_id": "UCGSt1yNG5l-jpYRLpJ5oNtA", "chzzk": "792acf9ca28b42918710327e14b06b68"},
]

# 생방송 판정에 함께 넣는 대표·공식 채널 (멤버 아님)
ENTITIES_EXTRA = [
    {"key": "gangji", "name": "강지", "short": "강지", "gen": "대표", "unit": "대표",
     "x": "GANGZIIII", "yt": "@GANGZI1", "yt_id": "", "chzzk": "b5ed5db484d04faf4d150aedd362f34b", "role": "ceo"},
    {"key": "stellive", "name": "스텔라이브 공식", "short": "공식", "gen": "공식", "unit": "STELLIVE",
     "x": "StelLive_kr", "yt": "@stellive_official", "yt_id": "", "chzzk": "19756e03390de6b00dad0db88e0bb058", "role": "official"},
]
OFFICIAL_YT_ID = "UC2b4WRE5BZ6SIUWBeJU8rwg"
OFFICIAL_X = "StelLive_kr"

ENTITIES = MEMBERS + ENTITIES_EXTRA


def _public(m):
    return {
        "key": m["key"], "name": m["name"], "short": m["short"],
        "gen": m["gen"], "unit": m["unit"], "role": m.get("role", "member"),
        "x": m["x"], "yt": m["yt"], "chzzk": m["chzzk"],
        "url_x": "https://x.com/" + m["x"],
        "url_yt": "https://www.youtube.com/" + m["yt"],
        "url_chzzk": "https://chzzk.naver.com/" + m["chzzk"],
    }


MEMBERS_OUT = [_public(m) for m in ENTITIES]

# ---------------------------------------------------------------- 다가오는 일정
BUILTIN_EVENTS = [
    {"id": "ev-huya-outfit", "title": "사키하네 후야 신의상 공개", "start": "2026-12-30T18:00:00+09:00",
     "all_day": False, "kind": "공개",
     "note": "12월 25일 공지에서 공개일이 12월 30일 오후 6시로 안내됐어요.",
     "url": "https://x.com/StelLive_kr/status/2136295988059062672"},
    {"id": "ev-pixiv", "title": "pixiv 일러스트 공모전 마감", "start": "2026-12-31T23:59:00+09:00",
     "all_day": False, "kind": "마감", "note": ""},
    {"id": "ev-xmas-goods", "title": "크리스마스 한정 굿즈 · 아크릴 스탠드 14종 판매 마감", "start": "2027-01-01T23:59:00+09:00",
     "all_day": False, "kind": "마감", "note": "",
     "url": "https://stellive.me/news/288331"},
    {"id": "ev-hina-bday", "title": "시라유키 히나 생일", "start": "2027-01-05T00:00:00+09:00",
     "all_day": True, "kind": "생일", "note": "",
     "url": "https://steldatabase.onrender.com/members/hina"},
    {"id": "ev-yuni-4th", "title": "아야츠노 유니 데뷔 4주년", "start": "2027-01-08T00:00:00+09:00",
     "all_day": True, "kind": "기념일", "note": "2023년 1월 8일 데뷔",
     "url": "https://steldatabase.onrender.com/members/yuni"},
]

# ---------------------------------------------------------------- 시드 (네트워크 실패 시 첫 화면용)
SEED_NEWS = [
    {"id": "news:288380", "title": "2026 시즈키 토아 생일 한정 굿즈 판매 마감 임박 안내",
     "text": "토아님의 2026년 생일을 기념하여 출시된 <2026 시즈키 토아 생일 굿즈> 예약 판매가 오늘 종료됩니다! 판매는 2026년 12월 22일 (화) 오후 11시 59분까지.",
     "published_at": 1797908417000, "url": "https://stellive.me/news/288380"},
]
SEED_X_OFFICIAL = [
    {"id": "x:2136295988059062672", "source": "official", "author": "StelLive_kr",
     "text": "안녕하세요, 파스텔 여러분! 스텔라이브 에버리스 사키하네 후야님의 새로운 의상이 공개됩니다! 과연 어떤 신의상일지! 공식카페의 '후야의 신의상 예측 게시판'을 통해 여러분의 창의력을 뽐내 주세요! 💜사키하네 후야 신의상 공개🐲 12월 30일 오후 6시",
     "published_at": 1798167628000, "url": "https://x.com/StelLive_kr/status/2136295988059062672"},
]
SEED_YT_OFFICIAL = [
    {"id": "yt:qz_kWk2clkM", "source": "official", "channel": "스텔라이브 STELLIVE OFFICIAL",
     "title": "Must Have Love [Brown Eyed Girls · SG Wannabe] / 스텔라이브 [STELLIVE] cover",
     "published_at": 1798426814000, "url": "https://www.youtube.com/watch?v=qz_kWk2clkM"},
    {"id": "yt:oQoYUMd_AhQ", "source": "official", "channel": "스텔라이브 STELLIVE OFFICIAL",
     "title": "STELLIVE : OUR LITTLE CHRISTMAS 🎄 우리만의 소중한 크리스마스",
     "published_at": 1798106431000, "url": "https://youtu.be/oQoYUMd_AhQ"},
]

# ---------------------------------------------------------------- 캐시 (SQLite)
_INIT = False


def _db():
    global _INIT
    os.makedirs(DATA_DIR, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=5.0)
    con.row_factory = sqlite3.Row
    if not _INIT:
        for _ in range(3):
            try:
                con.execute("PRAGMA journal_mode=WAL")
                con.execute(
                    "CREATE TABLE IF NOT EXISTS cache ("
                    "name TEXT PRIMARY KEY, data_at REAL, attempt_at REAL, ok INTEGER, error TEXT, payload TEXT)"
                )
                con.commit()
                _INIT = True
                break
            except sqlite3.OperationalError:
                time.sleep(0.05)
    return con


def _read_all():
    try:
        con = _db()
        rows = con.execute("SELECT * FROM cache").fetchall()
        con.close()
        return {r["name"]: dict(r) for r in rows}
    except Exception:
        return {}


def _read_cache(name):
    try:
        con = _db()
        r = con.execute("SELECT * FROM cache WHERE name = ?", (name,)).fetchone()
        con.close()
        return dict(r) if r else None
    except Exception:
        return None


def _write_ok(name, payload):
    now = time.time()
    blob = json.dumps(payload, ensure_ascii=False)
    try:
        con = _db()
        con.execute(
            "INSERT INTO cache (name, data_at, attempt_at, ok, error, payload) VALUES (?,?,?,1,NULL,?) "
            "ON CONFLICT(name) DO UPDATE SET data_at=excluded.data_at, attempt_at=excluded.attempt_at, "
            "ok=1, error=NULL, payload=excluded.payload",
            (name, now, now, blob),
        )
        con.commit()
        con.close()
    except sqlite3.OperationalError:
        pass


def _write_fail(name, err):
    now = time.time()
    try:
        con = _db()
        row = con.execute("SELECT payload, data_at FROM cache WHERE name = ?", (name,)).fetchone()
        if row is None:
            con.execute(
                "INSERT OR IGNORE INTO cache (name, data_at, attempt_at, ok, error, payload) VALUES (?,NULL,?,0,?,NULL)",
                (name, now, err),
            )
        else:
            # 이전에 성공해 둔 내용은 그대로 둔다(폴백용)
            con.execute(
                "UPDATE cache SET attempt_at=?, ok=0, error=? WHERE name=?",
                (now, err, name),
            )
        con.commit()
        con.close()
    except sqlite3.OperationalError:
        pass


# ---------------------------------------------------------------- 파싱 도우미
def _clip(text, n):
    text = (text or "").strip()
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _plain(raw):
    """RSS 설명 HTML → 한 줄 평문."""
    if not raw:
        return ""
    t = re.sub(r"(?i)<br\s*/?>", " ", raw)
    t = re.sub(r"(?i)<img[^>]*>", " ", t)
    t = re.sub(r"<[^>]+>", " ", t)
    t = html.unescape(t)
    t = re.sub(r"https?://teapawt\.org/t\.co/\S+", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _rfc822_ms(s):
    if not s:
        return None
    try:
        dt = email.utils.parsedate_to_datetime(s.strip())
    except Exception:
        return None
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


def _iso_ms(s):
    try:
        dt = datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
    except Exception:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


def _get(url, timeout=5.0):
    r = requests.get(url, timeout=(3.0, timeout), headers={"User-Agent": UA, "Accept": "*/*"})
    r.raise_for_status()
    return r


# ---------------------------------------------------------------- 소스 가져오기
def fetch_live():
    raw = _get(LIVE_URL, timeout=4.5).json()
    if not isinstance(raw, dict) or not raw:
        raise ValueError("생방송 목록이 비어 있어요")
    items = {}
    found = 0
    for ent in ENTITIES:
        v = raw.get(ent["key"])
        if not isinstance(v, dict):
            continue
        found += 1
        if v.get("live"):
            cid = str(v.get("channelId") or ent["chzzk"])
            items[ent["key"]] = {
                "live": True,
                "title": str(v.get("title") or "").strip()[:150],
                "category": str(v.get("category") or "").strip()[:40],
                "viewers": int(v.get("viewers") or 0),
                "opened_at": int(v.get("openedAt") or 0) or None,
                "channel_id": cid,
                "url": "https://chzzk.naver.com/live/" + cid,
            }
        else:
            items[ent["key"]] = {"live": False}
    if found == 0:
        raise ValueError("아는 멤버가 없어요")
    return {"items": items}


def fetch_x(handle, source, member_key, limit):
    r = _get(X_RSS.format(handle=handle), timeout=5.0)
    root = ET.fromstring(r.content)
    ch = root.find("channel")
    if ch is None:
        raise ValueError("X 피드 형식이 아니에요")
    out = []
    seen = set()
    for it in ch.findall("item"):
        title = (it.findtext("title") or "").strip()
        if title.startswith("Pinned:"):
            continue
        guid = (it.findtext("guid") or "").strip()
        if not guid or guid in seen:
            continue
        text = _plain(it.findtext("description") or "") or _plain(title)
        if not text or text == "Image":
            continue
        pub = _rfc822_ms(it.findtext("pubDate"))
        if pub is None:
            continue
        seen.add(guid)
        item = {
            "id": "x:" + guid,
            "text": _clip(text, 190),
            "published_at": pub,
            "url": "https://x.com/%s/status/%s" % (handle, guid),
            "source": source,
            "author": handle,
        }
        if member_key:
            item["member"] = member_key
        out.append(item)
    out.sort(key=lambda i: (-i["published_at"], i["id"]))
    return out[:limit]


def fetch_yt(channel_id, source, member_key, limit):
    r = _get(YT_RSS.format(cid=channel_id), timeout=5.0)
    root = ET.fromstring(r.content)
    ns = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}
    if not root.tag.endswith("feed"):
        raise ValueError("유튜브 피드 형식이 아니에요")
    out = []
    for e in root.findall("a:entry", ns):
        vid = (e.findtext("yt:videoId", namespaces=ns) or "").strip()
        title = (e.findtext("a:title", namespaces=ns) or "").strip()
        pub = _iso_ms(e.findtext("a:published", namespaces=ns) or "")
        if not vid or not title or pub is None:
            continue
        item = {
            "id": "yt:" + vid,
            "title": _clip(title, 150),
            "published_at": pub,
            "url": "https://www.youtube.com/watch?v=" + vid,
            "source": source,
            "channel": (e.findtext("a:author/a:name", namespaces=ns) or "").strip()[:60],
        }
        if member_key:
            item["member"] = member_key
        out.append(item)
    out.sort(key=lambda i: (-i["published_at"], i["id"]))
    return out[:limit]


def fetch_news():
    r = _get(NEWS_RSS, timeout=5.5)
    root = ET.fromstring(r.content)
    ch = root.find("channel")
    if ch is None:
        raise ValueError("공지 피드 형식이 아니에요")
    out = []
    for it in ch.findall("item"):
        link = (it.findtext("link") or "").strip()
        title = (it.findtext("title") or "").strip()
        if not link or not title:
            continue
        pub = _rfc822_ms(it.findtext("pubDate"))
        text = _plain(it.findtext("description") or "")
        out.append({
            "id": "news:" + link.rstrip("/").rsplit("/", 1)[-1],
            "title": _clip(title, 120),
            "text": _clip(text, 150),
            "published_at": pub or 0,
            "url": link,
        })
    out.sort(key=lambda i: (-i["published_at"], i["id"]))
    return out[:15]


def fetch_site():
    raw = _get(SITE_URL, timeout=5.0).json()
    evs = raw.get("events") if isinstance(raw, dict) else []
    today_kst = datetime.now(KST).strftime("%Y-%m-%d")
    out = []
    for e in evs or []:
        if not isinstance(e, dict):
            continue
        date = str(e.get("date") or "")[:10]
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", date):
            continue
        if date < today_kst:  # 이미 지난 일정은 넣지 않는다
            continue
        title = str(e.get("title") or "").strip()
        if not title:
            continue
        out.append({
            "id": "site:" + str(e.get("id") or date),
            "title": _clip(title, 90),
            "start": date + "T00:00:00+09:00",
            "all_day": True,
            "kind": "일정",
            "note": "",
            "url": str(e.get("url") or ""),
        })
    return out


def _specs():
    """name → (함수, TTL초)"""
    sp = {
        "live": (fetch_live, TTL["live"]),
        "news": (fetch_news, TTL["news"]),
        "x:official": (lambda: fetch_x(OFFICIAL_X, "official", None, 12), TTL["x:official"]),
        "yt:official": (lambda: fetch_yt(OFFICIAL_YT_ID, "official", None, 12), TTL["yt:official"]),
        "site": (fetch_site, TTL["site"]),
    }
    for m in MEMBERS:
        k = m["key"]
        sp["x:m:" + k] = (lambda m=m: fetch_x(m["x"], "member", m["key"], 3), TTL["x:m:*"])
        sp["yt:m:" + k] = (lambda m=m: fetch_yt(m["yt_id"], "member", m["key"], 2), TTL["yt:m:*"])
    return sp


def _due(name, ttl, rows, now):
    row = rows.get(name)
    if row is None:
        return True
    age = now - (row["attempt_at"] or 0)
    if row["ok"]:
        return age >= ttl
    return age >= min(ttl, FAIL_RETRY)


def ensure(force_all=False, budget=LOAD_BUDGET, only=None):
    """필요한 소스만 병렬로 가져온다. 반환: {name: 'live'|'fail'} (이번 호출에서 시도한 것)"""
    specs = _specs()
    rows = _read_all()
    now = time.time()
    tasks = []
    for name, (fn, ttl) in specs.items():
        if only is not None and name not in only:
            continue
        if force_all or _due(name, ttl, rows, now):
            tasks.append((name, fn))
    states = {}
    if not tasks:
        return states
    ex = ThreadPoolExecutor(max_workers=min(8, len(tasks)))
    fut_map = {ex.submit(fn): name for name, fn in tasks}
    done, not_done = wait(list(fut_map.keys()), timeout=budget)
    for f in done:
        name = fut_map[f]
        try:
            payload = f.result()
            _write_ok(name, payload)
            states[name] = "live"
        except Exception as e:  # noqa: BLE001
            _write_fail(name, ("%s: %s" % (type(e).__name__, str(e)))[:160])
            states[name] = "fail"
    for f in not_done:
        name = fut_map[f]
        f.cancel()
        _write_fail(name, "timeout")
        states[name] = "fail"
    ex.shutdown(wait=False, cancel_futures=True)
    return states


def _summary(states):
    rows = _read_all()
    out = {}
    for name in _specs():
        row = rows.get(name)
        has = bool(row and row.get("payload"))
        if name in states and states[name] == "live":
            st = "live"
        elif name in states and states[name] == "fail":
            st = "stale" if has else ("seed" if _has_seed(name) else "none")
        elif row and row.get("ok") and has:
            st = "cache"
        elif has:
            st = "stale"
        else:
            st = "seed" if _has_seed(name) else "none"
        out[name] = {
            "state": st,
            "at": (int(row["data_at"] * 1000) if row and row.get("data_at") else None),
            "error": (row.get("error") if row and not row.get("ok") and name in states else None),
        }
    return out


def _has_seed(name):
    return name in ("news", "x:official", "yt:official")


# ---------------------------------------------------------------- 응답 만들기
def _live_block(rows):
    row = rows.get("live")
    raw = None
    if row and row.get("payload"):
        try:
            raw = json.loads(row["payload"])
        except Exception:
            raw = None
    if not isinstance(raw, dict) or not isinstance(raw.get("items"), dict):
        return {"available": False, "items": []}
    items = []
    for ent in ENTITIES:
        v = raw["items"].get(ent["key"])
        if not isinstance(v, dict):
            continue
        if v.get("live"):
            items.append({
                "key": ent["key"], "live": True,
                "title": v.get("title") or "",
                "category": v.get("category") or "",
                "viewers": int(v.get("viewers") or 0),
                "opened_at": v.get("opened_at") or None,
                "url": v.get("url") or ("https://chzzk.naver.com/live/" + ent["chzzk"]),
            })
        else:
            items.append({"key": ent["key"], "live": False})
    return {"available": True, "items": items}


def build_payload():
    rows = _read_all()

    def get(name):
        row = rows.get(name)
        if row and row.get("payload"):
            try:
                return json.loads(row["payload"])
            except Exception:
                return None
        return None

    live = _live_block(rows)

    news = get("news")
    if not isinstance(news, list) or not news:
        news = SEED_NEWS

    x_official = get("x:official")
    if not isinstance(x_official, list) or not x_official:
        x_official = SEED_X_OFFICIAL
    x_member = []
    for m in MEMBERS:
        p = get("x:m:" + m["key"])
        if isinstance(p, list):
            x_member.extend(p)
    seen = set()
    x_all = []
    for p in sorted(x_official + x_member, key=lambda i: (-(i.get("published_at") or 0), i.get("id", ""))):
        if p.get("id") in seen:
            continue
        seen.add(p.get("id"))
        x_all.append(p)

    yt_official = get("yt:official")
    if not isinstance(yt_official, list) or not yt_official:
        yt_official = SEED_YT_OFFICIAL
    yt_member = []
    for m in MEMBERS:
        p = get("yt:m:" + m["key"])
        if isinstance(p, list):
            yt_member.extend(p)
    seen = set()
    v_all = []
    for v in sorted(yt_official + yt_member, key=lambda i: (-(i.get("published_at") or 0), i.get("id", ""))):
        if v.get("id") in seen:
            continue
        seen.add(v.get("id"))
        v_all.append(v)

    extra_events = get("site")
    events = list(BUILTIN_EVENTS)
    if isinstance(extra_events, list):
        have = {e["id"] for e in events}
        for e in extra_events:
            if e.get("id") not in have:
                events.append(e)
    events.sort(key=lambda e: (e.get("start") or "", e.get("id") or ""))

    return {
        "members": MEMBERS_OUT,
        "live": live,
        "news": news,
        "x": x_all,
        "videos": v_all,
        "events": events,
    }


def _any_feed_due():
    rows = _read_all()
    specs = _specs()
    now = time.time()
    for name, (_fn, ttl) in specs.items():
        if name == "live":
            continue
        if _due(name, ttl, rows, now):
            return True
    return False


# ---------------------------------------------------------------- 라우트
@app.get("/api/load")
def api_load():
    ensure(force_all=False, budget=LOAD_BUDGET)
    return jsonify(build_payload())


@app.get("/api/live")
def api_live():
    states = ensure(budget=LIVE_BUDGET, only={"live"})
    rows = _read_all()
    row = rows.get("live")
    return jsonify(
        fetched_at=int(time.time() * 1000),
        live_checked_at=(int(row["data_at"] * 1000) if row and row.get("data_at") else None),
        live=_live_block(rows),
        feed_stale=_any_feed_due(),
        sources=_summary(states),
    )


@app.route("/api/refresh", methods=["GET", "POST"])
def api_refresh():
    states = ensure(force_all=True, budget=REFRESH_BUDGET)
    payload = build_payload()
    payload["fetched_at"] = int(time.time() * 1000)
    payload["sources"] = _summary(states)
    return jsonify(payload)


@app.get("/api/health")
def api_health():
    return jsonify(ok=True)


# ---------------------------------------------------------------- 앱 화면 · PWA 파일
@app.get("/")
@app.get("/index.html")
def index():
    resp = send_from_directory(BASE_DIR, "index.html", mimetype="text/html")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/manifest.json")
def manifest():
    resp = send_from_directory(BASE_DIR, "manifest.json", mimetype="application/manifest+json")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/sw.js")
def service_worker():
    resp = send_from_directory(BASE_DIR, "sw.js", mimetype="text/javascript")
    # 서비스 워커는 항상 새 버전을 확인해야 하므로 캐시하지 않는다.
    resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    resp.headers["Service-Worker-Allowed"] = "/"
    return resp


@app.get("/icons/<path:filename>")
def icons(filename):
    safe = os.path.normpath(filename)
    if safe.startswith("..") or os.path.isabs(safe) or not os.path.exists(os.path.join(ICON_DIR, safe)):
        abort(404)
    return send_from_directory(ICON_DIR, safe, max_age=86400)


@app.get("/favicon.ico")
def favicon():
    return send_from_directory(ICON_DIR, "favicon.png", mimetype="image/png", max_age=86400)


def _runtime_host():
    """로컬은 127.0.0.1, 클라우드(PORT를 플랫폼이 넣어 주는 환경)는 0.0.0.0."""
    env_host = os.environ.get("HOST", "").strip()
    if env_host:
        return env_host
    if os.environ.get("PORT", "").strip():
        return "0.0.0.0"
    return "127.0.0.1"


def _runtime_port():
    try:
        return int(os.environ.get("PORT", "5000"))
    except ValueError:
        return 5000


if __name__ == "__main__":
    host = _runtime_host()
    port = _runtime_port()
    local_url = "http://127.0.0.1:%d/" % port
    if os.environ.get("AUTO_OPEN", "").strip() in ("1", "true", "yes"):
        threading.Timer(1.2, lambda: webbrowser.open(local_url)).start()
    print("\n  스텔 타임즈 앱이 열립니다 → %s\n  (끄려면 이 창에서 Ctrl+C)\n" % local_url)
    app.run(host=host, port=port, debug=False, threaded=True)
