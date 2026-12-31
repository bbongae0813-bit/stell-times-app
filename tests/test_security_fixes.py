# -*- coding: utf-8 -*-
"""스텔 타임즈 v1.2.1 보안·버그 수정 회귀 테스트.

  python3 -m unittest discover -s tests -v

검증 항목
  1) 이미지 프록시(/api/img)
     - Content-Type 허용 목록(image/jpeg·png·webp·gif·avif)만 통과, image/svg+xml 등은 415 차단
     - *.googleusercontent.com 같은 접미사 허용 제거(정확한 호스트만 허용)
     - 3xx 리다이렉트는 따라가지 않고 차단(원본 URL 재시도 요청 포함), 모든 요청에 allow_redirects=False
  2) 치지직 클립 목록: 일부 채널만 실패(부분 오류)해도 빈 목록으로 기존 풀을 덮어쓰지 않는다(ValueError)
  3) _chzzk_for_period('year'): 1월 1일이 아니라 최근 365일 기준
"""
import os
import sys
import tempfile
import time
import unittest
import urllib.parse
from unittest import mock

import requests

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

# app.py 를 불러오기 전에 캐시 폴더를 임시 폴더로 지정(테스트가 실제 캐시를 건드리지 않게).
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="stell-times-test-")

import app as app_mod  # noqa: E402


class FakeResp:
    def __init__(self, status_code=200, headers=None, body=b""):
        self.status_code = status_code
        self.headers = headers or {}
        self._body = body
        self.closed = False

    def close(self):
        self.closed = True

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError("HTTP %d" % self.status_code)

    def iter_content(self, chunk_size=16 * 1024):
        for i in range(0, len(self._body), chunk_size):
            yield self._body[i:i + chunk_size]


class ImageProxySecurityTests(unittest.TestCase):
    def setUp(self):
        self.client = app_mod.app.test_client()

    def _get(self, url):
        return self.client.get("/api/img?url=" + urllib.parse.quote(url, safe=""))

    # ── 호스트 허용 목록 ────────────────────────────────────────────────
    def test_allowed_hosts_exact_only(self):
        for host in ("i.ytimg.com", "img.youtube.com", "video-phinf.pstatic.net",
                     "nng-phinf.pstatic.net", "livecloud-thumb.akamaized.net"):
            self.assertTrue(app_mod._img_allowed("https://%s/a.jpg" % host), host)

    def test_googleusercontent_suffix_removed(self):
        # 접미사 허용(.googleusercontent.com)이 사라졌으므로 어떤 하위 호스트도 통과하면 안 된다.
        for host in ("evil.googleusercontent.com", "lh3.googleusercontent.com",
                     "yt3.googleusercontent.com", "foo.pstatic.net.evil.com",
                     "i.ytimg.com.evil.com"):
            self.assertFalse(app_mod._img_allowed("https://%s/a.jpg" % host), host)

    def test_non_https_and_userinfo_rejected(self):
        self.assertFalse(app_mod._img_allowed("http://i.ytimg.com/a.jpg"))
        self.assertFalse(app_mod._img_allowed("https://i.ytimg.com@evil.example/a.jpg"))
        self.assertTrue(app_mod.IMG_ALLOW_SUFFIX == ())

    def test_disallowed_host_returns_400_without_network(self):
        with mock.patch.object(app_mod._HTTP, "get") as mget:
            r = self._get("https://evil.googleusercontent.com/x.png")
        self.assertEqual(r.status_code, 400)
        mget.assert_not_called()

    # ── Content-Type 허용 목록 ───────────────────────────────────────────
    def test_svg_response_blocked_415(self):
        svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
        fake = FakeResp(200, {"Content-Type": "image/svg+xml", "Content-Length": str(len(svg))}, svg)
        with mock.patch.object(app_mod._HTTP, "get", return_value=fake) as mget:
            r = self._get("https://i.ytimg.com/vi/x/hqdefault.jpg")
        self.assertEqual(r.status_code, 415)
        self.assertTrue(fake.closed)
        # 리다이렉트를 따라가지 않도록 allow_redirects=False 가 전달돼야 한다.
        self.assertIs(mget.call_args.kwargs.get("allow_redirects"), False)

    def test_html_and_text_blocked_415(self):
        for ct in ("text/html", "application/javascript", "image/", "", "image/svg+xml; charset=utf-8"):
            fake = FakeResp(200, {"Content-Type": ct}, b"<html><script>alert(1)</script></html>")
            with mock.patch.object(app_mod._HTTP, "get", return_value=fake):
                r = self._get("https://i.ytimg.com/vi/x/hqdefault.jpg")
            self.assertEqual(r.status_code, 415, ct)

    def test_jpeg_png_webp_gif_avif_allowed_with_parameters(self):
        body = b"\xff\xd8\xff\xe0test"
        for ct in ("image/jpeg; charset=binary", "image/png", "IMAGE/WEBP", "image/gif",
                   "image/avif", "image/jpeg"):
            fake = FakeResp(200, {"Content-Type": ct, "Content-Length": str(len(body))}, body)
            with mock.patch.object(app_mod._HTTP, "get", return_value=fake):
                r = self._get("https://i.ytimg.com/vi/x/hqdefault.jpg")
            self.assertEqual(r.status_code, 200, ct)
            self.assertEqual(r.data, body)
            self.assertEqual(r.headers.get("X-Content-Type-Options"), "nosniff")
            self.assertTrue(r.headers.get("Content-Type", "").startswith("image/"), ct)

    # ── 리다이렉트 차단 ──────────────────────────────────────────────────
    def test_302_redirect_not_followed(self):
        fake = FakeResp(302, {"Location": "https://evil.example/x.html", "Content-Type": "text/html"}, b"")
        with mock.patch.object(app_mod._HTTP, "get", return_value=fake) as mget:
            r = self._get("https://i.ytimg.com/vi/x/hqdefault.jpg")
        self.assertEqual(r.status_code, 403)
        self.assertTrue(fake.closed)
        self.assertEqual(mget.call_count, 1)
        self.assertIs(mget.call_args.kwargs.get("allow_redirects"), False)

    def test_redirect_on_original_retry_also_blocked(self):
        # ?type=w160 리사이즈 판이 404 → 원본 주소로 재시도했는데 그 응답이 302 인 경우
        first = FakeResp(404, {"Content-Type": "text/plain"}, b"not found")
        second = FakeResp(301, {"Location": "https://evil.example/x.html", "Content-Type": "image/jpeg"}, b"")
        with mock.patch.object(app_mod._HTTP, "get", side_effect=[first, second]) as mget:
            r = self._get("https://video-phinf.pstatic.net/x.jpg?type=w480")
        self.assertEqual(r.status_code, 403)
        self.assertEqual(mget.call_count, 2)
        for c in mget.call_args_list:
            self.assertIs(c.kwargs.get("allow_redirects"), False)
        # 두 번째 요청은 type 쿼리를 뺀 원본 주소여야 한다.
        self.assertNotIn("type=", mget.call_args_list[1].args[0])

    def test_retry_original_ok_after_404(self):
        first = FakeResp(404, {"Content-Type": "text/plain"}, b"")
        body = b"\x89PNG\r\n\x1a\nfake"
        second = FakeResp(200, {"Content-Type": "image/png", "Content-Length": str(len(body))}, body)
        with mock.patch.object(app_mod._HTTP, "get", side_effect=[first, second]) as mget:
            r = self._get("https://video-phinf.pstatic.net/x.jpg?type=w480")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data, body)
        self.assertEqual(mget.call_count, 2)
        for c in mget.call_args_list:
            self.assertIs(c.kwargs.get("allow_redirects"), False)


class ChzzkClipPoolTests(unittest.TestCase):
    def _n_jobs(self):
        ents = [e for e in app_mod.ENTITIES if e.get("chzzk") and e.get("role") != "official"]
        return len(ents) * 2

    def test_partial_errors_with_no_rows_raises_instead_of_wiping_pool(self):
        """채널 일부만 실패하고 나머지가 빈 목록이어도, 빈 목록을 성공으로 돌려주지 않는다."""
        n = self._n_jobs()
        self.assertGreater(n, 2)

        def fake_clips(cid, order, size):
            if cid == first_cid[0]:
                return []
            raise RuntimeError("partial failure")

        first_cid = [None]
        ents = [e for e in app_mod.ENTITIES if e.get("chzzk") and e.get("role") != "official"]
        first_cid[0] = ents[0]["chzzk"]

        with mock.patch.object(app_mod, "_chzzk_channel_clips", side_effect=fake_clips):
            with self.assertRaises(ValueError):
                app_mod.fetch_chzzk_clip_pool()

    def test_partial_success_returns_clips(self):
        ents = [e for e in app_mod.ENTITIES if e.get("chzzk") and e.get("role") != "official"]
        first_cid = ents[0]["chzzk"]

        def fake_clips(cid, order, size):
            if cid == first_cid and order == "RECENT":
                return [{
                    "clipUID": "abc123", "clipTitle": "테스트 클립",
                    "thumbnailImageUrl": "https://video-phinf.pstatic.net/t.jpg",
                    "createdDate": "2026-12-30 12:00:00", "readCount": 10, "duration": 30,
                }]
            raise RuntimeError("partial failure")

        with mock.patch.object(app_mod, "_chzzk_channel_clips", side_effect=fake_clips):
            clips = app_mod.fetch_chzzk_clip_pool()
        self.assertEqual(len(clips), 1)
        self.assertEqual(clips[0]["id"], "chzzk:abc123")

    def test_all_failed_raises(self):
        def fake_clips(cid, order, size):
            raise RuntimeError("down")

        with mock.patch.object(app_mod, "_chzzk_channel_clips", side_effect=fake_clips):
            with self.assertRaises(ValueError):
                app_mod.fetch_chzzk_clip_pool()


class ChzzkPeriodTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="stell-times-db-")
        self._old_dir, self._old_db, self._old_init = app_mod.DATA_DIR, app_mod.DB_PATH, app_mod._INIT
        app_mod.DATA_DIR = self.tmp
        app_mod.DB_PATH = os.path.join(self.tmp, "test.sqlite3")
        app_mod._INIT = False
        con = app_mod._db()
        con.execute("DELETE FROM chzzk_clips")
        con.commit()
        con.close()

    def tearDown(self):
        app_mod.DATA_DIR, app_mod.DB_PATH, app_mod._INIT = self._old_dir, self._old_db, self._old_init

    def _insert(self, cid, published_at, views=100):
        con = app_mod._db()
        con.execute(
            "INSERT INTO chzzk_clips (id, member, member_label, channel, title, thumbnail_url, views, published_at, duration, url) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            ("chzzk:" + cid, "yuni", "유니", "아야츠노 유니", "t", "", views, published_at, 10, "https://chzzk.naver.com/clips/" + cid),
        )
        con.commit()
        con.close()

    def test_year_uses_rolling_365_days_not_calendar_year(self):
        # 1월 1일 직후처럼 '올해 1월 1일' 기준이면 비어 버리는 상황을 재현한다.
        # now = 2027-01-01 00:30 KST (ms). 최근 365일 안의 클립(2026-12-31)은 포함돼야 한다.
        from datetime import datetime, timezone, timedelta
        kst = timezone(timedelta(hours=9))
        now_ms = int(datetime(2027, 1, 1, 0, 30, tzinfo=kst).timestamp() * 1000)
        inside = now_ms - 2 * 86400000          # 2일 전 → 포함
        edge = now_ms - 365 * 86400000 + 60000  # 365일 직전 → 포함
        outside = now_ms - 365 * 86400000 - 60000  # 365일보다 오래됨 → 제외
        self._insert("inside", inside, views=300)
        self._insert("edge", edge, views=200)
        self._insert("outside", outside, views=100)

        out = app_mod._chzzk_for_period("year", now_ms)
        ids = [c["id"] for c in out]
        self.assertIn("chzzk:inside", ids)
        self.assertIn("chzzk:edge", ids)
        self.assertNotIn("chzzk:outside", ids)
        # views 내림차순 정렬 확인
        self.assertEqual(ids[:2], ["chzzk:inside", "chzzk:edge"])

    def test_week_and_day_unchanged(self):
        from datetime import datetime, timezone, timedelta
        kst = timezone(timedelta(hours=9))
        now_ms = int(datetime(2027, 1, 1, 0, 30, tzinfo=kst).timestamp() * 1000)
        self._insert("d", now_ms - 2 * 3600000, views=10)
        self._insert("w", now_ms - 3 * 86400000, views=20)
        self._insert("y", now_ms - 200 * 86400000, views=30)
        self.assertEqual([c["id"] for c in app_mod._chzzk_for_period("day", now_ms)], ["chzzk:d"])
        self.assertEqual(sorted(c["id"] for c in app_mod._chzzk_for_period("week", now_ms)), ["chzzk:d", "chzzk:w"])
        self.assertEqual(len(app_mod._chzzk_for_period("year", now_ms)), 3)


class ChzzkLiveUrlTests(unittest.TestCase):
    """치지직 '치지직에서 보기' 링크는 방송 번호(liveId)가 아니라 32자리 channelId 를 쓴다."""
    YUNI_CID = "45e71a76e949e16a34764deb962f9d9f"

    def test_helper_uses_channel_id_only(self):
        self.assertEqual(app_mod._chzzk_live_url(self.YUNI_CID),
                         "https://chzzk.naver.com/live/" + self.YUNI_CID)
        for bad in ("23057649", "", None, "xyz", "g" * 32, self.YUNI_CID + "0"):
            self.assertEqual(app_mod._chzzk_live_url(bad), "", repr(bad))

    def test_fetch_live_keeps_channel_url_when_detail_has_live_id(self):
        import json as _json

        class FakeBatch:
            def json(self):
                return {"yuni": {"live": True, "title": "방송", "category": "게임",
                                 "viewers": 10, "openedAt": 1798694822000,
                                 "channelId": "45e71a76e949e16a34764deb962f9d9f"}}

        self_cid = self.YUNI_CID
        detail = {"status": "OPEN", "liveId": 23057649, "channelId": self_cid,
                  "liveTitle": "방송", "concurrentUserCount": 12}
        with mock.patch.object(app_mod, "_get", return_value=FakeBatch()), \
             mock.patch.object(app_mod, "_chzzk_live_detail", return_value=detail):
            res = app_mod.fetch_live()
        it = res["items"]["yuni"]
        self.assertEqual(it["url"], "https://chzzk.naver.com/live/" + self.YUNI_CID)
        self.assertEqual(it["live_id"], "23057649")
        self.assertEqual(it["channel_id"], self_cid)

    def test_live_block_rewrites_stale_liveid_url_from_cache(self):
        import json as _json
        cached = {"items": {"yuni": {"live": True, "title": "t", "category": "c", "viewers": 1,
                                    "opened_at": 1, "channel_id": self.YUNI_CID,
                                    "url": "https://chzzk.naver.com/live/23057649",
                                    "live_id": "23057649"}}}
        rows = {"live": {"payload": _json.dumps(cached)}}
        out = app_mod._live_block(rows)
        yuni = [i for i in out["items"] if i["key"] == "yuni"][0]
        self.assertEqual(yuni["url"], "https://chzzk.naver.com/live/" + self.YUNI_CID)
        self.assertEqual(yuni["live_id"], "23057649")


if __name__ == "__main__":
    unittest.main(verbosity=2)
