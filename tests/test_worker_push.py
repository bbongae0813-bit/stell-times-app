# -*- coding: utf-8 -*-
"""스텔 타임즈 — Cloudflare Workers 실시간 라이브 + Web Push 검증 테스트.

  python3 -m unittest discover -s tests -v

검증 항목
  1) cloudflare-worker/worker.js
     - ES 모듈 문법(esprima parseModule), 외부 npm 의존성 없음(Web Crypto)
     - 16개 채널 channelId 가 app.py 의 ENTITIES 와 정확히 일치
     - wrangler.toml · README.md 구성, 비공개키 미커밋
  2) generate_vapid.py
     - P-256 키쌍 생성(공개 65바이트 0x04 시작 · 비공개 32바이트) 및 공개키-비공개키 일치
  3) worker.js 실행 검증 (Node 20+ 내장 Web Crypto, 로컬에 node 가 있을 때만)
     - /health · /api/live · /api/vapid-public-key · CORS(OPTIONS 포함)
     - /api/live: 16개 채널 병렬 조회, 20초 캐시, 일부 실패 시 직전 상태 유지, URL 은 32자리 channelId
     - /api/subscribe · /api/unsubscribe KV 저장/삭제, 잘못된 endpoint(SSRF) 차단
     - /api/test-push → 실제 Web Push 요청을 가로채 Python cryptography 로
       · VAPID ES256 JWT 서명·클레임(aud·sub·exp·k) 검증
       · aes128gcm(RFC 8291/8188) 복호화 후 payload(제목·본문·진동·클릭 URL) 검증
     - Cron scheduled: 첫 실행은 기준선만 저장, 새 생방송만 해당 멤버 구독자에게 발송,
       중복 없음, 410 Gone 구독 자동 삭제
  4) 모바일 웹앱 연동
     - mobile/sw.js: 캐시 v5 · push 이벤트(showNotification · vibrate) · notificationclick
     - scripts/build_mobile_site.py / mobile-site/index.html: PUSH_API_BASE 기본 "" (정적 모드 유지),
       Worker 우선 조회 + data/live.json 폴백, 설정 시트 백그라운드 푸시 토글 · 테스트 푸시 버튼
     - desktop index.html 은 건드리지 않음(백그라운드 푸시 코드 없음)
     - esprima 로 mobile/sw.js 및 인라인 스크립트 문법 검사
"""
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CF_DIR = os.path.join(REPO_ROOT, "cloudflare-worker")
KST = timezone(timedelta(hours=9))

APP_ORIGIN = "https://bbongae0813-bit.github.io"
APP_URL = APP_ORIGIN + "/stell-times-app/app/"


def _read(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def _b64u_decode(s):
    s = str(s).replace("-", "+").replace("_", "/")
    s += "=" * (-len(s) % 4)
    return base64.b64decode(s)


def _b64u_encode(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


def _find_node():
    for env_name in ("STELL_NODE", "NODE_BIN"):
        p = os.environ.get(env_name, "").strip()
        if p and os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    p = shutil.which("node")
    if p:
        return p
    for cand in (os.path.join(REPO_ROOT, "..", "..", ".local", "node", "bin", "node"),
                 os.path.expanduser("~/.local/node/bin/node")):
        cand = os.path.abspath(cand)
        if os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return None


def _app_channels():
    """app.py 의 ENTITIES 에서 (key, channelId) 목록을 읽는다 (flask import 없이)."""
    src = _read(os.path.join(REPO_ROOT, "app.py"))
    pairs = re.findall(r'\{\s*"key":\s*"([a-z]+)".*?"chzzk":\s*"([0-9a-f]{32})"', src, re.S)
    out = {}
    for k, cid in pairs:
        if k not in out:
            out[k] = cid
    return out


def _worker_channels():
    src = _read(os.path.join(CF_DIR, "worker.js"))
    pairs = re.findall(r"\{\s*key:\s*'([a-z]+)'[^}]*channelId:\s*'([0-9a-f]{32})'", src)
    return {k: cid for k, cid in pairs}


# ───────────────────────────── Web Push 복호·검증 (cryptography) ─────────────────────────────

def _decrypt_aes128gcm(body, ua_private_key, auth_secret, ua_public_raw):
    """RFC 8291/8188 aes128gcm 본문을 복호화해 payload 문자열을 돌려준다."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    assert len(body) > 21 + 65, "body too short: %d" % len(body)
    salt = body[:16]
    rs = int.from_bytes(body[16:20], "big")
    idlen = body[20]
    keyid = body[21:21 + idlen]
    ciphertext = body[21 + idlen:]
    assert idlen == 65 and keyid[0] == 0x04, "ephemeral key header invalid (idlen=%d)" % idlen
    assert rs >= 18, "record size invalid: %d" % rs

    as_pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), keyid)
    shared = ua_private_key.exchange(ec.ECDH(), as_pub)
    assert len(shared) == 32

    ikm = HKDF(algorithm=hashes.SHA256(), length=32, salt=auth_secret,
               info=b"WebPush: info\x00" + ua_public_raw + keyid).derive(shared)
    cek = HKDF(algorithm=hashes.SHA256(), length=16, salt=salt,
               info=b"Content-Encoding: aes128gcm\x00").derive(ikm)
    nonce = HKDF(algorithm=hashes.SHA256(), length=12, salt=salt,
                 info=b"Content-Encoding: nonce\x00").derive(ikm)
    plaintext = AESGCM(cek).decrypt(nonce, ciphertext, None)
    assert plaintext.endswith(b"\x02"), "missing last-record delimiter 0x02"
    # 단일 레코드: 마지막 0x02 앞의 0x00 들은 패딩
    data = plaintext[:-1].rstrip(b"\x00")
    return data.decode("utf-8")


def _verify_vapid_jwt(auth_header, endpoint, vapid_public_b64, subject, now=None):
    """Authorization: vapid t=<jwt>, k=<pub> 헤더를 검증하고 payload 를 돌려준다."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec, utils

    m = re.match(r"^vapid\s+t=([A-Za-z0-9_.\-]+),\s*k=([A-Za-z0-9_\-]+)\s*$", auth_header or "")
    assert m, "unexpected Authorization header: %r" % (auth_header,)
    jwt, k = m.group(1), m.group(2)
    assert k == vapid_public_b64, "k= does not match VAPID public key"
    h_b64, p_b64, s_b64 = jwt.split(".")
    header = json.loads(_b64u_decode(h_b64))
    payload = json.loads(_b64u_decode(p_b64))
    assert header.get("alg") == "ES256" and header.get("typ") == "JWT", header
    sig = _b64u_decode(s_b64)
    assert len(sig) == 64, "ES256 signature must be r||s 64 bytes"
    pub = _b64u_decode(vapid_public_b64)
    assert len(pub) == 65 and pub[0] == 0x04
    nums = ec.EllipticCurvePublicNumbers(
        int.from_bytes(pub[1:33], "big"), int.from_bytes(pub[33:65], "big"), ec.SECP256R1()
    )
    der = utils.encode_dss_signature(int.from_bytes(sig[:32], "big"), int.from_bytes(sig[32:], "big"))
    nums.public_key().verify(der, (h_b64 + "." + p_b64).encode("ascii"), ec.ECDSA(hashes.SHA256()))
    aud = "{0.scheme}://{0.netloc}".format(__import__("urllib.parse", fromlist=["urlsplit"]).urlsplit(endpoint))
    assert payload.get("aud") == aud, payload
    assert payload.get("sub") == subject, payload
    now = int(now if now is not None else __import__("time").time())
    exp = int(payload.get("exp", 0))
    assert now - 60 < exp <= now + 24 * 3600 + 60, "exp out of range: %s" % exp
    return payload


# ───────────────────────────── 1) 정적 검사 ─────────────────────────────

class WorkerStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.worker = _read(os.path.join(CF_DIR, "worker.js"))
        cls.wrangler = _read(os.path.join(CF_DIR, "wrangler.toml"))
        cls.readme = _read(os.path.join(CF_DIR, "README.md"))
        cls.gen = _read(os.path.join(CF_DIR, "generate_vapid.py"))

    def test_files_exist(self):
        for name in ("worker.js", "wrangler.toml", "generate_vapid.py", "README.md"):
            self.assertTrue(os.path.isfile(os.path.join(CF_DIR, name)), name)

    def test_worker_js_is_valid_es_module(self):
        try:
            import esprima
        except ImportError:
            self.skipTest("esprima 미설치")
        esprima.parseModule(self.worker)

    def test_worker_has_no_npm_imports(self):
        # Cloudflare 내장 Web Crypto 만 쓴다 — import/require 로 외부 패키지를 끌어오지 않는다.
        self.assertIsNone(re.search(r"^\s*import\s", self.worker, re.M))
        self.assertNotIn("require(", self.worker)
        self.assertIn("crypto.subtle", self.worker)
        self.assertIn("export default", self.worker)

    def test_channels_match_app_py_exactly(self):
        app_ch = _app_channels()
        worker_ch = _worker_channels()
        self.assertEqual(len(app_ch), 16, "app.py 채널이 16개가 아니다: %d" % len(app_ch))
        self.assertEqual(len(worker_ch), 16, "worker.js CHANNELS 가 16개가 아니다: %d" % len(worker_ch))
        self.assertEqual(worker_ch, app_ch)
        # 32자리 소문자 hex 인지
        for cid in worker_ch.values():
            self.assertRegex(cid, r"^[0-9a-f]{32}$")

    def test_required_routes_and_features_present(self):
        for s in ("/api/live", "/api/vapid-public-key", "/api/subscribe", "/api/unsubscribe",
                  "/api/test-push", "/health", "Promise.allSettled", "live-status",
                  "STELL_KV", "last_live_state", "aes128gcm", "vapid t=", "VAPID_PUBLIC_KEY",
                  "VAPID_PRIVATE_KEY", "VAPID_SUBJECT", "OPTIONS", "https://bbongae0813-bit.github.io",
                  "localhost", "127\\.0\\.0\\.1", "scheduled", "crons", "subscription_gone"):
            self.assertIn(s, self.worker if s != "crons" else self.wrangler, s)

    def test_wrangler_toml(self):
        self.assertIn('name = "stell-times-push"', self.wrangler)
        self.assertIn('main = "worker.js"', self.wrangler)
        self.assertRegex(self.wrangler, r'compatibility_date\s*=\s*"\d{4}-\d{2}-\d{2}"')
        self.assertIn('[triggers]', self.wrangler)
        self.assertIn('crons = ["*/2 * * * *"]', self.wrangler)
        self.assertIn('binding = "STELL_KV"', self.wrangler)

    def test_readme_covers_beginner_steps(self):
        for kw in ("Cloudflare", "STELL_KV", "VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY", "VAPID_SUBJECT",
                   "*/2 * * * *", "workers.dev", "PUSH_API_BASE", "KV", "Cron", "테스트 푸시", "generate_vapid.py"):
            self.assertIn(kw, self.readme, kw)

    def test_no_private_key_or_secret_committed(self):
        for path in (os.path.join(CF_DIR, "worker.js"), os.path.join(CF_DIR, "wrangler.toml"),
                     os.path.join(CF_DIR, "generate_vapid.py"), os.path.join(CF_DIR, "README.md")):
            text = _read(path)
            self.assertNotIn("-----BEGIN", text, path)
            self.assertIsNone(re.search(r"VAPID_PRIVATE_KEY\s*=\s*[\"'][A-Za-z0-9_\-]{30,}[\"']", text), path)
            # 40자 이상의 URL-safe Base64 리터럴(실제 키로 보이는 값)이 없는지
            suspicious = [m for m in re.findall(r"[A-Za-z0-9_\-]{60,}", text)]
            self.assertEqual(suspicious, [], "%s 에 키로 보이는 긴 문자열이 있다" % path)


class GenerateVapidTests(unittest.TestCase):
    def _run(self, *args):
        proc = subprocess.run(
            [sys.executable, os.path.join(CF_DIR, "generate_vapid.py")] + list(args),
            capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout

    def test_generate_json_keypair(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec

        out = json.loads(self._run("--json", "--subject", "mailto:stell-test@example.com"))
        pub = _b64u_decode(out["VAPID_PUBLIC_KEY"])
        priv = _b64u_decode(out["VAPID_PRIVATE_KEY"])
        self.assertEqual(len(pub), 65)
        self.assertEqual(pub[0], 0x04)
        self.assertEqual(len(priv), 32)
        self.assertEqual(out["VAPID_SUBJECT"], "mailto:stell-test@example.com")
        # 비공개키로 공개키를 다시 계산해 일치하는지
        key = ec.derive_private_key(int.from_bytes(priv, "big"), ec.SECP256R1())
        derived = key.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )
        self.assertEqual(derived, pub)
        # 다시 만들면 다른 키
        out2 = json.loads(self._run("--json"))
        self.assertNotEqual(out["VAPID_PRIVATE_KEY"], out2["VAPID_PRIVATE_KEY"])

    def test_openssl_fallback(self):
        if not shutil.which("openssl"):
            self.skipTest("openssl 없음")
        sys.path.insert(0, CF_DIR)
        try:
            import generate_vapid as gv
        finally:
            sys.path.pop(0)
        d, pub = gv._generate_with_openssl()
        self.assertEqual(len(d), 32)
        self.assertEqual(len(pub), 65)
        self.assertEqual(pub[0], 0x04)


# ───────────────────────────── 2) Worker 실행 · Web Push 상호 검증 ─────────────────────────────

class WebPushInteropTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = _find_node()
        if not cls.node:
            raise unittest.SkipTest("node 런타임이 없어 worker 실행 검증을 건너뜁니다 (STELL_NODE 또는 PATH 에 node)")
        try:
            import cryptography  # noqa: F401
        except ImportError:
            raise unittest.SkipTest("cryptography 미설치 — Web Push 복호 검증을 건너뜁니다")

        cls.vapid = json.loads(subprocess.run(
            [sys.executable, os.path.join(CF_DIR, "generate_vapid.py"), "--json", "--subject", "mailto:stell-test@example.com"],
            capture_output=True, text=True, timeout=60, check=True,
        ).stdout)
        cls.subject = cls.vapid["VAPID_SUBJECT"]

        with tempfile.TemporaryDirectory(prefix="stell-worker-harness-") as td:
            shutil.copyfile(os.path.join(CF_DIR, "worker.js"), os.path.join(td, "worker.mjs"))
            shutil.copyfile(os.path.join(REPO_ROOT, "tests", "worker_push_harness.mjs"),
                            os.path.join(td, "worker_push_harness.mjs"))
            env = dict(os.environ)
            env.update({
                "VAPID_PUBLIC_KEY": cls.vapid["VAPID_PUBLIC_KEY"],
                "VAPID_PRIVATE_KEY": cls.vapid["VAPID_PRIVATE_KEY"],
                "VAPID_SUBJECT": cls.subject,
            })
            proc = subprocess.run(
                [cls.node, os.path.join(td, "worker_push_harness.mjs")],
                cwd=td, env=env, capture_output=True, text=True, timeout=120,
            )
            if proc.returncode != 0:
                raise AssertionError("worker harness 실패:\nSTDERR:\n%s\nSTDOUT:\n%s" % (proc.stderr[-4000:], proc.stdout[-1000:]))
            cls.out = json.loads(proc.stdout)
        cls.R = cls.out["results"]
        cls.caps = cls.out["captures"]
        cls.subs = cls.out["subs"]

    # ── 도우미 ──
    def _sub_priv(self, tag):
        from cryptography.hazmat.primitives.asymmetric import ec
        s = self.subs[tag]
        return ec.derive_private_key(int.from_bytes(_b64u_decode(s["jwk"]["d"]), "big"), ec.SECP256R1())

    def _decrypt_capture(self, cap, tag):
        from cryptography.hazmat.primitives import serialization
        s = self.subs[tag]
        priv = self._sub_priv(tag)
        pub_raw = priv.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        self.assertEqual(_b64u_encode(pub_raw), s["keys"]["p256dh"])
        body = base64.b64decode(cap["body_b64"])
        plain = _decrypt_aes128gcm(body, priv, _b64u_decode(s["keys"]["auth"]), pub_raw)
        return json.loads(plain)

    def _check_push(self, cap, tag):
        self.assertEqual(cap["method"], "POST")
        h = cap["headers"]
        self.assertEqual(h.get("content-encoding"), "aes128gcm")
        self.assertEqual(h.get("content-type"), "application/octet-stream")
        self.assertIn("ttl", h)
        _verify_vapid_jwt(h.get("authorization"), cap["url"], self.vapid["VAPID_PUBLIC_KEY"], self.subject)
        return self._decrypt_capture(cap, tag)

    def _caps_for(self, endpoint, start=0):
        return [(i, c) for i, c in enumerate(self.caps) if i >= start and c["url"] == endpoint]

    # ── health · vapid · CORS ──
    def test_health_and_vapid(self):
        for key in ("healthRoot", "health"):
            r = self.R[key]
            self.assertEqual(r["status"], 200, key)
            self.assertTrue(r["data"]["ok"])
            self.assertEqual(r["data"]["service"], "stell-times-push")
            self.assertEqual(r["data"]["configured"], {"kv": True, "vapid": True})
            self.assertEqual(r["data"]["channels"], 16)
        self.assertEqual(self.R["healthRoot"]["headers"].get("access-control-allow-origin"), APP_ORIGIN)
        self.assertNotIn("access-control-allow-origin", self.R["healthEvil"]["headers"])
        v = self.R["vapid"]
        self.assertEqual(v["status"], 200)
        self.assertEqual(v["data"]["publicKey"], self.vapid["VAPID_PUBLIC_KEY"])

    def test_cors_preflight(self):
        r = self.R["corsApp"]
        self.assertEqual(r["status"], 204)
        self.assertEqual(r["headers"].get("access-control-allow-origin"), APP_ORIGIN)
        self.assertIn("POST", r["headers"].get("access-control-allow-methods", ""))
        self.assertIn("Content-Type", r["headers"].get("access-control-allow-headers", ""))
        for k in ("corsLocal", "corsLoop"):
            self.assertEqual(self.R[k]["headers"].get("access-control-allow-origin"),
                             {"corsLocal": "http://localhost:5173", "corsLoop": "http://127.0.0.1:8000"}[k], k)
        self.assertNotIn("access-control-allow-origin", self.R["corsEvil"]["headers"])

    # ── /api/live ──
    def test_live_lookup_and_cache(self):
        r = self.R["live1"]
        self.assertEqual(r["status"], 200)
        d = r["data"]
        self.assertFalse(d["static_mode"])
        self.assertTrue(d["realtime"])
        self.assertIsInstance(d["fetched_at"], int)
        self.assertIn("generated_at", d)
        self.assertTrue(d["live"]["available"])
        items = d["live"]["items"]
        self.assertEqual(len(items), 16)
        byk = {it["key"]: it for it in items}
        self.assertEqual(set(byk.keys()), set(_app_channels().keys()))

        opened = int(datetime(2027, 1, 2, 15, 7, 47, tzinfo=KST).timestamp() * 1000)
        hina = byk["hina"]
        self.assertTrue(hina["live"])
        self.assertEqual(hina["title"], "기습방송하기그리고기습으로꺼버리고")
        self.assertEqual(hina["category"], "talk")
        self.assertEqual(hina["viewers"], 4885)
        self.assertEqual(hina["concurrent_count"], 4885)
        self.assertEqual(hina["opened_at"], opened)
        self.assertEqual(hina["url"], "https://chzzk.naver.com/live/b044e3a3b9259246bc92e863e7d3f3b8")
        self.assertEqual(hina["channel_id"], "b044e3a3b9259246bc92e863e7d3f3b8")
        self.assertEqual(hina["tags"], ["스텔라이브", "버튜버", "2기생", "히나", "노래"])
        self.assertTrue(byk["toa"]["live"])
        self.assertEqual(byk["toa"]["opened_at"],
                         int(datetime(2027, 1, 2, 0, 5, 10, tzinfo=KST).timestamp() * 1000))
        self.assertTrue(byk["gangji"]["live"])
        self.assertEqual(byk["gangji"]["opened_at"],
                         int(datetime(2027, 1, 1, 23, 59, 59, tzinfo=KST).timestamp() * 1000))
        self.assertFalse(byk["yuni"]["live"])
        self.assertFalse(byk["stellive"]["live"])
        # 모든 라이브 URL 은 32자리 channelId
        for it in items:
            if it.get("live"):
                self.assertRegex(it["url"], r"^https://chzzk\.naver\.com/live/[0-9a-f]{32}$")
                self.assertEqual(it["url"], "https://chzzk.naver.com/live/" + _app_channels()[it["key"]])
        # 16개 채널을 병렬 조회하고, 20초 캐시 안의 두 번째 호출은 치지직을 다시 부르지 않는다
        self.assertEqual(self.R["chzzkHitsAfterLive1"], 16)
        self.assertEqual(self.R["chzzkHitsAfterLive2"], 16)
        self.assertEqual(self.R["live2"]["status"], 200)

    def test_live_partial_failure_keeps_previous_state(self):
        r = self.R["livePartial"]
        self.assertEqual(r["status"], 200)
        byk = {it["key"]: it for it in r["data"]["live"]["items"]}
        self.assertEqual(len(byk), 16)
        # gangji 조회만 실패 → 직전에 켜져 있던 상태(시청자 12345)를 그대로 유지
        self.assertTrue(byk["gangji"]["live"])
        self.assertEqual(byk["gangji"]["viewers"], 12345)
        self.assertFalse(r["data"]["sources"]["channels"]["gangji"]["ok"])
        self.assertTrue(r["data"]["sources"]["channels"]["hina"]["ok"])

    def test_live_all_fail_returns_502(self):
        r = self.R["liveAllFail"]
        self.assertEqual(r["status"], 502)
        self.assertFalse(r["data"]["ok"])
        self.assertEqual(r["data"]["error"], "chzzk_unreachable")

    # ── 구독 KV ──
    def test_subscribe_unsubscribe_kv(self):
        ep_a = self.subs["A"]["endpoint"]
        exp_id = hashlib.sha256(ep_a.encode("utf-8")).hexdigest()
        ra = self.R["subscribeA"]
        self.assertEqual(ra["status"], 200)
        self.assertEqual(ra["data"]["id"], exp_id)
        self.assertEqual(ra["data"]["members"], ["all"])
        self.assertEqual(self.R["subscribeB"]["data"]["members"], ["hina"])
        self.assertEqual(self.R["subscribeC"]["data"]["members"], ["yuni"])

        kv = self.R["kvAfterSubscribe"]
        self.assertIn("sub:" + exp_id, kv)
        rec = json.loads(kv["sub:" + exp_id])
        self.assertEqual(rec["endpoint"], ep_a)
        self.assertEqual(rec["keys"], self.subs["A"]["keys"])
        self.assertEqual(rec["members"], ["all"])
        self.assertIn("created_at", rec)
        self.assertIn("updated_at", rec)
        self.assertIn("sub:" + hashlib.sha256(self.subs["B"]["endpoint"].encode()).hexdigest(), kv)

        self.assertEqual(self.R["subscribeBadHost"]["status"], 400)
        self.assertEqual(self.R["subscribeBadHost"]["data"]["error"], "invalid_endpoint")
        self.assertEqual(self.R["subscribeBadKeys"]["status"], 400)
        self.assertEqual(self.R["subscribeBadKeys"]["data"]["error"], "invalid_keys")
        self.assertEqual(self.R["subscribeNoKV"]["status"], 503)
        self.assertEqual(self.R["subscribeNoKV"]["data"]["error"], "kv_not_configured")

    # ── 테스트 푸시 + 암호화/VAPID 검증 ──
    def test_test_push_encryption_and_vapid(self):
        ep_a = self.subs["A"]["endpoint"]
        self.assertEqual(self.R["testPushBody"]["status"], 200)
        self.assertTrue(self.R["testPushBody"]["data"]["sent"])
        caps_a = self._caps_for(ep_a)
        self.assertGreaterEqual(len(caps_a), 1)
        payload = self._check_push(caps_a[0][1], "A")
        self.assertEqual(payload["title"], "스텔 타임즈 테스트 알림")
        self.assertIn("화면을 꺼 둔 상태에서도", payload["body"])
        self.assertEqual(payload["url"], APP_URL)
        self.assertEqual(payload["tag"], "stell-test")
        self.assertEqual(payload["vibrate"], [120, 60, 120])
        self.assertEqual(payload["tab"], "live")
        self.assertTrue(payload["icon"].endswith("/stell-times-app/app/icons/icon-192.png"))

    def test_test_push_stored_endpoint_and_410(self):
        ep_b = self.subs["B"]["endpoint"]
        self.assertEqual(self.R["testPushStored"]["status"], 200)
        caps_b = self._caps_for(ep_b)
        self.assertEqual(len(caps_b), 1)
        payload = self._check_push(caps_b[0][1], "B")
        self.assertEqual(payload["title"], "스텔 타임즈 테스트 알림")
        self.assertEqual(payload["url"], APP_URL)

        self.assertEqual(self.R["testPush410"]["status"], 410)
        self.assertEqual(self.R["testPush410"]["data"]["error"], "subscription_gone")
        caps_a = self._caps_for(self.subs["A"]["endpoint"])
        self.assertEqual(caps_a[-1][1]["status"], 410)

    # ── Cron scheduled ──
    def test_cron_baseline_saves_state_without_push(self):
        b = self.R["baseline"]
        self.assertEqual(b["pushes"], 0)
        state = json.loads(b["kv"]["last_live_state"])
        opened_hina = str(int(datetime(2027, 1, 2, 15, 7, 47, tzinfo=KST).timestamp() * 1000))
        self.assertEqual(state["live"].get("hina"), opened_hina)
        self.assertIn("toa", state["live"])
        self.assertIn("gangji", state["live"])
        self.assertNotIn("yuni", state["live"])

    def test_cron_new_live_push_and_member_filter(self):
        s = self.R["scheduledNew"]
        self.assertEqual(s["pushes"], 3)   # yuni → A·C, mary → A
        ep_a, ep_b, ep_c = (self.subs[t]["endpoint"] for t in ("A", "B", "C"))
        # 이 시점의 캡처들만 (뒤 시나리오 캡처 제외)
        new_caps = self.caps[s["start"]:s["end"]]
        self.assertEqual(len(new_caps), 3)
        got = []
        for cap in new_caps:
            tag = "A" if cap["url"] == ep_a else ("B" if cap["url"] == ep_b else ("C" if cap["url"] == ep_c else None))
            self.assertIsNotNone(tag, cap["url"])
            self.assertEqual(cap["status"], 201)
            pl = self._check_push(cap, tag)
            got.append((tag, pl))

        yuni_url = "https://chzzk.naver.com/live/45e71a76e949e16a34764deb962f9d9f"
        mary_url = "https://chzzk.naver.com/live/792acf9ca28b42918710327e14b06b68"
        yuni_p = [pl for tag, pl in got if pl["tag"] == "stell-live-yuni"]
        mary_p = [pl for tag, pl in got if pl["tag"] == "stell-live-mary"]
        self.assertEqual(len(yuni_p), 2)
        self.assertEqual(sorted(tag for tag, pl in got if pl["tag"] == "stell-live-yuni"), ["A", "C"])
        self.assertEqual(sorted(tag for tag, pl in got if pl["tag"] == "stell-live-mary"), ["A"])
        for pl in yuni_p:
            self.assertIn("아야츠노 유니", pl["title"])
            self.assertIn("생방송 시작", pl["title"])
            self.assertIn("2027 첫 공포겜", pl["body"])
            self.assertEqual(pl["url"], yuni_url)
            self.assertEqual(pl["vibrate"], [120, 60, 120])
        for pl in mary_p:
            self.assertIn("토키노 메리", pl["title"])
            self.assertIn("새해 첫 날", pl["body"])
            self.assertEqual(pl["url"], mary_url)

        state = json.loads(s["kv"]["last_live_state"])
        self.assertIn("yuni", state["live"])
        self.assertIn("mary", state["live"])
        self.assertNotIn("toa", state["live"])    # 종료된 방송은 상태에서 빠짐

    def test_cron_no_duplicate_push(self):
        self.assertEqual(self.R["scheduledRepeat"]["pushes"], 0)

    def test_cron_410_deletes_subscription(self):
        g = self.R["scheduledGone"]
        self.assertEqual(g["pushes"], 1)
        gone_caps = self.caps[g["start"]:g["end"]]
        self.assertEqual(len(gone_caps), 1)
        cap = gone_caps[0]
        self.assertEqual(cap["url"], self.subs["A"]["endpoint"])
        self.assertEqual(cap["status"], 410)
        pl = self._check_push(cap, "A")
        self.assertEqual(pl["tag"], "stell-live-rin")
        self.assertIn("아오쿠모 린", pl["title"])
        self.assertEqual(pl["url"], "https://chzzk.naver.com/live/516937b5f85cbf2249ce31b0ad046b0f")
        state = json.loads(g["kv"]["last_live_state"])
        self.assertIn("rin", state["live"])
        # 410 Gone 구독은 KV 에서 자동 삭제
        a_key = "sub:" + hashlib.sha256(self.subs["A"]["endpoint"].encode()).hexdigest()
        self.assertNotIn(a_key, g["kv"])

    def test_unsubscribe_and_missing_subscription(self):
        self.assertTrue(self.R["unsubscribeC"]["data"]["removed"])
        self.assertFalse(self.R["unsubscribeCAgain"]["data"]["removed"])
        c_key = "sub:" + hashlib.sha256(self.subs["C"]["endpoint"].encode()).hexdigest()
        self.assertNotIn(c_key, self.R["kvAfterUnsubscribe"])
        self.assertEqual(self.R["testPushAfterDelete"]["status"], 404)
        self.assertEqual(self.R["testPushAfterDelete"]["data"]["error"], "not_subscribed")

    def test_not_found(self):
        self.assertEqual(self.R["notFound"]["status"], 404)
        self.assertEqual(self.R["subscribeGet"]["status"], 404)


# ───────────────────────────── 3) 모바일 웹앱 연동 ─────────────────────────────

class MobilePushIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build_py = _read(os.path.join(REPO_ROOT, "scripts", "build_mobile_site.py"))
        cls.index = _read(os.path.join(REPO_ROOT, "index.html"))
        cls.mobile = _read(os.path.join(REPO_ROOT, "mobile-site", "index.html"))
        cls.mobile_sw = _read(os.path.join(REPO_ROOT, "mobile", "sw.js"))
        cls.mobile_site_sw = _read(os.path.join(REPO_ROOT, "mobile-site", "sw.js"))

    def test_push_api_base_default_empty(self):
        import scripts.build_mobile_site as bms
        self.assertEqual(bms.PUSH_API_BASE, "")
        self.assertIn('PUSH_API_BASE = ""', self.build_py)
        self.assertIn("var PUSH_API_BASE = '';", self.mobile)
        # 데스크톱/서버용 원본은 건드리지 않는다
        self.assertNotIn("PUSH_API_BASE", self.index)
        self.assertNotIn("fetchLiveJson", self.index)

    def test_one_line_push_api_base_turns_it_on(self):
        """build_mobile_site.py 의 PUSH_API_BASE 한 줄만 바꾸면 모바일 index.html 에 Worker 주소가 심긴다."""
        import scripts.build_mobile_site as bms
        old = bms.PUSH_API_BASE
        tmp = tempfile.mkdtemp(prefix="stell-mobile-push-base-")
        try:
            bms.PUSH_API_BASE = "https://stell-times-push.test.workers.dev"
            bms.build(tmp)
            built = _read(os.path.join(tmp, "index.html"))
            self.assertIn("var PUSH_API_BASE = 'https://stell-times-push.test.workers.dev';", built)
            self.assertNotIn(bms.PUSH_API_BASE_MARKER, built)
            # 이 설정으로도 문법이 깨지지 않는다
            try:
                import esprima
            except ImportError:
                esprima = None
            if esprima:
                for js in re.findall(r"<script(?:\s[^>]*)?>(.*?)</script>", built, re.S):
                    esprima.parseScript(js)
        finally:
            bms.PUSH_API_BASE = old
            shutil.rmtree(tmp, ignore_errors=True)

    def test_mobile_sw_push_handler_and_cache_v5(self):
        for name, sw in (("mobile/sw.js", self.mobile_sw), ("mobile-site/sw.js", self.mobile_site_sw)):
            self.assertIn("const CACHE = 'stell-times-mobile-v5';", sw, name)
            self.assertIn("self.addEventListener('push'", sw, name)
            self.assertIn("self.registration.showNotification", sw, name)
            self.assertIn("event.data.json()", sw, name)
            self.assertIn("vibrate", sw, name)
            self.assertIn("[120, 60, 120]", sw, name)
            self.assertIn("notificationclick", sw, name)
            self.assertIn("self.clients.openWindow", sw, name)
            self.assertIn("renotify: true", sw, name)

    def test_mobile_push_ui_wired(self):
        m = self.mobile
        for s in ("id=\"pushRow\"", "id=\"pushNote\"", "id=\"pushToggleWrap\"", "id=\"pushToggle\"",
                  "id=\"pushTestBtn\"", "🔔 테스트 푸시", "data-action=\"push-test\"",
                  "백그라운드 푸시", "서버 연결 준비됨", "화면 꺼도 알림"):
            self.assertIn(s, m, s)

    def test_mobile_push_runtime_code(self):
        m = self.mobile
        for s in ("function fetchLiveJson", "function pushConfigured", "function syncPushUI",
                  "function enablePush", "function disablePush", "function syncPushSubscription",
                  "function sendPushTest", "function pushRefresh",
                  "applicationServerKey", "userVisibleOnly: true",
                  "pushManager.subscribe", "pushManager.getSubscription",
                  "/api/vapid-public-key", "/api/subscribe", "/api/unsubscribe", "/api/test-push",
                  "/api/live", "else if (a === 'push-test') sendPushTest();",
                  "if (k === 'pinsOnly'", "syncPushUI();", "initPush();"):
            self.assertIn(s, m, s)

    def test_worker_first_live_fetch_with_static_fallback(self):
        m = self.mobile
        # pingLive 는 fetchLiveJson() 를 쓰고, Worker 가 있으면 Worker → 실패 시 data/live.json 폴백
        self.assertIn("fetchLiveJson()", m)
        seg = m[m.index("function fetchLiveJson()"):]
        seg = seg[:seg.index("\nfunction ")]
        self.assertIn("var base = pushBase();", seg)
        self.assertIn("base + '/api/live'", seg)
        self.assertIn("./data/live.json?t=", seg)
        self.assertIn(".catch(function(){", seg)
        self.assertIn("fetch(local, { cache: 'no-store' })", seg)
        # 정적 스냅샷(load.json)이 방금 받은 실시간 현황을 덮지 않게 keepFreshLive 사용
        self.assertIn("function keepFreshLive", m)
        self.assertIn("keepFreshLive(j)", m)
        # Worker 가 연결되면 보이는 동안 더 자주(15초) 확인
        self.assertIn("NPOLL_MS = 15000", m)

    def test_static_mode_text_only(self):
        m = self.mobile
        self.assertIn("if (!pushConfigured())", m)
        i = m.index("function syncPushUI()")
        seg = m[i:i + 700]
        self.assertIn("백그라운드 푸시 · 서버 연결 준비됨", seg)
        self.assertIn("togWrap.hidden = true", seg)
        self.assertIn("testBtn.hidden = true", seg)

    def test_mobile_dark_lock_and_pc_hscroll_preserved(self):
        self.assertIn('<meta name="color-scheme" content="dark">', self.mobile)
        self.assertIn("color-scheme:dark;", self.mobile)
        self.assertNotIn("prefers-color-scheme: dark", self.mobile.split("</style>")[0])
        # v1.2.2 PC 가로 스크롤 도우미 유지
        for s in ("var HS_SEL = '.rail, .chiprow';", "function hsBindDrag(el){", "function hsBindWheel(el){"):
            self.assertIn(s, self.mobile, s)

    def test_sw_and_inline_scripts_parse(self):
        try:
            import esprima
        except ImportError:
            self.skipTest("esprima 미설치")
        esprima.parseScript(self.mobile_sw)
        esprima.parseScript(self.mobile_site_sw)
        scripts = re.findall(r"<script(?:\s[^>]*)?>(.*?)</script>", self.mobile, re.S)
        self.assertGreaterEqual(len(scripts), 2)
        for i, js in enumerate(scripts):
            try:
                esprima.parseScript(js)
            except Exception as e:  # noqa: BLE001
                self.fail("mobile-site/index.html script[%d] 문법 오류: %s" % (i, e))


if __name__ == "__main__":
    unittest.main(verbosity=2)
