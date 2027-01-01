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
import base64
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
import urllib.parse
import webbrowser
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone

import requests
from flask import Flask, Response, abort, jsonify, request, send_from_directory, stream_with_context
from werkzeug.exceptions import HTTPException

APP_VERSION = "1.2.2"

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

    - DATA_DIR(PC·로컬) 또는 STELL_DATA_DIR(Render 등 클라우드) 환경변수가 있으면 그곳.
      둘 다 있으면 기존 이름인 DATA_DIR 을 먼저 쓴다.
    - 단독 실행 파일(PyInstaller)이면 읽기 전용에 가까운 임시 풀림 폴더(_MEIPASS) 대신
      사용자 폴더(%LOCALAPPDATA%\\StellTimes 등)에 둔다 — 앱을 껐다 켜도 캐시가 남는다.
    - 소스에서 바로 실행할 때는 기존처럼 시스템 임시 폴더.
    """
    env = (os.environ.get("DATA_DIR", "").strip()
           or os.environ.get("STELL_DATA_DIR", "").strip())
    if env:
        return env
    if _is_frozen():
        return user_data_dir()
    return os.path.join(tempfile.gettempdir(), "stell-times-data")


BASE_DIR = resource_dir()
RESOURCE_DIR = BASE_DIR
ICON_DIR = os.path.join(BASE_DIR, "icons")

app = Flask(__name__)
# 정적 파일은 1시간 캐시(아이콘 등). index/manifest/sw.js 는 아래 라우트에서 각자 헤더로 덮어쓴다.
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 3600
try:
    app.json.ensure_ascii = False
except Exception:  # 아주 오래된 Flask
    app.config["JSON_AS_ASCII"] = False

KST = timezone(timedelta(hours=9))
DATA_DIR = data_dir()
DB_PATH = os.path.join(DATA_DIR, "stell_times_cache.sqlite3")

UA = "Mozilla/5.0 (Linux; Android 13; StellTimes/1.0)"
# 치지직·유튜브 공개 웹 API/검색은 일반 브라우저와 같은 UA 로 요청한다.
WEB_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
CHZZK_API = "https://api.chzzk.naver.com"
CHZZK_HEADERS = {
    "User-Agent": WEB_UA,
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "ko-KR,ko;q=0.9",
    "Referer": "https://chzzk.naver.com/",
}
LIVE_URL = "https://steldatabase.onrender.com/api/chzzk/batch-live"
SITE_URL = "https://steldatabase.onrender.com/api/site-data"
X_RSS = "https://teapawt.org/{handle}/rss"
YT_RSS = "https://www.youtube.com/feeds/videos.xml?channel_id={cid}"
NEWS_RSS = "https://stellive.me/news/rss"

# 모든 외부 요청이 TCP 연결을 재사용하도록 하나의 Session 을 쓴다(소켓·메모리 절감).
_HTTP = requests.Session()

# 이미지 프록시가 한 장에 읽어 들일 최대 크기. 이보다 큰 응답은 중단한다.
IMG_MAX_BYTES = 8 * 1024 * 1024
# 카드에 표시하는 크기(아바타 24~42px, 16:9 카드 ~350px)에 충분한 해상도만 받아
# 디코딩 비트맵 메모리를 줄인다. 치지직 pstatic CDN 은 ?type=w<너비> 로 리사이즈를 준다.
AVATAR_IMG_WIDTH = 160
CLIP_IMG_WIDTH = 480
LIVE_IMG_WIDTH = 480


def _resize_pstatic(url, width):
    """치지직 pstatic 이미지 URL 을 지정한 너비의 리사이즈 판으로 바꾼다.

    · 이미지 프록시(같은 오리진)를 거치므로 CORS 문제 없이 그대로 쓸 수 있다.
    · pstatic 이 아닌 호스트(유튜브 등)는 손대지 않는다.
    · `{type}` 자리표시자(치지직 liveImageUrl 템플릿)는 숫자로 치환한다.
    · 이미 `?type=...` 가 있으면 같은 값으로 교체해 중복을 만들지 않는다.
    """
    url = (url or "").strip()
    if not url:
        return ""
    if "{type}" in url:
        return url.replace("{type}", str(int(width)))
    try:
        host = (urllib.parse.urlsplit(url).hostname or "").lower()
    except Exception:
        return url
    if "pstatic.net" not in host:
        return url
    if re.search(r"[?&]type=", url):
        return re.sub(r"([?&])type=[^&]*", lambda m: "%stype=w%d" % (m.group(1), int(width)), url)
    return url + ("&" if "?" in url else "?") + "type=w%d" % int(width)


def _strip_type(url):
    """URL 에서 type 쿼리만 뺀 원본 주소(리사이즈 판이 404 일 때 폴백)."""
    try:
        p = urllib.parse.urlsplit(url)
        q = [(k, v) for k, v in urllib.parse.parse_qsl(p.query, keep_blank_values=True) if k != "type"]
        return urllib.parse.urlunsplit((p.scheme, p.netloc, p.path, urllib.parse.urlencode(q), p.fragment))
    except Exception:
        return url

# ---------------------------------------------------------------- 소스 TTL(초)
TTL = {
    "live": 30,
    "news": 600,
    "x:official": 300,
    "yt:official": 300,
    "site": 900,
    "channels": 43200,     # 치지직 프로필 이미지 12시간 캐시
    "x:m:*": 900,
    "yt:m:*": 900,
}
FAIL_RETRY = 75          # 실패한 소스는 이 간격 뒤에만 다시 시도
LOAD_BUDGET = 6.2        # /api/load 가 네트워크를 기다려 주는 최대 초 (요청 한도 10초)
LIVE_BUDGET = 4.6
REFRESH_BUDGET = 6.6

# 핫클립/키리누키: 유튜브 검색은 기간별 TTL, 치지직 클립 모음은 공통 10분 TTL
CLIPS_TTL = {"now": 600, "day": 1800, "week": 7200, "year": 21600}
CLIP_POOL_TTL = 600
CLIP_LIMIT = 12          # 기간별 출처(유튜브/치지직) 각각 최대 건수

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


def _public_members(rows=None):
    """멤버 목록에 치지직 프로필 이미지(avatar_url)를 붙여 돌려준다."""
    av = _avatar_map(rows)
    out = []
    for m in ENTITIES:
        p = _public(m)
        p["avatar_url"] = av.get(m["key"]) or None
        out.append(p)
    return out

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


# 캐시 스키마 버전. 올리면 예전 형식의 핫클립 캐시를 한 번 비운다.
#  · 2: 치지직 클립 풀을 거대한 JSON 한 덩어리 대신 chzzk_clips 표(필요한 열만)로 저장
SCHEMA_VERSION = 2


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
                # 치지직 클립 1,349개 풀을 필요한 열만 담아 두는 표(메모리에 다 올리지 않는다)
                con.execute(
                    "CREATE TABLE IF NOT EXISTS chzzk_clips ("
                    "id TEXT PRIMARY KEY, member TEXT, member_label TEXT, channel TEXT, title TEXT, "
                    "thumbnail_url TEXT, views INTEGER, published_at INTEGER, duration INTEGER, url TEXT)"
                )
                con.execute("CREATE INDEX IF NOT EXISTS idx_chzzk_clips_hot ON chzzk_clips (views DESC, published_at DESC)")
                con.execute("CREATE INDEX IF NOT EXISTS idx_chzzk_clips_pub ON chzzk_clips (published_at)")
                row = con.execute("SELECT payload FROM cache WHERE name = 'schema_version'").fetchone()
                cur_ver = 0
                try:
                    cur_ver = int(row["payload"]) if row and row["payload"] else 0
                except (TypeError, ValueError):
                    cur_ver = 0
                if cur_ver < SCHEMA_VERSION:
                    # 예전 버전에서 만든 큰 클립 풀 JSON·핫클립 캐시는 버린다(다음 요청 때 새로 채움)
                    con.execute("DELETE FROM cache WHERE name = 'chzzk:clip_pool' OR name LIKE 'clips:%'")
                    now = time.time()
                    con.execute(
                        "INSERT INTO cache (name, data_at, attempt_at, ok, error, payload) VALUES ('schema_version',?,?,1,NULL,?) "
                        "ON CONFLICT(name) DO UPDATE SET data_at=excluded.data_at, attempt_at=excluded.attempt_at, "
                        "ok=1, error=NULL, payload=excluded.payload",
                        (now, now, str(SCHEMA_VERSION)),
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


def _read_meta():
    """payload(큰 JSON)를 빼고 캐시 상태만 읽는다. TTL 판정·요약용."""
    try:
        con = _db()
        rows = con.execute("SELECT name, data_at, attempt_at, ok, error, (payload IS NOT NULL AND payload <> '') AS has FROM cache").fetchall()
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
    r = _HTTP.get(url, timeout=(3.0, timeout), headers={"User-Agent": UA, "Accept": "*/*"})
    r.raise_for_status()
    return r


# ---------------------------------------------------------------- 소스 가져오기
_CHZZK_CHANNEL_RE = re.compile(r"^[0-9a-f]{32}$")


def _chzzk_live_url(channel_id):
    """치지직 라이브 페이지 주소.

    치지직 라이브 주소는 방송 번호(liveId, 숫자)가 아니라 채널 ID(32자리 hex)를 쓴다.
    `https://chzzk.naver.com/live/<liveId>` 는 '존재하지 않는 채널'로 열린다.
    """
    cid = str(channel_id or "").strip().lower()
    if not _CHZZK_CHANNEL_RE.match(cid):
        return ""
    return "https://chzzk.naver.com/live/" + cid


def _chzzk_live_detail(cid):
    """치지직 공개 API — 방송 중인 채널의 실시간 방송 정보(썸네일·제목·시청자·카테고리)."""
    r = _HTTP.get(
        "%s/service/v2/channels/%s/live-detail" % (CHZZK_API, cid),
        headers=CHZZK_HEADERS, timeout=(2.5, 3.5),
    )
    r.raise_for_status()
    j = r.json()
    c = j.get("content") if isinstance(j, dict) else None
    if not isinstance(c, dict):
        raise ValueError("live-detail 응답이 비어 있어요")
    return c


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
            cid = str(v.get("channelId") or ent["chzzk"]).strip().lower()
            if not _CHZZK_CHANNEL_RE.match(cid):
                cid = str(ent["chzzk"]).strip().lower()
            items[ent["key"]] = {
                "live": True,
                "title": str(v.get("title") or "").strip()[:150],
                "category": str(v.get("category") or "").strip()[:40],
                "viewers": int(v.get("viewers") or 0),
                "opened_at": int(v.get("openedAt") or 0) or None,
                "channel_id": cid,
                "url": _chzzk_live_url(cid),
            }
        else:
            items[ent["key"]] = {"live": False}
    if found == 0:
        raise ValueError("아는 멤버가 없어요")

    # 방송 중인 채널은 치지직 live-detail 로 실시간 미리보기(썸네일 템플릿)와
    # 정확한 시청자 수·카테고리·라이브 ID 를 병렬로 덧붙인다. 실패한 채널은 미리보기 없이 둔다.
    live_keys = [k for k, it in items.items() if it.get("live")]
    if live_keys:
        ex = ThreadPoolExecutor(max_workers=min(8, len(live_keys)))
        futs = {ex.submit(_chzzk_live_detail, items[k]["channel_id"]): k for k in live_keys}
        done, not_done = wait(list(futs.keys()), timeout=2.6)
        for f in done:
            k = futs[f]
            try:
                c = f.result()
            except Exception:
                continue
            it = items[k]
            if c.get("status") and c.get("status") != "OPEN":
                continue
            img = (c.get("liveImageUrl") or "").strip()
            if img:
                # 카드 크기(16:9 ~350px)에 충분한 480 너비만 받는다(640 → 480: 디코딩 비트맵 약 44% 절감)
                img = img.replace("{type}", str(LIVE_IMG_WIDTH)) if "{type}" in img else _resize_pstatic(img, LIVE_IMG_WIDTH)
            if not img:
                img = _resize_pstatic((c.get("defaultThumbnailImageUrl") or "").strip(), LIVE_IMG_WIDTH) or None
            if c.get("liveTitle"):
                it["title"] = str(c.get("liveTitle")).strip()[:150]
            if c.get("liveCategoryValue"):
                it["category"] = str(c.get("liveCategoryValue")).strip()[:40]
            if c.get("liveId"):
                # liveId 는 방송 식별용(새 방송 감지)으로만 보관하고, 링크는 항상 channel_id 로 만든다.
                it["live_id"] = str(c.get("liveId"))
            if c.get("channelId") and _CHZZK_CHANNEL_RE.match(str(c.get("channelId")).strip().lower()):
                it["channel_id"] = str(c.get("channelId")).strip().lower()
                it["url"] = _chzzk_live_url(it["channel_id"])
            it["live_thumbnail_url"] = img
            it["concurrent_count"] = int(c.get("concurrentUserCount") or it.get("viewers") or 0)
            if isinstance(c.get("tags"), list):
                it["tags"] = [str(t)[:20] for t in c.get("tags")[:5]]
        for f in not_done:
            f.cancel()
        ex.shutdown(wait=False, cancel_futures=True)
    return {"items": items}


def _chzzk_channel(cid):
    r = _HTTP.get(
        "%s/service/v1/channels/%s" % (CHZZK_API, cid),
        headers=CHZZK_HEADERS, timeout=(2.5, 4.0),
    )
    r.raise_for_status()
    j = r.json()
    c = j.get("content") if isinstance(j, dict) else None
    if not isinstance(c, dict):
        raise ValueError("channel 응답이 비어 있어요")
    return (c.get("channelImageUrl") or "").strip()


def fetch_channels():
    """16개 채널(멤버 14 + 대표 + 공식)의 진짜 치지직 프로필 이미지 URL."""
    prev = _read_cache("channels")
    old = {}
    if prev and prev.get("payload"):
        try:
            old = json.loads(prev["payload"])
        except Exception:
            old = {}
    ents = [e for e in ENTITIES if e.get("chzzk")]
    ex = ThreadPoolExecutor(max_workers=8)
    futs = {ex.submit(_chzzk_channel, e["chzzk"]): e for e in ents}
    done, not_done = wait(list(futs.keys()), timeout=5.0)
    out = {}
    ok = 0
    for f in done:
        e = futs[f]
        try:
            # 프로필 원본은 800~1686px(수 MB)도 있어서, 표시 크기(24~42px)에 충분한 160px 판으로 받는다
            url = _resize_pstatic(f.result(), AVATAR_IMG_WIDTH)
        except Exception:
            url = ""
        if url:
            out[e["key"]] = url
            ok += 1
        elif isinstance(old, dict) and old.get(e["key"]):
            out[e["key"]] = old[e["key"]]  # 이번에 실패한 채널은 이전 이미지 유지
    for f in not_done:
        f.cancel()
        e = futs[f]
        if isinstance(old, dict) and old.get(e["key"]):
            out[e["key"]] = old[e["key"]]
    ex.shutdown(wait=False, cancel_futures=True)
    if ok == 0:
        raise ValueError("치지직 프로필 이미지를 하나도 가져오지 못했어요")
    return out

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
        "channels": (fetch_channels, TTL["channels"]),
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
    rows = _read_meta()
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
    rows = _read_meta()
    out = {}
    for name in _specs():
        row = rows.get(name)
        has = bool(row and row.get("has"))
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
def _avatar_map(rows=None):
    rows = rows if rows is not None else _read_all()
    row = rows.get("channels")
    if not row or not row.get("payload"):
        return {}
    try:
        d = json.loads(row["payload"])
    except Exception:
        return {}
    if not isinstance(d, dict):
        return {}
    # 예전 캐시(큰 원본 프로필 URL)여도 응답에는 160px 리사이즈 판으로 내보낸다.
    return {k: _resize_pstatic(v, AVATAR_IMG_WIDTH) for k, v in d.items() if isinstance(v, str) and v}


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
    av = _avatar_map(rows)
    items = []
    for ent in ENTITIES:
        v = raw["items"].get(ent["key"])
        if not isinstance(v, dict):
            continue
        if v.get("live"):
            # 예전 캐시에 남아 있는 liveId 링크가 있어도 항상 32자리 channelId 로 다시 만든다.
            cid = str(v.get("channel_id") or ent["chzzk"]).strip().lower()
            if not _CHZZK_CHANNEL_RE.match(cid):
                cid = str(ent["chzzk"]).strip().lower()
            items.append({
                "key": ent["key"], "live": True,
                "title": v.get("title") or "",
                "category": v.get("category") or "",
                "viewers": int(v.get("viewers") or 0),
                "opened_at": v.get("opened_at") or None,
                "url": _chzzk_live_url(cid),
                "live_id": v.get("live_id") or "",
                "live_thumbnail_url": v.get("live_thumbnail_url") or None,
                "concurrent_count": int(v.get("concurrent_count") or v.get("viewers") or 0),
                "tags": v.get("tags") or [],
                "avatar_url": av.get(ent["key"]) or None,
            })
        else:
            items.append({"key": ent["key"], "live": False, "avatar_url": av.get(ent["key"]) or None})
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
        "version": APP_VERSION,
        "members": _public_members(rows),
        "avatars": _avatar_map(rows),
        "live": live,
        "news": news,
        "x": x_all,
        "videos": v_all,
        "events": events,
    }


def _any_feed_due():
    rows = _read_meta()
    specs = _specs()
    now = time.time()
    for name, (_fn, ttl) in specs.items():
        if name == "live":
            continue
        if _due(name, ttl, rows, now):
            return True
    return False


# ---------------------------------------------------------------- 핫클립 / 키리누키
# 두 출처를 합친다.
#  · 유튜브 검색(ytInitialData) — 스텔라이브 키리누키/클립을 기간별(조회수순)으로
#  · 치지직 공개 클립 API(/service/v1/channels/{id}/clips) — 15개 채널(멤버 14+강지)의 최근/인기 클립
YT_CLIP_QUERIES = ["스텔라이브 키리누키", "스텔라이브 클립"]
# 유튜브 sp: 정렬=조회수(3) + 업로드 기간(now=전체, day=오늘 2, week=이번 주 3, year=올해 5) + 영상만
YT_CLIP_UPLOAD = {"now": None, "day": 2, "week": 3, "year": 5}


def _pb_varint(n):
    out = b""
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out += bytes([b | 0x80])
        else:
            return out + bytes([b])


def _yt_sp(period):
    inner = b""
    up = YT_CLIP_UPLOAD.get(period)
    if up:
        inner += _pb_varint(1 << 3) + _pb_varint(up)
    inner += _pb_varint(2 << 3) + _pb_varint(1)
    raw = _pb_varint(1 << 3) + _pb_varint(3)
    raw += _pb_varint((2 << 3) | 2) + _pb_varint(len(inner)) + inner
    return base64.b64encode(raw).decode().rstrip("=")


def _parse_count(text):
    """'조회수 167,980회' / '1.2만회' → 정수."""
    s = (text or "").replace(",", "")
    m = re.search(r"([\d.]+)\s*(억|만|천)?", s)
    if not m:
        return 0
    try:
        n = float(m.group(1))
    except ValueError:
        return 0
    unit = m.group(2)
    if unit == "억":
        n *= 100000000
    elif unit == "만":
        n *= 10000
    elif unit == "천":
        n *= 1000
    return int(n)


def _rel_to_ms(text, now_ms):
    t = text or ""
    m = re.search(r"(\d+)\s*(초|분|시간|일|주|개월|년)\s*전", t)
    if m:
        n = int(m.group(1))
        mult = {"초": 1000, "분": 60000, "시간": 3600000, "일": 86400000, "주": 604800000,
                "개월": 2592000000, "년": 31536000000}[m.group(2)]
        return now_ms - n * mult
    m = re.search(r"(\d+)\s*(second|minute|hour|day|week|month|year)s?\s+ago", t, re.I)
    if m:
        n = int(m.group(1))
        mult = {"second": 1000, "minute": 60000, "hour": 3600000, "day": 86400000, "week": 604800000,
                "month": 2592000000, "year": 31536000000}[m.group(2).lower()]
        return now_ms - n * mult
    return None


def _tag_member(text):
    t = text or ""
    for m in MEMBERS:
        if m["name"] and m["name"] in t:
            return m["key"], m["short"]
    for m in MEMBERS:
        sh = m["short"]
        if sh and len(sh) >= 2 and sh in t:
            return m["key"], sh
    for e in ENTITIES_EXTRA:
        if e["name"] and e["name"] in t:
            return e["key"], e["short"]
    return None, None


def _yt_relevant(text):
    t = (text or "").lower()
    for kw in ("스텔", "stellive", "everys", "universe", "clich", "abyss", "강지"):
        if kw in t:
            return True
    for m in MEMBERS:
        if m["name"] and m["name"] in t:
            return True
        sh = m["short"]
        if sh and len(sh) >= 2 and sh in t:
            return True
    return False


def _parse_yt_search(html_text, now_ms):
    m = re.search(r"var ytInitialData = (\{.*?\});</script>", html_text, re.S)
    if not m:
        return []
    try:
        data = json.loads(m.group(1))
    except Exception:
        return []
    out = []
    stack = [data]
    while stack:
        o = stack.pop()
        if isinstance(o, dict):
            v = o.get("videoRenderer")
            if isinstance(v, dict):
                try:
                    vid = str(v.get("videoId") or "")
                    title = "".join(r.get("text", "") for r in ((v.get("title") or {}).get("runs") or []))
                    if not title:
                        title = (v.get("title") or {}).get("simpleText") or ""
                    ch, ch_id = "", ""
                    for key in ("ownerText", "longBylineText", "shortBylineText"):
                        runs = (v.get(key) or {}).get("runs") or []
                        if runs and runs[0].get("text"):
                            ch = runs[0]["text"]
                            ch_id = ((runs[0].get("navigationEndpoint") or {}).get("browseEndpoint") or {}).get("browseId") or ""
                            break
                    vt = v.get("viewCountText") or {}
                    views_text = vt.get("simpleText") or "".join(r.get("text", "") for r in (vt.get("runs") or []))
                    pub = (v.get("publishedTimeText") or {}).get("simpleText") or ""
                    thumbs = (v.get("thumbnail") or {}).get("thumbnails") or []
                    thumb = (thumbs[-1].get("url") if thumbs else "") or ""
                    length = (v.get("lengthText") or {}).get("simpleText") or ""
                    if vid and title:
                        out.append({"video_id": vid, "title": title.strip(), "channel": ch.strip(), "channel_id": ch_id,
                                    "views_text": views_text.strip(), "views": _parse_count(views_text),
                                    "published_text": pub.strip(), "published_at": _rel_to_ms(pub, now_ms),
                                    "thumb": thumb, "length": length})
                except Exception:
                    pass
                continue
            for val in o.values():
                if isinstance(val, (dict, list)):
                    stack.append(val)
        elif isinstance(o, list):
            stack.extend(o)
    return out


def _official_yt_ids():
    """키리누키 검색에서 빼 둘 공식/멤버 본인 유튜브 채널 ID."""
    ids = {OFFICIAL_YT_ID}
    for m in MEMBERS:
        if m.get("yt_id"):
            ids.add(m["yt_id"])
    for e in ENTITIES_EXTRA:
        if e.get("yt_id"):
            ids.add(e["yt_id"])
    return ids


def fetch_yt_clips(period):
    sp = _yt_sp(period)
    now_ms = int(time.time() * 1000)
    hdr = {"User-Agent": WEB_UA, "Accept-Language": "ko-KR,ko;q=0.9"}
    official_ids = _official_yt_ids()

    def one(q):
        url = "https://www.youtube.com/results?" + urllib.parse.urlencode(
            {"search_query": q, "sp": sp, "hl": "ko", "gl": "KR"})
        r = _HTTP.get(url, headers=hdr, timeout=(3.0, 8.0))
        r.raise_for_status()
        return _parse_yt_search(r.text, now_ms)

    ex = ThreadPoolExecutor(max_workers=len(YT_CLIP_QUERIES))
    futs = [ex.submit(one, q) for q in YT_CLIP_QUERIES]
    rows, errs = [], 0
    for f in futs:
        try:
            rows.extend(f.result())
        except Exception:
            errs += 1
    ex.shutdown(wait=False, cancel_futures=True)
    if errs >= len(YT_CLIP_QUERIES):
        raise ValueError("유튜브 검색이 응답하지 않았어요")
    seen = set()
    out = []
    for v in rows:
        vid = v["video_id"]
        if vid in seen:
            continue
        seen.add(vid)
        text_all = v["title"] + " " + v["channel"]
        if not _yt_relevant(text_all):
            continue
        # 공식 채널 MV·멤버 본인 채널 영상은 키리누키/핫클립이 아니므로 제외
        if v.get("channel_id") in official_ids:
            continue
        cname = v.get("channel") or ""
        if "OFFICIAL" in cname.upper() or cname.strip() == "강 지":
            continue
        mk, ml = _tag_member(text_all)
        # 유튜브 검색 썸네일은 hq720(1280x720, 디코딩 약 3.7MB)이라 카드에 쓰기엔 너무 크다.
        # 서명(sqp) 없는 기본 hqdefault(480x360)로 바꿔 디코딩 메모리를 5분의 1로 줄인다.
        # 16:9 카드에서 object-fit:cover 가 위아래 레터박스를 정확히 잘라내 480x270 처럼 보인다.
        thumb = "https://i.ytimg.com/vi/%s/hqdefault.jpg" % urllib.parse.quote(vid, safe="")
        out.append({
            "id": "yt:" + vid,
            "source": "youtube",
            "source_label": "유튜브 키리누키",
            "title": _clip(v["title"], 130),
            "thumbnail_url": thumb,
            "channel": v["channel"][:60],
            "member": mk,
            "member_label": ml,
            "views": v["views"],
            "views_text": v["views_text"],
            "published_text": v["published_text"],
            "published_at": v["published_at"],
            "duration": v["length"],
            "url": "https://www.youtube.com/watch?v=" + vid,
        })
    out.sort(key=lambda c: (-(c.get("views") or 0), c.get("id") or ""))
    return out


def _kst_ms(s):
    s = str(s or "").strip()
    if not s:
        return None
    try:
        return int(datetime.strptime(s[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=KST).timestamp() * 1000)
    except Exception:
        return _iso_ms(s) if re.match(r"^\d{4}-\d{2}-\d{2}T", s) else None


def _chzzk_channel_clips(cid, order, size):
    r = _HTTP.get(
        "%s/service/v1/channels/%s/clips" % (CHZZK_API, cid),
        params={"filterType": "ALL", "orderType": order, "size": size},
        headers=CHZZK_HEADERS, timeout=(2.5, 5.0),
    )
    r.raise_for_status()
    j = r.json()
    c = j.get("content") if isinstance(j, dict) else None
    return (c or {}).get("data") or []


def fetch_chzzk_clip_pool():
    """15개 채널(멤버 14 + 강지)의 최근/인기 치지직 클립을 모아 둔 목록."""
    ents = [e for e in ENTITIES if e.get("chzzk") and e.get("role") != "official"]
    jobs = []
    for e in ents:
        jobs.append((e, "RECENT", 40))
        jobs.append((e, "POPULAR", 50))
    ex = ThreadPoolExecutor(max_workers=8)
    futs = {ex.submit(_chzzk_channel_clips, e["chzzk"], order, size): e for e, order, size in jobs}
    done, not_done = wait(list(futs.keys()), timeout=7.5)
    seen = {}
    errs = 0
    for f in done:
        e = futs[f]
        try:
            rows = f.result()
        except Exception:
            errs += 1
            continue
        for c in rows:
            if not isinstance(c, dict):
                continue
            uid = str(c.get("clipUID") or "").strip()
            title = str(c.get("clipTitle") or "").strip()
            if not uid or not title or uid in seen:
                continue
            created = _kst_ms(c.get("createdDate"))
            seen[uid] = {
                "id": "chzzk:" + uid,
                "source": "chzzk",
                "source_label": "치지직 클립",
                "title": _clip(title, 130),
                "thumbnail_url": _resize_pstatic(c.get("thumbnailImageUrl"), CLIP_IMG_WIDTH),
                "channel": e["name"],
                "channel_key": e["key"],
                "member": e["key"],
                "member_label": e["short"],
                "views": int(c.get("readCount") or 0),
                "views_text": "",
                "published_text": "",
                "published_at": created,
                "duration": int(c.get("duration") or 0),
                "url": "https://chzzk.naver.com/clips/" + uid,
            }
    for f in not_done:
        f.cancel()
    ex.shutdown(wait=False, cancel_futures=True)
    # 하나라도 받지 못했으면 빈 목록으로 덮어쓰지 않고 실패로 처리한다(기존 클립 풀 보존).
    # 부분 오류만 있어도 예전에는 빈 풀로 갈아엎어 클립 목록이 사라질 수 있었다.
    if not seen:
        raise ValueError("치지직 클립을 가져오지 못했어요")
    clips = list(seen.values())
    clips.sort(key=lambda x: (-(x.get("views") or 0), -(x.get("published_at") or 0)))
    return clips


def _cached_source(name, ttl, fn, force=False):
    """TTL 캐시. 반환: (payload, stale, fetched). 실패 시 이전 성공 payload 로 폴백."""
    row = _read_cache(name)
    now = time.time()
    fresh_ok = bool(row and row.get("ok") and row.get("payload") and not force
                    and now - (row.get("data_at") or 0) < ttl)
    retry_wait = bool(row and not row.get("ok") and row.get("payload") and not force
                      and now - (row.get("attempt_at") or 0) < min(ttl, FAIL_RETRY))
    if fresh_ok or retry_wait:
        try:
            # 신선한 캐시는 payload 한 번만 읽고 끝낸다.
            return json.loads(row["payload"]), retry_wait, False
        except Exception:
            pass
    old = None
    if row and row.get("payload"):
        try:
            old = json.loads(row["payload"])
        except Exception:
            old = None
    try:
        data = fn()
        _write_ok(name, data)
        return data, False, True
    except Exception as e:  # noqa: BLE001
        _write_fail(name, ("%s: %s" % (type(e).__name__, str(e)))[:160])
        return old, True, False


# ── 치지직 클립 풀: SQLite 표(chzzk_clips)에 필요한 열만 저장하고 상위 N건만 뽑는다 ──
_CHZZK_CLIP_COLS = "id, member, member_label, channel, title, thumbnail_url, views, published_at, duration, url"


def _store_chzzk_clips(clips):
    """치지직 클립 목록을 표에 통째로 새로 쓴다(필요한 열만)."""
    rows = [
        (
            c["id"], c.get("member") or "", c.get("member_label") or "", c.get("channel") or "",
            c.get("title") or "", c.get("thumbnail_url") or "", int(c.get("views") or 0),
            int(c.get("published_at") or 0), int(c.get("duration") or 0), c.get("url") or "",
        )
        for c in clips
    ]
    con = _db()
    try:
        con.execute("DELETE FROM chzzk_clips")
        con.executemany(
            "INSERT OR REPLACE INTO chzzk_clips (" + _CHZZK_CLIP_COLS + ") VALUES (?,?,?,?,?,?,?,?,?,?)",
            rows,
        )
        con.commit()
    finally:
        con.close()


def _chzzk_clip_count():
    try:
        con = _db()
        n = con.execute("SELECT COUNT(*) FROM chzzk_clips").fetchone()[0]
        con.close()
        return int(n or 0)
    except Exception:
        return 0


def _ensure_chzzk_pool_table(force=False):
    """chzzk_clips 표가 신선한지 보고 필요하면 다시 채운다. 반환: (available, stale, fetched)."""
    row = _read_cache("chzzk:clip_pool")
    now = time.time()
    if not force and row and row.get("ok") and row.get("payload") and now - (row.get("data_at") or 0) < CLIP_POOL_TTL:
        return True, False, False
    if not force and row and not row.get("ok") and now - (row.get("attempt_at") or 0) < min(CLIP_POOL_TTL, FAIL_RETRY):
        ok = _chzzk_clip_count() > 0
        return ok, ok, False
    try:
        clips = fetch_chzzk_clip_pool()
        _store_chzzk_clips(clips)
        n = len(clips)
        del clips
        _write_ok("chzzk:clip_pool", {"count": n})
        return n > 0, False, True
    except Exception as e:  # noqa: BLE001
        _write_fail("chzzk:clip_pool", ("%s: %s" % (type(e).__name__, str(e)))[:160])
        ok = _chzzk_clip_count() > 0
        return ok, ok, False


def _chzzk_for_period(period, now_ms):
    """표에서 기간 조건에 맞는 조회수 상위 CLIP_LIMIT 건만 뽑는다(메모리 풀을 안 읽는다)."""
    if period == "day":
        floor = now_ms - 86400000
    elif period == "week":
        floor = now_ms - 7 * 86400000
    elif period == "year":
        # '올해(1월 1일~)' 기준이면 해가 바뀌는 1월 1일에 클립이 한동안 비어 버린다.
        # 기간과 무관하게 늘 최근 365일을 본다.
        floor = now_ms - 365 * 86400000
    else:
        floor = 0
    try:
        con = _db()
        rows = con.execute(
            "SELECT " + _CHZZK_CLIP_COLS + " FROM chzzk_clips WHERE published_at >= ? "
            "ORDER BY views DESC, published_at DESC LIMIT ?",
            (floor, CLIP_LIMIT),
        ).fetchall()
        con.close()
    except Exception:
        return []
    out = []
    for r in rows:
        out.append({
            "id": r["id"],
            "source": "chzzk",
            "source_label": "치지직 클립",
            "title": r["title"],
            "thumbnail_url": r["thumbnail_url"],
            "channel": r["channel"],
            "channel_key": r["member"],
            "member": r["member"],
            "member_label": r["member_label"],
            "views": int(r["views"] or 0),
            "views_text": "",
            "published_text": "",
            "published_at": r["published_at"],
            "duration": int(r["duration"] or 0),
            "url": r["url"],
        })
    return out


def build_clips(period, force=False):
    now_ms = int(time.time() * 1000)
    ex = ThreadPoolExecutor(max_workers=2)
    f_pool = ex.submit(_ensure_chzzk_pool_table, force)
    f_yt = ex.submit(_cached_source, "clips:yt:" + period, CLIPS_TTL[period], lambda: fetch_yt_clips(period), force)
    try:
        pool_ok, pool_stale, pool_fetched = f_pool.result()
    except Exception:
        pool_ok, pool_stale, pool_fetched = False, True, False
    try:
        yt, yt_stale, yt_fetched = f_yt.result()
    except Exception:
        yt, yt_stale, yt_fetched = None, True, False
    ex.shutdown(wait=False, cancel_futures=True)
    yt = yt if isinstance(yt, list) else []
    ch = _chzzk_for_period(period, now_ms) if pool_ok else []
    yt = yt[:CLIP_LIMIT]
    items = []
    for i in range(max(len(yt), len(ch))):
        if i < len(yt):
            items.append(yt[i])
        if i < len(ch):
            items.append(ch[i])
    result = {
        "period": period,
        "fetched_at": now_ms,
        "items": items,
        "counts": {"youtube": len(yt), "chzzk": len(ch), "total": len(items)},
        "stale": bool((pool_stale and bool(ch)) or (yt_stale and bool(yt))),
        "cache_ttl_sec": CLIPS_TTL[period],
        "chzzk_pool_ttl_sec": CLIP_POOL_TTL,
    }
    if items:
        # 실제로 새로 받아온 게 있을 때만 저장한다(캐시로 응답할 땐 DB 쓰기 없음).
        row = _read_cache("clips:" + period)
        if (pool_fetched or yt_fetched) or not (row and row.get("ok") and row.get("payload")):
            _write_ok("clips:" + period, result)
        return result
    # 지금은 둘 다 못 가져왔으면 이전 성공 캐시라도 보여준다
    row = _read_cache("clips:" + period)
    if row and row.get("payload"):
        try:
            old = json.loads(row["payload"])
            if isinstance(old, dict) and old.get("items"):
                old["stale"] = True
                return old
        except Exception:
            pass
    result["stale"] = True
    return result


# ---------------------------------------------------------------- 이미지 프록시
# 로컬 EXE(pywebview) 창에서도 치지직 썸네일·프로필·유튜브 썸네일이 확실히 뜨도록
# 허용된 이미지 호스트(치지직/유튜브 계열)만 대신 받아 준다.
# · 실제 피드에서 쓰는 호스트만 정확히 나열한다(접미사 와일드카드 금지).
#   - 치지직: video-phinf.pstatic.net(클립 썸네일), nng-phinf.pstatic.net(프로필),
#             livecloud-thumb.akamaized.net(방송 미리보기)
#   - 유튜브: i.ytimg.com(키리누키 썸네일), img.youtube.com(썸네일)
# · 예전에 있던 ".googleusercontent.com" 같은 접미사 허용은 제거했다(임의 하위 도메인을
#   프록시가 대신 받아 주는 XSS 통로가 될 수 있어서).
IMG_ALLOW_HOSTS = {
    "livecloud-thumb.akamaized.net", "i.ytimg.com", "img.youtube.com",
    "video-phinf.pstatic.net", "nng-phinf.pstatic.net",
}
IMG_ALLOW_SUFFIX = ()   # 접미사 허용 없음(export_static_feed.py 호환용 빈 튜플)

# 이미지 프록시가 브라우저에 돌려줘도 되는 Content-Type(엄격한 허용 목록).
# image/svg+xml 은 HTML/스크립트가 섞일 수 있어 절대 허용하지 않는다.
IMG_ALLOW_TYPES = {
    "image/jpeg", "image/png", "image/webp", "image/gif", "image/avif",
}


def _img_allowed(url):
    try:
        p = urllib.parse.urlsplit(url)
    except Exception:
        return False
    if p.scheme != "https":
        return False
    # user@host 같은 userinfo 가 섞인 주소는 거부(호스트 검사 우회 방지)
    if p.username is not None or p.password is not None:
        return False
    host = (p.hostname or "").lower()
    if not host:
        return False
    return host in IMG_ALLOW_HOSTS or any(host.endswith(s) for s in IMG_ALLOW_SUFFIX)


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


@app.get("/api/clips")
def api_clips():
    period = (request.args.get("period") or "now").strip().lower()
    if period not in CLIPS_TTL:
        abort(400)
    force = (request.args.get("force") or "").strip().lower() in ("1", "true", "yes")
    return jsonify(build_clips(period, force=force))


@app.get("/api/img")
def api_img():
    url = (request.args.get("url") or "").strip()
    if not url or not _img_allowed(url):
        abort(400)
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    ref = "https://www.youtube.com/" if ("ytimg" in host or "ggpht" in host or "googleusercontent" in host) else "https://chzzk.naver.com/"
    headers = {
        "User-Agent": WEB_UA,
        "Referer": ref,
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
    }
    def _get(target):
        # 리다이렉트는 따라가지 않는다 — 허용 목록 밖 주소로 넘겨 주는 우회를 막는다.
        return _HTTP.get(target, headers=headers, timeout=(3.0, 8.0), stream=True, allow_redirects=False)

    r = None
    try:
        r = _get(url)
        if 300 <= r.status_code < 400:
            r.close()
            abort(403)
        # 리사이즈 판(?type=w...)이 없는 이미지는 원본 주소로 한 번만 다시 시도한다.
        if r.status_code != 200 and re.search(r"[?&]type=w\d+", url):
            r.close()
            r = _get(_strip_type(url))
            if 300 <= r.status_code < 400:
                r.close()
                abort(403)
        r.raise_for_status()
        if r.status_code != 200:
            abort(502)
    except HTTPException:
        if r is not None:
            try:
                r.close()
            except Exception:
                pass
        raise
    except Exception:
        if r is not None:
            r.close()
        abort(502)
    ct = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
    if ct not in IMG_ALLOW_TYPES:
        # image/svg+xml 등 이미지가 아닌(또는 스크립트가 섞일 수 있는) 타입은 돌려주지 않는다.
        r.close()
        abort(415)
    try:
        clen = int(r.headers.get("Content-Length") or 0)
    except ValueError:
        clen = 0
    if clen > IMG_MAX_BYTES:
        r.close()
        abort(502)

    def _chunks(up):
        # 응답 전체를 r.content 로 한 번에 읽지 않고 16KB 씩 흘려보낸다(파이썬 메모리 절감).
        # 8MB 를 넘으면 그 자리에서 끊는다.
        total = 0
        try:
            for chunk in up.iter_content(16 * 1024):
                if not chunk:
                    continue
                total += len(chunk)
                if total > IMG_MAX_BYTES:
                    break
                yield chunk
        finally:
            up.close()

    resp = Response(stream_with_context(_chunks(r)), mimetype=ct)
    # WebView2 가 같은 이미지를 다시 받지 않도록 1시간 캐시한다.
    resp.headers["Cache-Control"] = "public, max-age=3600"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    if clen:
        resp.headers["Content-Length"] = str(clen)
    return resp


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
