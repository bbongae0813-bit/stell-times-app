/**
 * 스텔 타임즈 — Cloudflare Worker (실시간 라이브 조회 + Web Push 백그라운드 알림)
 * ============================================================================
 * 외부 npm 패키지 없이 Cloudflare Workers 내장 Web Crypto 만으로 동작합니다.
 * · Cloudflare 대시보드 → Worker → Edit code 에 이 파일 전체를 그대로 붙여 넣거나
 * · `wrangler deploy` 로 배포하면 됩니다.
 *
 * 라우트
 *   GET  /                     상태 확인  { ok, service: "stell-times-push", configured: { kv, vapid } }
 *   GET  /health               위와 같음
 *   GET  /api/live             16개 채널 치지직 live-status 를 병렬 조회 (20초 메모리 캐시)
 *                              → 모바일 /app/data/live.json 과 호환되는 형태 { live: { available, items }, ... }
 *   GET  /api/vapid-public-key VAPID 공개키 (브라우저 pushManager.subscribe 용)
 *   POST /api/subscribe        구독 저장 { subscription: { endpoint, keys }, members?: ["all"] }
 *   POST /api/unsubscribe      구독 삭제 { endpoint } (또는 { subscription: { endpoint } })
 *   POST /api/test-push        즉시 테스트 푸시 { subscription? , endpoint? , url? }
 *   (Cron) scheduled           2분마다 16개 채널을 조회해 KV last_live_state 와 비교,
 *                              새로 방송을 켠 멤버를 구독한 기기에 Web Push 발송
 *
 * 환경 변수 / 시크릿 (Worker Settings → Variables and Secrets)
 *   VAPID_PUBLIC_KEY   URL-safe Base64 (P-256 비압축 공개키, 65바이트, 0x04 로 시작)
 *   VAPID_PRIVATE_KEY  URL-safe Base64 (P-256 비공개 스칼라, 32바이트)  ← 절대 저장소에 커밋 금지!
 *   VAPID_SUBJECT      mailto:내메일@example.com  또는  https://내사이트
 *
 * KV 바인딩
 *   STELL_KV  : 구독(sub:<endpoint SHA-256>)과 last_live_state 저장
 */

const APP_ORIGIN = 'https://bbongae0813-bit.github.io';
const APP_PATH = '/stell-times-app/app/';
const APP_URL = APP_ORIGIN + APP_PATH;
const ICON_URL = APP_URL + 'icons/icon-192.png';

const CHZZK_API = 'https://api.chzzk.naver.com';
const CHZZK_HEADERS = {
  'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
  'Accept': 'application/json, text/plain, */*',
  'Accept-Language': 'ko-KR,ko;q=0.9',
  'Referer': 'https://chzzk.naver.com/'
};

const LIVE_CACHE_MS = 20000;      // 20초 메모리 캐시 (치지직 과도 호출 방지)
const HTTP_TIMEOUT_MS = 5000;     // 채널당 조회 제한 시간
const KV_SUB_PREFIX = 'sub:';
const KV_LAST_STATE = 'last_live_state';

/** 스텔라이브 16개 채널 — app.py / scripts/export_static_feed.py 의 channelId 와 정확히 같아야 합니다. */
const CHANNELS = [
  { key: 'yuni',     name: '아야츠노 유니',   short: '유니',   channelId: '45e71a76e949e16a34764deb962f9d9f' },
  { key: 'huya',     name: '사키하네 후야',   short: '후야',   channelId: '36ddb9bb4f17593b60f1b63cec86611d' },
  { key: 'hina',     name: '시라유키 히나',   short: '히나',   channelId: 'b044e3a3b9259246bc92e863e7d3f3b8' },
  { key: 'mashiro',  name: '네네코 마시로',   short: '마시로', channelId: '4515b179f86b67b4981e16190817c580' },
  { key: 'rize',     name: '아카네 리제',     short: '리제',   channelId: '4325b1d5bbc321fad3042306646e2e50' },
  { key: 'tabi',     name: '아라하시 타비',   short: '타비',   channelId: 'a6c4ddb09cdb160478996007bff35296' },
  { key: 'shibuki',  name: '텐코 시부키',     short: '시부키', channelId: '64d76089fba26b180d9c9e48a32600d9' },
  { key: 'rin',      name: '아오쿠모 린',     short: '린',     channelId: '516937b5f85cbf2249ce31b0ad046b0f' },
  { key: 'nana',     name: '하나코 나나',     short: '나나',   channelId: '4d812b586ff63f8a2946e64fa860bbf5' },
  { key: 'riko',     name: '유즈하 리코',     short: '리코',   channelId: '8fd39bb8de623317de90654718638b10' },
  { key: 'toa',      name: '시즈키 토아',     short: '토아',   channelId: '2299fad4bebb504b0978e1ec08b2f7d3' },
  { key: 'ran',      name: '코가네 랑',       short: '랑',     channelId: 'c657aa3592260a2b59669a72ec151936' },
  { key: 'hiyori',   name: '하나요 히요리',   short: '히요리', channelId: '49d2c3cf8f0b2843d934ec15e82bb54c' },
  { key: 'mary',     name: '토키노 메리',     short: '메리',   channelId: '792acf9ca28b42918710327e14b06b68' },
  { key: 'gangji',   name: '강지',            short: '강지',   channelId: 'b5ed5db484d04faf4d150aedd362f34b' },
  { key: 'stellive', name: '스텔라이브 공식', short: '공식',   channelId: '19756e03390de6b00dad0db88e0bb058' }
];

/* 이메일/사설 주소로의 요청(SSRF)을 막기 위해 알려진 Web Push 서비스 호스트만 허용한다. */
const PUSH_HOST_SUFFIXES = [
  'fcm.googleapis.com',
  'android.googleapis.com',
  'updates.push.services.mozilla.com',
  'push.services.mozilla.com',
  'push.apple.com',
  'notify.windows.com',
  'push.samsungosp.com'
];

/* ───────────────────────────── 공통 유틸 ───────────────────────────── */

function utf8(str) {
  return new TextEncoder().encode(String(str == null ? '' : str));
}

function concatBytes() {
  let len = 0;
  for (let i = 0; i < arguments.length; i++) len += arguments[i].length;
  const out = new Uint8Array(len);
  let off = 0;
  for (let i = 0; i < arguments.length; i++) { out.set(arguments[i], off); off += arguments[i].length; }
  return out;
}

function b64uEncode(bytes) {
  const u8 = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  let bin = '';
  for (let i = 0; i < u8.length; i++) bin += String.fromCharCode(u8[i]);
  return btoa(bin).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/g, '');
}

function b64uDecode(str) {
  const s = String(str || '').replace(/-/g, '+').replace(/_/g, '/').replace(/\s+/g, '');
  const pad = s.length % 4 ? '='.repeat(4 - (s.length % 4)) : '';
  const bin = atob(s + pad);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

async function sha256Hex(str) {
  const buf = await crypto.subtle.digest('SHA-256', utf8(str));
  const u8 = new Uint8Array(buf);
  let out = '';
  for (let i = 0; i < u8.length; i++) out += u8[i].toString(16).padStart(2, '0');
  return out;
}

async function hmacSha256(keyBytes, dataBytes) {
  const key = await crypto.subtle.importKey('raw', keyBytes, { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
  return new Uint8Array(await crypto.subtle.sign('HMAC', key, dataBytes));
}

/** 치지직 openDate("2027-01-02 15:07:47", 한국시간) → epoch ms */
function parseKstDate(s) {
  if (!s) return null;
  const m = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2}):(\d{2})/.exec(String(s));
  if (m) return Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4] - 9, +m[5], +m[6]);
  const t = Date.parse(String(s));
  return isFinite(t) ? t : null;
}

async function fetchWithTimeout(url, options, timeoutMs) {
  const ms = timeoutMs || HTTP_TIMEOUT_MS;
  if (typeof AbortController === 'function') {
    const ctrl = new AbortController();
    const timer = setTimeout(function () { try { ctrl.abort(); } catch (e) {} }, ms);
    try {
      return await fetch(url, Object.assign({}, options || {}, { signal: ctrl.signal }));
    } finally {
      clearTimeout(timer);
    }
  }
  return fetch(url, options || {});
}

/* ───────────────────────────── CORS · 응답 ───────────────────────────── */

function isAllowedOrigin(origin) {
  if (!origin) return false;
  if (origin === APP_ORIGIN) return true;
  return /^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/i.test(origin);
}

function corsHeaders(request) {
  const origin = (request && request.headers && request.headers.get('Origin')) || '';
  const h = {
    'Access-Control-Allow-Methods': 'GET,POST,OPTIONS',
    'Access-Control-Allow-Headers': 'Content-Type',
    'Access-Control-Max-Age': '86400',
    'Vary': 'Origin'
  };
  if (isAllowedOrigin(origin)) h['Access-Control-Allow-Origin'] = origin;
  return h;
}

function json(data, status, request) {
  const headers = Object.assign({
    'Content-Type': 'application/json; charset=utf-8',
    'Cache-Control': 'no-store',
    'X-Content-Type-Options': 'nosniff'
  }, request ? corsHeaders(request) : {});
  return new Response(JSON.stringify(data), { status: status || 200, headers: headers });
}

async function readJsonBody(request) {
  let text = '';
  try { text = await request.text(); } catch (e) { return null; }
  if (!text || text.length > 16384) return null;
  try {
    const o = JSON.parse(text);
    return (o && typeof o === 'object') ? o : null;
  } catch (e) { return null; }
}

/* ───────────────────────────── 치지직 라이브 조회 ───────────────────────────── */

let liveCache = { at: 0, data: null };   /* isolate 메모리 캐시 (20초) */
let liveInflight = null;                  /* 동시 요청 합치기 */

function chzzkLiveUrl(channelId) {
  return 'https://chzzk.naver.com/live/' + channelId;
}

async function fetchChannelLive(ch, prevItem) {
  const url = CHZZK_API + '/polling/v2/channels/' + ch.channelId + '/live-status';
  try {
    const r = await fetchWithTimeout(url, { headers: CHZZK_HEADERS }, HTTP_TIMEOUT_MS);
    if (!r.ok) throw new Error('http ' + r.status);
    const j = await r.json();
    const c = j && j.content;
    if (!c || typeof c !== 'object') throw new Error('empty live-status');
    if (c.status === 'OPEN') {
      const viewers = Number(c.concurrentUserCount || 0) || 0;
      const item = {
        key: ch.key,
        live: true,
        title: String(c.liveTitle || '').trim().slice(0, 150),
        category: String(c.liveCategoryValue || c.liveCategory || '').trim().slice(0, 40),
        viewers: viewers,
        opened_at: parseKstDate(c.openDate),
        url: chzzkLiveUrl(ch.channelId),
        channel_id: ch.channelId,
        live_id: '',
        live_thumbnail_url: null,
        concurrent_count: viewers,
        tags: Array.isArray(c.tags) ? c.tags.slice(0, 5).map(function (t) { return String(t).slice(0, 20); }) : []
      };
      return { ok: true, item: item };
    }
    return { ok: true, item: { key: ch.key, live: false } };
  } catch (e) {
    return { ok: false, error: String((e && e.message) || e), item: prevItem || null };
  }
}

async function collectLive() {
  const now = Date.now();
  const prevItems = {};
  if (liveCache.data && liveCache.data.live && Array.isArray(liveCache.data.live.items)) {
    liveCache.data.live.items.forEach(function (it) { if (it && it.key) prevItems[it.key] = it; });
  }
  const results = await Promise.allSettled(CHANNELS.map(function (ch) {
    return fetchChannelLive(ch, prevItems[ch.key] || null);
  }));

  const items = [];
  const sources = {};
  const failedKeys = [];
  let okCount = 0;
  results.forEach(function (res, i) {
    const ch = CHANNELS[i];
    if (res.status === 'fulfilled' && res.value && res.value.ok) {
      okCount++;
      items.push(res.value.item);
      sources[ch.key] = { ok: true };
    } else {
      failedKeys.push(ch.key);
      const prev = prevItems[ch.key];
      /* 일시 실패한 채널은 직전에 알던 상태를 그대로 유지한다(거짓 종료·중복 알림 방지). */
      items.push(prev ? Object.assign({}, prev) : { key: ch.key, live: false });
      const err = (res.status === 'fulfilled' && res.value && res.value.error) || (res.reason && res.reason.message) || 'failed';
      sources[ch.key] = { ok: false, error: String(err) };
    }
  });

  if (okCount === 0) return { ok: false, error: 'chzzk_unreachable', failedKeys: failedKeys, sources: sources };

  const state = {};
  items.forEach(function (it) { if (it.live) state[it.key] = String(it.opened_at || it.live_id || '1'); });

  const doc = {
    version: '1.2.2',
    static_mode: false,
    realtime: true,
    generated_at: new Date(now).toISOString(),
    fetched_at: now,
    live_checked_at: now,
    live: { available: true, items: items },
    feed_stale: false,
    sources: { live: { state: 'live', at: now, error: null }, channels: sources }
  };
  return { ok: true, doc: doc, state: state, at: now, failedKeys: failedKeys, partial: failedKeys.length > 0 };
}

async function getLiveDoc(force) {
  const now = Date.now();
  if (!force && liveCache.data && (now - liveCache.at) < LIVE_CACHE_MS) {
    return { ok: true, doc: liveCache.data, cached: true };
  }
  if (!force && liveInflight) return liveInflight;
  const p = collectLive().then(function (res) {
    if (res.ok) liveCache = { at: Date.now(), data: res.doc };
    liveInflight = null;
    return res;
  }).catch(function (err) {
    liveInflight = null;
    return { ok: false, error: String((err && err.message) || err) };
  });
  liveInflight = p;
  return p;
}

/* ───────────────────────────── Web Push 암호화 (RFC 8291 / 8188) ───────────────────────────── */

function vapidConfigured(env) {
  return !!(env && env.VAPID_PUBLIC_KEY && env.VAPID_PRIVATE_KEY);
}

/** VAPID ES256 JWT (RFC 8292). Web Crypto 의 ECDSA 서명은 그대로 r||s 64바이트(JWS 형식)다. */
async function makeVapidJwt(audience, env) {
  const pub = b64uDecode(env.VAPID_PUBLIC_KEY);   /* 65바이트: 0x04 || X(32) || Y(32) */
  const d = b64uDecode(env.VAPID_PRIVATE_KEY);    /* 32바이트 비공개 스칼라 */
  if (pub.length !== 65 || pub[0] !== 0x04) throw new Error('invalid VAPID_PUBLIC_KEY');
  if (d.length !== 32) throw new Error('invalid VAPID_PRIVATE_KEY');
  const key = await crypto.subtle.importKey('jwk', {
    kty: 'EC',
    crv: 'P-256',
    x: b64uEncode(pub.slice(1, 33)),
    y: b64uEncode(pub.slice(33, 65)),
    d: b64uEncode(d),
    ext: true
  }, { name: 'ECDSA', namedCurve: 'P-256' }, false, ['sign']);
  const header = b64uEncode(utf8(JSON.stringify({ typ: 'JWT', alg: 'ES256' })));
  const payload = b64uEncode(utf8(JSON.stringify({
    aud: audience,
    exp: Math.floor(Date.now() / 1000) + 12 * 3600,
    sub: String(env.VAPID_SUBJECT || 'mailto:stell-times@example.com')
  })));
  const input = header + '.' + payload;
  const sig = new Uint8Array(await crypto.subtle.sign({ name: 'ECDSA', hash: 'SHA-256' }, key, utf8(input)));
  return input + '.' + b64uEncode(sig);
}

/** aes128gcm 본문 암호화 (RFC 8291 §3 + RFC 8188 §2.1). */
async function encryptPayload(payloadStr, p256dhB64, authB64) {
  const uaPublic = b64uDecode(p256dhB64);   /* 구독자의 P-256 공개키 65바이트 */
  const authSecret = b64uDecode(authB64);   /* 구독자의 auth secret 16바이트 */
  if (uaPublic.length !== 65 || uaPublic[0] !== 0x04) throw new Error('invalid p256dh');
  if (authSecret.length < 16) throw new Error('invalid auth');

  /* 임시(ephemeral) P-256 키쌍 */
  const eph = await crypto.subtle.generateKey({ name: 'ECDH', namedCurve: 'P-256' }, true, ['deriveBits']);
  const asPublic = new Uint8Array(await crypto.subtle.exportKey('raw', eph.publicKey));
  const uaKey = await crypto.subtle.importKey('raw', uaPublic, { name: 'ECDH', namedCurve: 'P-256' }, false, []);
  const ecdhSecret = new Uint8Array(await crypto.subtle.deriveBits({ name: 'ECDH', public: uaKey }, eph.privateKey, 256));

  /* RFC 8291 키 유도: PRK_key = HMAC(auth_secret, ecdh) → IKM = HMAC(PRK_key, key_info || 0x01) */
  const prkKey = await hmacSha256(authSecret, ecdhSecret);
  const keyInfo = concatBytes(utf8('WebPush: info'), new Uint8Array([0]), uaPublic, asPublic);
  const ikm = await hmacSha256(prkKey, concatBytes(keyInfo, new Uint8Array([1])));

  /* RFC 8188: PRK = HMAC(salt, IKM) → CEK(16) · NONCE(12) */
  const salt = crypto.getRandomValues(new Uint8Array(16));
  const prk = await hmacSha256(salt, ikm);
  const cek = (await hmacSha256(prk, concatBytes(utf8('Content-Encoding: aes128gcm'), new Uint8Array([0, 1])))).slice(0, 16);
  const nonce = (await hmacSha256(prk, concatBytes(utf8('Content-Encoding: nonce'), new Uint8Array([0, 1])))).slice(0, 12);

  const aesKey = await crypto.subtle.importKey('raw', cek, { name: 'AES-GCM' }, false, ['encrypt']);
  /* 단일 레코드: 본문 + 마지막 레코드 표시 0x02 (패딩 없음) */
  const plaintext = concatBytes(utf8(payloadStr), new Uint8Array([2]));
  const ciphertext = new Uint8Array(await crypto.subtle.encrypt({ name: 'AES-GCM', iv: nonce, tagLength: 128 }, aesKey, plaintext));

  /* 헤더: salt(16) || rs(4, big-endian 4096) || idlen(1=65) || keyid(as_public 65) || ciphertext */
  const rs = new Uint8Array(4);
  new DataView(rs.buffer).setUint32(0, 4096, false);
  return concatBytes(salt, rs, new Uint8Array([asPublic.length]), asPublic, ciphertext);
}

async function sendWebPush(subscription, payload, env) {
  const endpoint = subscription.endpoint;
  const u = new URL(endpoint);
  const jwt = await makeVapidJwt(u.origin, env);
  const body = await encryptPayload(JSON.stringify(payload), subscription.keys.p256dh, subscription.keys.auth);
  const headers = {
    'TTL': '86400',
    'Content-Encoding': 'aes128gcm',
    'Content-Type': 'application/octet-stream',
    'Authorization': 'vapid t=' + jwt + ', k=' + String(env.VAPID_PUBLIC_KEY || '').trim(),
    'Urgency': 'high'
  };
  return fetch(endpoint, { method: 'POST', headers: headers, body: body });
}

/* ───────────────────────────── 구독 저장소 (KV) ───────────────────────────── */

function isAllowedPushHost(hostname) {
  const host = String(hostname || '').toLowerCase();
  for (let i = 0; i < PUSH_HOST_SUFFIXES.length; i++) {
    const s = PUSH_HOST_SUFFIXES[i];
    if (host === s || host.endsWith('.' + s)) return true;
  }
  return false;
}

function normalizeSubscription(input) {
  const sub = (input && input.subscription && typeof input.subscription === 'object') ? input.subscription : input;
  if (!sub || typeof sub !== 'object') return { error: 'invalid_subscription' };
  const endpoint = String(sub.endpoint || '').trim();
  if (!endpoint || endpoint.length > 2048) return { error: 'invalid_endpoint' };
  let u;
  try { u = new URL(endpoint); } catch (e) { return { error: 'invalid_endpoint' }; }
  if (u.protocol !== 'https:' || !isAllowedPushHost(u.hostname)) return { error: 'invalid_endpoint' };
  const keys = (sub.keys && typeof sub.keys === 'object') ? sub.keys : {};
  const p256dh = String(keys.p256dh || '').trim();
  const auth = String(keys.auth || '').trim();
  if (!p256dh || !auth) return { error: 'invalid_keys' };
  let pub, a;
  try { pub = b64uDecode(p256dh); a = b64uDecode(auth); } catch (e) { return { error: 'invalid_keys' }; }
  if (pub.length !== 65 || pub[0] !== 0x04 || a.length < 16 || a.length > 32) return { error: 'invalid_keys' };
  return { subscription: { endpoint: endpoint, keys: { p256dh: p256dh, auth: auth } } };
}

function normalizeMembers(v) {
  let arr = Array.isArray(v) ? v : (typeof v === 'string' ? v.split(',') : []);
  const out = [];
  for (let i = 0; i < arr.length; i++) {
    const s = String(arr[i] || '').trim().toLowerCase();
    if (!s) continue;
    if (s === 'all') return ['all'];
    if (/^[a-z0-9_-]{1,24}$/.test(s) && out.indexOf(s) < 0) out.push(s);
    if (out.length >= 24) break;
  }
  return out.length ? out : ['all'];
}

async function listSubscriptions(env) {
  const out = [];
  if (!env || !env.STELL_KV) return out;
  let cursor;
  do {
    const opts = { prefix: KV_SUB_PREFIX };
    if (cursor) opts.cursor = cursor;
    const page = await env.STELL_KV.list(opts);
    const keys = (page && page.keys) || [];
    for (let i = 0; i < keys.length; i++) {
      const raw = await env.STELL_KV.get(keys[i].name);
      if (!raw) continue;
      try {
        const o = JSON.parse(raw);
        if (o && o.endpoint && o.keys) { o._key = keys[i].name; out.push(o); }
      } catch (e) {}
    }
    cursor = (page && !page.list_complete) ? page.cursor : null;
  } while (cursor);
  return out;
}

function subMatches(sub, key) {
  const members = Array.isArray(sub.members) ? sub.members : ['all'];
  return members.indexOf('all') >= 0 || members.indexOf(key) >= 0;
}

/* ───────────────────────────── 푸시 문구 ───────────────────────────── */

function livePushPayload(it) {
  let ch = null;
  for (let i = 0; i < CHANNELS.length; i++) { if (CHANNELS[i].key === it.key) { ch = CHANNELS[i]; break; } }
  const name = ch ? ch.name : it.key;
  const title = String(it.title || '').trim();
  const cat = String(it.category || '').trim();
  const body = title ? (title + (cat ? ' · ' + cat : '')) : '지금 치지직에서 방송 중이에요!';
  return {
    title: '🔴 ' + name + ' 생방송 시작',
    body: body.slice(0, 160),
    url: ch ? chzzkLiveUrl(ch.channelId) : (it.url || APP_URL),
    tag: 'stell-live-' + it.key,
    icon: ICON_URL,
    badge: ICON_URL,
    tab: 'live',
    vibrate: [120, 60, 120]
  };
}

function safePushUrl(u) {
  const s = String(u || '').trim();
  if (!s || s.length > 1024) return '';
  try {
    const x = new URL(s);
    if (x.protocol !== 'https:') return '';
    return x.href;
  } catch (e) { return ''; }
}

/* ───────────────────────────── API 핸들러 ───────────────────────────── */

async function handleLive(request) {
  const res = await getLiveDoc(false);
  if (!res.ok) return json({ ok: false, error: res.error || 'live_unavailable' }, 502, request);
  return json(res.doc, 200, request);
}

async function handleVapidPublicKey(request, env) {
  return json({ ok: true, publicKey: String(env.VAPID_PUBLIC_KEY || '') }, 200, request);
}

async function handleSubscribe(request, env) {
  const body = await readJsonBody(request);
  if (!body) return json({ ok: false, error: 'invalid_json' }, 400, request);
  const norm = normalizeSubscription(body);
  if (norm.error) return json({ ok: false, error: norm.error }, 400, request);
  if (!env.STELL_KV) return json({ ok: false, error: 'kv_not_configured' }, 503, request);

  const sub = norm.subscription;
  const key = KV_SUB_PREFIX + await sha256Hex(sub.endpoint);
  let prev = null;
  try {
    const raw = await env.STELL_KV.get(key);
    if (raw) prev = JSON.parse(raw);
  } catch (e) { prev = null; }
  const members = normalizeMembers(body.members);
  const now = Date.now();
  const rec = {
    endpoint: sub.endpoint,
    keys: sub.keys,
    members: members,
    created_at: (prev && prev.created_at) || now,
    updated_at: now
  };
  await env.STELL_KV.put(key, JSON.stringify(rec));
  return json({ ok: true, id: key.slice(KV_SUB_PREFIX.length), members: members }, 200, request);
}

async function handleUnsubscribe(request, env) {
  const body = await readJsonBody(request);
  if (!body) return json({ ok: false, error: 'invalid_json' }, 400, request);
  const endpoint = String(body.endpoint || (body.subscription && body.subscription.endpoint) || '').trim();
  if (!endpoint) return json({ ok: false, error: 'invalid_endpoint' }, 400, request);
  if (!env.STELL_KV) return json({ ok: false, error: 'kv_not_configured' }, 503, request);
  const key = KV_SUB_PREFIX + await sha256Hex(endpoint);
  let had = null;
  try { had = await env.STELL_KV.get(key); } catch (e) { had = null; }
  if (had) await env.STELL_KV.delete(key);
  return json({ ok: true, removed: !!had }, 200, request);
}

async function handleTestPush(request, env) {
  const body = (await readJsonBody(request)) || {};
  if (!vapidConfigured(env)) return json({ ok: false, error: 'vapid_not_configured' }, 503, request);

  let sub = null;
  let storedKey = null;
  if (body.subscription) {
    const norm = normalizeSubscription(body.subscription);
    if (norm.error) return json({ ok: false, error: norm.error }, 400, request);
    sub = norm.subscription;
  } else {
    const ep = String(body.endpoint || '').trim();
    if (!ep) return json({ ok: false, error: 'subscription_or_endpoint_required' }, 400, request);
    if (!env.STELL_KV) return json({ ok: false, error: 'kv_not_configured' }, 503, request);
    storedKey = KV_SUB_PREFIX + await sha256Hex(ep);
    const raw = await env.STELL_KV.get(storedKey);
    if (!raw) return json({ ok: false, error: 'not_subscribed' }, 404, request);
    try { sub = JSON.parse(raw); } catch (e) { sub = null; }
    if (!sub || !sub.endpoint || !sub.keys) return json({ ok: false, error: 'not_subscribed' }, 404, request);
  }

  const payload = {
    title: '스텔 타임즈 테스트 알림',
    body: '화면을 꺼 둔 상태에서도 이 알림이 도착해요! 🔔',
    url: safePushUrl(body.url) || APP_URL,
    tag: 'stell-test',
    icon: ICON_URL,
    badge: ICON_URL,
    tab: 'live',
    vibrate: [120, 60, 120]
  };
  try {
    const res = await sendWebPush(sub, payload, env);
    if (res.status === 404 || res.status === 410) {
      if (storedKey && env.STELL_KV) { try { await env.STELL_KV.delete(storedKey); } catch (e) {} }
      return json({ ok: false, error: 'subscription_gone', status: res.status }, 410, request);
    }
    if (!res.ok) return json({ ok: false, error: 'push_rejected', status: res.status }, 502, request);
    return json({ ok: true, sent: true, status: res.status }, 200, request);
  } catch (e) {
    return json({ ok: false, error: 'push_failed', detail: String((e && e.message) || e) }, 502, request);
  }
}

async function handleFetch(request, env) {
  const url = new URL(request.url);
  const path = url.pathname.replace(/\/+$/, '') || '/';

  if (request.method === 'OPTIONS') {
    return new Response(null, { status: 204, headers: corsHeaders(request) });
  }
  if (request.method === 'GET' && (path === '/' || path === '/health')) {
    return json({
      ok: true,
      service: 'stell-times-push',
      configured: { kv: !!(env && env.STELL_KV), vapid: vapidConfigured(env || {}) },
      channels: CHANNELS.length,
      cache_seconds: Math.round(LIVE_CACHE_MS / 1000),
      now: new Date().toISOString()
    }, 200, request);
  }
  if (request.method === 'GET' && path === '/api/live') return handleLive(request);
  if (request.method === 'GET' && path === '/api/vapid-public-key') return handleVapidPublicKey(request, env || {});
  if (request.method === 'POST' && path === '/api/subscribe') return handleSubscribe(request, env || {});
  if (request.method === 'POST' && path === '/api/unsubscribe') return handleUnsubscribe(request, env || {});
  if (request.method === 'POST' && path === '/api/test-push') return handleTestPush(request, env || {});
  return json({ ok: false, error: 'not_found' }, 404, request);
}

/* ───────────────────────────── Cron Trigger (2분마다) ───────────────────────────── */

async function runScheduled(env) {
  if (!env || !env.STELL_KV) { console.log('[stell-push] STELL_KV 가 연결되지 않아 건너뜁니다.'); return; }
  const res = await collectLive();
  if (!res.ok) { console.log('[stell-push] 치지직 조회 실패:', res.error); return; }
  const now = res.at || Date.now();

  let prev = null;
  try {
    const raw = await env.STELL_KV.get(KV_LAST_STATE);
    if (raw) prev = JSON.parse(raw);
  } catch (e) { prev = null; }

  /* 실패한 채널은 직전 KV 상태를 그대로 인정한다(일시 오류로 인한 중복 알림 방지). */
  const state = Object.assign({}, res.state);
  if (prev && prev.live && typeof prev.live === 'object') {
    for (let i = 0; i < res.failedKeys.length; i++) {
      const k = res.failedKeys[i];
      if (prev.live[k] != null) state[k] = prev.live[k];
    }
  }

  if (prev && prev.live && typeof prev.live === 'object') {
    const newly = [];
    const failed = res.failedKeys || [];
    res.doc.live.items.forEach(function (it) {
      if (!it || !it.live || !it.key) return;
      if (failed.indexOf(it.key) >= 0) return;   /* 이번에 조회 실패한 채널은 판단 보류 */
      const stamp = String(it.opened_at || it.live_id || '1');
      if (prev.live[it.key] === stamp) return;
      newly.push(it);
    });
    if (newly.length && vapidConfigured(env)) {
      const subs = await listSubscriptions(env);
      for (let i = 0; i < newly.length; i++) {
        const it = newly[i];
        const payload = livePushPayload(it);
        for (let j = 0; j < subs.length; j++) {
          const sub = subs[j];
          if (!subMatches(sub, it.key)) continue;
          try {
            const r = await sendWebPush(sub, payload, env);
            if (r.status === 404 || r.status === 410) {
              await env.STELL_KV.delete(sub._key);   /* 만료된 구독은 자동 삭제 */
            }
          } catch (e) {
            console.log('[stell-push] 전송 실패', it.key, String((e && e.message) || e));
          }
        }
      }
      console.log('[stell-push] 새 생방송 알림:', newly.map(function (x) { return x.key; }).join(','));
    }
  } else {
    console.log('[stell-push] 첫 실행 — 현재 방송 상태를 기준선으로 저장합니다.');
  }

  await env.STELL_KV.put(KV_LAST_STATE, JSON.stringify({ at: now, live: state }));
}

export default {
  async fetch(request, env, ctx) {
    try {
      return await handleFetch(request, env || {});
    } catch (e) {
      console.log('[stell-push] unhandled error:', String((e && e.stack) || e));
      return json({ ok: false, error: 'internal_error' }, 500, request);
    }
  },
  async scheduled(event, env, ctx) {
    await runScheduled(env || {});
  }
};
