/* 스텔 타임즈 서비스 워커
   - 앱 설치(PWA) 요건을 채우기 위해 페이지 껍데기와 아이콘·manifest 를 캐시한다.
   - /api/* 요청은 절대 가로채지 않고 항상 네트워크로 통과시킨다(생방송 현황은 늘 최신).
   - 페이지 이동은 네트워크 우선, 네트워크가 없을 때만 캐시된 껍데기를 보여 준다.
   - v1.2.0: 알림 클릭(notificationclick)을 처리해 앱 창을 포커스하거나 해당 주소를 연다.
   - v1.2.2: PC 가로 넘기기(휠·드래그·화살표) 껍데기를 새 캐시 v6 로 받도록 캐시 이름을 올린다.
   - 모바일(iOS·안드로이드) PWA: 껍데기·아이콘·manifest 를 v6 캐시에 담아 홈 화면 앱의 첫 화면을 빠르게 연다. */
const CACHE = 'stell-times-shell-v6';
const SHELL = [
  '/',
  '/manifest.json',
  '/icons/icon-192.png',
  '/icons/icon-512.png',
  '/icons/maskable-192.png',
  '/icons/maskable-512.png',
  '/icons/apple-touch-icon.png',
  '/icons/favicon.png'
];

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

/* 알림 클릭: 이미 열린 앱 창이 있으면 그 창을 앞으로 가져오고,
   없으면 알림에 담긴 주소(없으면 앱 첫 화면)를 새 창에서 연다. */
self.addEventListener('notificationclick', (event) => {
  const n = event.notification;
  const data = (n && n.data) || {};
  const targetUrl = (data.url && /^https?:\/\//i.test(String(data.url))) ? String(data.url) : '/';
  try { if (n) n.close(); } catch (e) {}
  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((list) => {
      for (const c of list) {
        try {
          if (new URL(c.url).origin === self.location.origin) {
            if (data.tab && c.postMessage) {
              try { c.postMessage({ type: 'stell:notif-click', tab: data.tab, url: data.url || '' }); } catch (e) {}
            }
            return c.focus().then((f) => f || c).catch(() => c);
          }
        } catch (e) {}
      }
      return self.clients.openWindow(targetUrl);
    })
  );
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;

  let url;
  try { url = new URL(req.url); } catch (e) { return; }
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith('/api/')) return;   /* API 는 항상 네트워크로 통과 */

  /* 페이지 이동: 네트워크 우선 → 실패하면 캐시 */
  if (req.mode === 'navigate') {
    event.respondWith(
      fetch(req).then((res) => {
        if (res && res.ok) {
          const copy = res.clone();
          caches.open(CACHE).then((cache) => cache.put('/', copy)).catch(() => {});
        }
        return res;
      }).catch(() => caches.match('/').then((cached) => cached || caches.match(req)))
    );
    return;
  }

  /* 정적 파일(아이콘 · manifest): 캐시 먼저, 뒤에서 조용히 새 버전으로 갱신 */
  if (SHELL.indexOf(url.pathname) >= 0 || url.pathname.startsWith('/icons/')) {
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
