/* 스텔 타임즈 모바일(정적 GitHub Pages) 서비스 워커 — 캐시 stell-times-mobile-v5
   - 앱 껍데기(HTML · manifest · 아이콘)만 캐시한다.
   - ./data/*.json (load · live · clips-*) 은 항상 네트워크 우선: GitHub Pages 가 10분마다 새로 올린
     최신 JSON 을 받고, 오프라인일 때만 마지막으로 받아 둔 사본을 보여 준다.
   - push: Cloudflare Worker 가 보낸 Web Push(JSON payload)를 받아 시스템 알림 + 진동을 띄운다.
   - notificationclick: 알림을 누르면 열린 앱 창을 앞으로 가져오거나 알림의 주소를 연다. */
const CACHE = 'stell-times-mobile-v5';
const BASE = new URL('./', self.location.href).href;   /* .../stell-times-app/app/ */
const SHELL = [
  './',
  './manifest.json',
  './icons/icon-192.png',
  './icons/icon-512.png',
  './icons/maskable-192.png',
  './icons/maskable-512.png',
  './icons/apple-touch-icon.png',
  './icons/favicon-32.png'
].map((p) => new URL(p, BASE).href);
const SHELL_PATHS = SHELL.map((u) => new URL(u).pathname);

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE).then((cache) =>
      Promise.all(SHELL.map((url) => cache.add(url).catch(() => {})))
    ).then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

/* 백그라운드 푸시: Cloudflare Worker → Web Push(aes128gcm) → 여기로 JSON payload 가 온다.
   { title, body, url, tag, icon, badge, tab, vibrate }
   · 폰이 잠겨 있거나 화면이 꺼져 있어도 이 이벤트가 깨어나 알림 + 진동을 띄운다. */
self.addEventListener('push', (event) => {
  let data = {};
  try {
    if (event.data) {
      try { data = event.data.json(); } catch (e) { data = { body: event.data.text() }; }
    }
  } catch (e) { data = {}; }
  if (!data || typeof data !== 'object') data = {};

  const title = String(data.title || '스텔 타임즈');
  const fallbackIcon = new URL('./icons/icon-192.png', BASE).href;
  const icon = (data.icon && /^https?:\/\//i.test(String(data.icon))) ? String(data.icon) : fallbackIcon;
  const badge = (data.badge && /^https?:\/\//i.test(String(data.badge))) ? String(data.badge) : icon;
  const vibrate = Array.isArray(data.vibrate) ? data.vibrate : [120, 60, 120];
  const opts = {
    body: String(data.body || ''),
    tag: String(data.tag || 'stell-push'),
    renotify: true,
    icon: icon,
    badge: badge,
    vibrate: vibrate,
    data: {
      url: String(data.url || BASE),
      tab: String(data.tab || 'live')
    }
  };
  event.waitUntil(self.registration.showNotification(title, opts));
});

/* 알림 클릭: 이미 열린 앱 창이 있으면 그 창을 앞으로 가져오고,
   없으면 알림에 담긴 주소(없으면 앱 첫 화면)를 새 창에서 연다. */
self.addEventListener('notificationclick', (event) => {
  const n = event.notification;
  const data = (n && n.data) || {};
  const targetUrl = (data.url && /^https?:\/\//i.test(String(data.url))) ? String(data.url) : BASE;
  try { if (n) n.close(); } catch (e) {}
  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((list) => {
      for (const c of list) {
        try {
          if (new URL(c.url).origin === self.location.origin && new URL(c.url).pathname.indexOf(new URL(BASE).pathname) === 0) {
            if (c.postMessage) {
              try { c.postMessage({ type: 'stell:notif-click', tab: data.tab || '', url: data.url || '' }); } catch (e) {}
            }
            return c.focus().then((f) => f || c).catch(() => c);
          }
        } catch (e) {}
      }
      return self.clients.openWindow(targetUrl);
    })
  );
});

function isDataPath(pathname) {
  return pathname.indexOf('/data/') >= 0 && /\.json$/.test(pathname);
}

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;

  let url;
  try { url = new URL(req.url); } catch (e) { return; }
  if (url.origin !== self.location.origin) return;   /* 외부 CDN 이미지 등은 손대지 않는다 */

  /* 데이터 JSON 은 항상 네트워크 우선(?t= 캐시 깨기 쿼리는 무시하고 경로로 캐시) */
  if (isDataPath(url.pathname)) {
    const key = url.origin + url.pathname;
    event.respondWith(
      fetch(req, { cache: 'no-store' }).then((res) => {
        if (res && res.ok) {
          const copy = res.clone();
          caches.open(CACHE).then((cache) => cache.put(key, copy)).catch(() => {});
        }
        return res;
      }).catch(() => caches.match(key, { ignoreSearch: true }).then((cached) => cached || Response.error()))
    );
    return;
  }

  /* 페이지 이동: 네트워크 우선(브라우저 HTTP 캐시도 건너뛴다 — GitHub Pages 의 max-age=600 때문에
     새로 배포한 껍데기가 늦게 보이는 일을 막는다) → 실패하면 캐시된 껍데기 */
  if (req.mode === 'navigate') {
    event.respondWith(
      fetch(req, { cache: 'no-store' }).then((res) => {
        if (res && res.ok) {
          const copy = res.clone();
          caches.open(CACHE).then((cache) => cache.put(BASE, copy)).catch(() => {});
        }
        return res;
      }).catch(() => caches.match(BASE).then((cached) => cached || Response.error()))
    );
    return;
  }

  /* 정적 껍데기(manifest · 아이콘): 캐시 먼저, 뒤에서 조용히 새 버전으로 갱신 */
  if (SHELL_PATHS.indexOf(url.pathname) >= 0 || url.pathname.indexOf(new URL(BASE).pathname + 'icons/') === 0) {
    event.respondWith(
      caches.match(req).then((cached) => {
        const network = fetch(req).then((res) => {
          if (res && res.ok) {
            const copy = res.clone();
            caches.open(CACHE).then((cache) => cache.put(req, copy)).catch(() => {});
          }
          return res;
        }).catch(() => cached);
        return cached || network;
      })
    );
  }
});
