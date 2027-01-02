/* 스텔 타임즈 — Cloudflare Worker(worker.js) 검증용 Node 하네스 (테스트 전용)
 * tests/test_worker_push.py 가 임시 폴더에 worker.mjs 로 복사해 실행하고,
 * 결과 JSON 을 받아 Python(cryptography)으로 Web Push 암호화·VAPID JWT 를 복호·검증한다.
 * 외부 네트워크는 쓰지 않는다 — 치지직 API 와 푸시 서비스 fetch 를 모두 가로챈다.
 */
import workerMod from './worker.mjs';

const worker = (workerMod && workerMod.default) ? workerMod.default : workerMod;

/* Worker 안의 console.log 가 결과 JSON 을 더럽히지 않게 모아 둔다. */
const logs = [];
console.log = (...a) => { logs.push(a.map(String).join(' ')); };
console.error = (...a) => { logs.push('ERR ' + a.map(String).join(' ')); };

const kv = new MockKV();
const env = {
  VAPID_PUBLIC_KEY: process.env.VAPID_PUBLIC_KEY,
  VAPID_PRIVATE_KEY: process.env.VAPID_PRIVATE_KEY,
  VAPID_SUBJECT: process.env.VAPID_SUBJECT,
  STELL_KV: kv
};
const envNoKV = { VAPID_PUBLIC_KEY: env.VAPID_PUBLIC_KEY, VAPID_PRIVATE_KEY: env.VAPID_PRIVATE_KEY, VAPID_SUBJECT: env.VAPID_SUBJECT };

const BASE = 'https://stell-times-push.test.workers.dev';
const APP_ORIGIN = 'https://bbongae0813-bit.github.io';

function MockKV() {
  this.map = new Map();
}
MockKV.prototype.get = async function (k) { return this.map.has(k) ? this.map.get(k) : null; };
MockKV.prototype.put = async function (k, v) { this.map.set(k, String(v)); };
MockKV.prototype.delete = async function (k) { this.map.delete(k); };
MockKV.prototype.list = async function (opts) {
  const prefix = (opts && opts.prefix) || '';
  const names = Array.from(this.map.keys()).filter((k) => k.startsWith(prefix)).sort();
  return { keys: names.map((name) => ({ name })), list_complete: true, cursor: null };
};

function b64u(bytes) {
  return Buffer.from(bytes).toString('base64').replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/g, '');
}
function b64uDecode(s) {
  return new Uint8Array(Buffer.from(String(s).replace(/-/g, '+').replace(/_/g, '/'), 'base64'));
}

/* ── 가짜 치지직 · 푸시 서비스 ─────────────────────────────────────────── */
const channelKeyByCid = {};
{
  const src = Buffer.from(await (await import('node:fs/promises')).readFile(new URL('./worker.mjs', import.meta.url))).toString('utf8');
  const re = /\{\s*key:\s*'([^']+)'[^}]*channelId:\s*'([0-9a-f]{32})'/g;
  let m;
  while ((m = re.exec(src))) channelKeyByCid[m[2]] = m[1];
}

const DEFAULT_CLOSE = {
  status: 'CLOSE', liveTitle: '지난 방송', concurrentUserCount: 1234,
  openDate: '2027-01-01 17:33:24', tags: ['스텔라이브'], liveCategoryValue: '토크'
};
let chzzkState = {};        /* key → 응답 content 객체 또는 'FAIL' */
let chzzkHits = 0;
const pushBehavior = {};    /* endpoint → HTTP status */
const pushCaptures = [];
const realFetch = globalThis.fetch;

globalThis.fetch = async (input, init = {}) => {
  const url = typeof input === 'string' ? input : (input && input.url) || String(input);
  if (url.indexOf('api.chzzk.naver.com') >= 0) {
    chzzkHits++;
    const m = /channels\/([0-9a-f]{32})\/live-status/.exec(url);
    const cid = m ? m[1] : '';
    const key = channelKeyByCid[cid];
    const st = chzzkState[key];
    if (st === 'FAIL') return new Response('upstream error', { status: 500 });
    const content = st || DEFAULT_CLOSE;
    return new Response(JSON.stringify({ code: 200, message: null, content }), { status: 200, headers: { 'Content-Type': 'application/json' } });
  }
  if (/^https:\/\//.test(url)) {
    /* 푸시 서비스로 나가는 POST 를 그대로 기록 */
    const headers = {};
    new Headers(init.headers || {}).forEach((v, k) => { headers[k.toLowerCase()] = v; });
    let bodyB64 = '';
    if (init.body) {
      const bytes = (init.body instanceof Uint8Array) ? init.body : new Uint8Array(init.body);
      bodyB64 = Buffer.from(bytes).toString('base64');
    }
    const status = Object.prototype.hasOwnProperty.call(pushBehavior, url) ? pushBehavior[url] : 201;
    pushCaptures.push({ url, method: init.method || 'GET', headers, body_b64: bodyB64, status });
    return new Response(null, { status });
  }
  return realFetch(input, init);
};

/* ── 요청 도우미 ───────────────────────────────────────────────────────── */
async function call(path, opts = {}) {
  const headers = Object.assign({ Origin: opts.origin === undefined ? APP_ORIGIN : opts.origin }, opts.headers || {});
  if (opts.json !== undefined) headers['Content-Type'] = 'application/json';
  const request = new Request(BASE + path, {
    method: opts.method || (opts.json !== undefined ? 'POST' : 'GET'),
    headers,
    body: opts.json !== undefined ? JSON.stringify(opts.json) : undefined
  });
  const res = await worker.fetch(request, opts.env || env, { waitUntil() {}, passThroughOnException() {} });
  const text = await res.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch (e) {}
  return { status: res.status, headers: Object.fromEntries(res.headers), data, text };
}

async function callScheduled() {
  await worker.scheduled({ cron: '*/2 * * * *', scheduledTime: Date.now() }, env, { waitUntil() {} });
}

function kvDump() {
  const out = {};
  for (const [k, v] of kv.map.entries()) out[k] = v;
  return out;
}

async function makeSub(endpoint) {
  const kp = await crypto.subtle.generateKey({ name: 'ECDH', namedCurve: 'P-256' }, true, ['deriveBits']);
  const pub = new Uint8Array(await crypto.subtle.exportKey('raw', kp.publicKey));
  const jwk = await crypto.subtle.exportKey('jwk', kp.privateKey);
  const auth = crypto.getRandomValues(new Uint8Array(16));
  return {
    endpoint,
    keys: { p256dh: b64u(pub), auth: b64u(auth) },
    jwk: { d: jwk.d, x: jwk.x, y: jwk.y }
  };
}

const out = { logs, captures: pushCaptures, results: {} };
const R = out.results;

/* ── 1) health ─────────────────────────────────────────────────────────── */
R.healthRoot = await call('/', { method: 'GET' });
R.health = await call('/health', { method: 'GET' });
R.healthEvil = await call('/health', { method: 'GET', origin: 'https://evil.example' });

/* ── 2) VAPID 공개키 ───────────────────────────────────────────────────── */
R.vapid = await call('/api/vapid-public-key');

/* ── 3) CORS ───────────────────────────────────────────────────────────── */
R.corsApp = await call('/api/subscribe', { method: 'OPTIONS', origin: APP_ORIGIN });
R.corsLocal = await call('/api/subscribe', { method: 'OPTIONS', origin: 'http://localhost:5173' });
R.corsLoop = await call('/api/subscribe', { method: 'OPTIONS', origin: 'http://127.0.0.1:8000' });
R.corsEvil = await call('/api/subscribe', { method: 'OPTIONS', origin: 'https://evil.example' });

/* ── 4) /api/live — 방송 3명 켜진 상태 ───────────────────────────────────── */
chzzkState = {
  hina: { status: 'OPEN', liveTitle: '기습방송하기그리고기습으로꺼버리고', concurrentUserCount: 4885, openDate: '2027-01-02 15:07:47', tags: ['스텔라이브', '버튜버', '2기생', '히나', '노래'], liveCategoryValue: 'talk' },
  toa: { status: 'OPEN', liveTitle: '새해다 ! ! ', concurrentUserCount: 321, openDate: '2027-01-02 00:05:10', tags: ['스텔라이브'], liveCategoryValue: '게임' },
  gangji: { status: 'OPEN', liveTitle: '🌟( ܸ ⩌⩊⩌ ܸ )🌟', concurrentUserCount: 12345, openDate: '2027-01-01 23:59:59', tags: [], liveCategoryValue: '토크' }
};
R.live1 = await call('/api/live');
R.chzzkHitsAfterLive1 = chzzkHits;
R.live2 = await call('/api/live');            /* 20초 캐시 — 치지직을 다시 부르지 않아야 한다 */
R.chzzkHitsAfterLive2 = chzzkHits;

/* ── 5) 캐시 만료 후 일부 채널 실패 → 직전 상태 유지 ─────────────────────── */
const realNow = Date.now.bind(Date);
Date.now = () => realNow() + 25000;
chzzkState.gangji = 'FAIL';
R.livePartial = await call('/api/live');
Date.now = realNow;

/* ── 6) 구독 등록 ───────────────────────────────────────────────────────── */
const subA = await makeSub('https://fcm.googleapis.com/fcm/send/test-sub-a');
const subB = await makeSub('https://fcm.googleapis.com/fcm/send/test-sub-b');
const subC = await makeSub('https://fcm.googleapis.com/fcm/send/test-sub-c');
out.subs = {
  A: { endpoint: subA.endpoint, keys: subA.keys, jwk: subA.jwk },
  B: { endpoint: subB.endpoint, keys: subB.keys, jwk: subB.jwk },
  C: { endpoint: subC.endpoint, keys: subC.keys, jwk: subC.jwk }
};
R.subscribeA = await call('/api/subscribe', { json: { subscription: { endpoint: subA.endpoint, keys: subA.keys }, members: ['all'] } });
R.subscribeB = await call('/api/subscribe', { json: { subscription: { endpoint: subB.endpoint, keys: subB.keys }, members: ['hina'] } });
R.subscribeC = await call('/api/subscribe', { json: { subscription: { endpoint: subC.endpoint, keys: subC.keys }, members: ['yuni'] } });
R.subscribeBadHost = await call('/api/subscribe', { json: { subscription: { endpoint: 'https://evil.example/x', keys: subA.keys } } });
R.subscribeBadKeys = await call('/api/subscribe', { json: { subscription: { endpoint: subA.endpoint, keys: { p256dh: 'abc', auth: 'abc' } } } });
R.subscribeNoKV = await call('/api/subscribe', { json: { subscription: { endpoint: subA.endpoint, keys: subA.keys } }, env: envNoKV });
R.kvAfterSubscribe = kvDump();

/* ── 7) 테스트 푸시 (요청에 담긴 구독 / 저장된 endpoint) ─────────────────── */
R.testPushBody = await call('/api/test-push', { json: { subscription: { endpoint: subA.endpoint, keys: subA.keys }, url: 'https://bbongae0813-bit.github.io/stell-times-app/app/' } });
R.testPushStored = await call('/api/test-push', { json: { endpoint: subB.endpoint } });
pushBehavior[subA.endpoint] = 410;
R.testPush410 = await call('/api/test-push', { json: { subscription: { endpoint: subA.endpoint, keys: subA.keys } } });
delete pushBehavior[subA.endpoint];

/* ── 8) Cron 기준선 (첫 실행 — 알림 없이 상태만 저장) ─────────────────────── */
const capBeforeBaseline = pushCaptures.length;
await callScheduled();
R.baseline = { pushes: pushCaptures.length - capBeforeBaseline, kv: kvDump() };

/* ── 9) Cron 새 생방송 감지 — yuni · mary 새로 켜짐, toa 종료 ─────────────── */
chzzkState.yuni = { status: 'OPEN', liveTitle: '2027 첫 공포겜 ,,,', concurrentUserCount: 4810, openDate: '2027-01-02 15:20:00', tags: ['스텔라이브', '유니'], liveCategoryValue: 'talk' };
chzzkState.mary = { status: 'OPEN', liveTitle: '새해 첫 날 뭐 먹징?! 월드컵!', concurrentUserCount: 777, openDate: '2027-01-02 15:21:00', tags: ['스텔라이브'], liveCategoryValue: 'talk' };
delete chzzkState.toa;
const capBeforeNew = pushCaptures.length;
await callScheduled();
R.scheduledNew = { start: capBeforeNew, end: pushCaptures.length, pushes: pushCaptures.length - capBeforeNew, kv: kvDump() };

/* 같은 상태로 한 번 더 → 중복 알림이 없어야 한다 */
const capBeforeRepeat = pushCaptures.length;
await callScheduled();
R.scheduledRepeat = { pushes: pushCaptures.length - capBeforeRepeat };

/* 410 Gone 구독 자동 삭제: rin 새로 켜짐 + A 푸시 서비스가 410 */
chzzkState.rin = { status: 'OPEN', liveTitle: '옵치 골드 가즈아', concurrentUserCount: 55, openDate: '2027-01-02 15:22:00', tags: [], liveCategoryValue: '게임' };
pushBehavior[subA.endpoint] = 410;
const capBeforeGone = pushCaptures.length;
await callScheduled();
delete pushBehavior[subA.endpoint];
R.scheduledGone = { start: capBeforeGone, end: pushCaptures.length, pushes: pushCaptures.length - capBeforeGone, kv: kvDump() };

/* ── 10) 구독 해지 ──────────────────────────────────────────────────────── */
R.unsubscribeC = await call('/api/unsubscribe', { json: { endpoint: subC.endpoint } });
R.unsubscribeCAgain = await call('/api/unsubscribe', { json: { endpoint: subC.endpoint } });
R.kvAfterUnsubscribe = kvDump();

/* ── 11) 저장된 endpoint 가 사라진 뒤 test-push → 404 ───────────────────── */
R.testPushAfterDelete = await call('/api/test-push', { json: { endpoint: subA.endpoint } });

/* ── 12) 16개 채널 모두 실패 → 502 ──────────────────────────────────────── */
for (const k of Object.keys(channelKeyByCid).map((cid) => channelKeyByCid[cid])) chzzkState[k] = 'FAIL';
Date.now = () => realNow() + 60000;
R.liveAllFail = await call('/api/live');
Date.now = realNow;

/* ── 13) 잘못된 경로 · 메서드 ───────────────────────────────────────────── */
R.notFound = await call('/api/nope');
R.subscribeGet = await call('/api/subscribe', { method: 'GET' });

out.channelCountInHarness = Object.keys(channelKeyByCid).length;
out.finalChzzkHits = chzzkHits;
process.stdout.write(JSON.stringify(out));
