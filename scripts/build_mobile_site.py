#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""스텔 타임즈 — 서버리스 모바일 PWA(mobile-site/) 빌드.

기존 데스크톱/서버용 index.html(디자인·v1.1.1 최적화·v1.2.0 알림 그대로)을 복사해
  · /api/* 호출 → ./data/*.json 정적 파일
  · /api/img?url=... 프록시 → 원본 HTTPS CDN 주소 직접 사용
  · manifest / sw / 아이콘 경로 → ./ 상대 경로
  · (v1.2.1) 알림 발송·권한 UI → window.StellTimesNative 네이티브 브리지 연결(안드로이드 APK WebView)
로 바꾼 모바일용 화면을 만든다. mobile/ 안의 manifest.json · sw.js 템플릿과 icons/ 를 복사한다.

사용법:  python scripts/build_mobile_site.py [--out mobile-site]
        (데이터 JSON 은 scripts/export_static_feed.py --out mobile-site/data 가 따로 만든다)
"""
import argparse
import os
import shutil
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# (설명, 원본 문자열, 바꿀 문자열) — 원본 index.html 에서 정확히 한 번씩만 나타나야 한다.
REPLACEMENTS = [
    ("manifest link",
     '<link rel="manifest" href="/manifest.json">',
     '<link rel="manifest" href="./manifest.json">'),
    ("favicon 64 link",
     '<link rel="icon" type="image/png" sizes="64x64" href="/icons/favicon.png">',
     '<link rel="icon" type="image/png" sizes="32x32" href="./icons/favicon-32.png">'),
    ("icon 192 link",
     '<link rel="icon" type="image/png" sizes="192x192" href="/icons/icon-192.png">',
     '<link rel="icon" type="image/png" sizes="192x192" href="./icons/icon-192.png">'),
    ("apple-touch-icon link",
     '<link rel="apple-touch-icon" href="/icons/apple-touch-icon.png">',
     '<link rel="apple-touch-icon" href="./icons/apple-touch-icon.png">'),

    # ── 모바일(정적 GitHub Pages)은 폰의 시스템 테마와 무관하게 항상 깊은 다크(옵시디언 #09090f)로 고정한다.
    #    (데스크톱/서버용 원본 index.html 은 라이트/다크 자동 전환을 그대로 유지)
    ("color-scheme meta → dark 고정",
     '<meta name="color-scheme" content="light dark">',
     '<meta name="color-scheme" content="dark">'),
    ("theme-color meta → 옵시디언 단일 태그 고정",
     '<meta name="theme-color" content="#f5f6fb" media="(prefers-color-scheme: light)">\n'
     '<meta name="theme-color" content="#09090f" media="(prefers-color-scheme: dark)">',
     '<meta name="theme-color" content="#09090f">'),
    ("디자인 주석의 라이트 모드 설명 정리",
     '오로라가 은은하게 번진다. 라이트 모드는 같은 무대에 조명을 환히 켠 펄 화이트(#f5f6fb)에\n'
     '    프로스트 화이트 글래스 카드.',
     '오로라가 은은하게 번진다. 모바일 앱은 폰의 시스템 테마와 무관하게 이 옵시디언 다크 무대로 고정한다.'),
    ("CSS :root → 다크 토큰 승격 (prefers-color-scheme: dark 블록 흡수)",
     ":root{\n"
     "  color-scheme:light dark;\n"
     "  --bg:#f5f6fb;\n"
     "  --bg-2:#eceef7;\n"
     "  --surface:rgba(255,255,255,.72);\n"
     "  --surface-2:rgba(255,255,255,.9);\n"
     "  --surface-flat:#fbfbfe;\n"
     "  --hairline:rgba(18,20,45,.08);\n"
     "  --hairline-2:rgba(18,20,45,.14);\n"
     "  --ink:#0f1226;\n"
     "  --ink-2:#333850;\n"
     "  --muted:#585e76;\n"
     "  --accent:#5a3df0;\n"
     "  --accent-2:#0b6fd8;\n"
     "  --accent-soft:rgba(90,61,240,.10);\n"
     "  --live:#d81b60;\n"
     "  --live-ink:#b80e48;\n"
     "  --live-solid:#d81b60;\n"
     "  --live-soft:rgba(232,23,93,.10);\n"
     "  --live-line:rgba(232,23,93,.30);\n"
     "  --live-ring:rgba(216,27,96,.45);\n"
     "  --gold:#8a5700;\n"
     "  --gold-fill:#f2c56b;\n"
     "  --gold-ink:#1a1405;\n"
     "  --grad-a:#5a3df0;\n"
     "  --grad-b:#0b6fd8;\n"
     "  --tag-violet-bg:rgba(91,61,240,.10); --tag-violet-ink:#4b30d4;\n"
     "  --tag-cyan-bg:rgba(11,116,224,.10);  --tag-cyan-ink:#0a5fc2;\n"
     "  --tag-pink-bg:rgba(232,23,93,.10);   --tag-pink-ink:#bc0f4d;\n"
     "  --shadow:0 14px 34px rgba(31,35,90,.10);\n"
     "  --shadow-sm:0 3px 12px rgba(31,35,90,.07);\n"
     "  --aurora-1:rgba(124,92,255,.22);\n"
     "  --aurora-2:rgba(56,189,248,.20);\n"
     "  --aurora-3:rgba(255,77,125,.16);\n"
     "  --bar-bg:rgba(249,250,254,.97);\n"
     "  --pad:16px;\n"
     "  --sans:'Pretendard', sans-serif;\n"
     "  --cond:'Barlow Condensed', 'Pretendard', sans-serif;\n"
     "}\n"
     "@media (prefers-color-scheme: dark){\n"
     "  :root{\n"
     "    --bg:#09090f;\n"
     "    --bg-2:#0f101a;\n"
     "    --surface:rgba(255,255,255,.05);\n"
     "    --surface-2:rgba(255,255,255,.085);\n"
     "    --surface-flat:#12131f;\n"
     "    --hairline:rgba(255,255,255,.09);\n"
     "    --hairline-2:rgba(255,255,255,.16);\n"
     "    --ink:#f3f4fb;\n"
     "    --ink-2:#c6cae0;\n"
     "    --muted:#9aa1bd;\n"
     "    --accent:#a893ff;\n"
     "    --accent-2:#67d5ff;\n"
     "    --accent-soft:rgba(168,147,255,.14);\n"
     "    --live:#ff4d7d;\n"
     "    --live-ink:#ff7a9e;\n"
     "    --live-solid:#d81b60;\n"
     "    --live-soft:rgba(255,77,125,.14);\n"
     "    --live-line:rgba(255,77,125,.42);\n"
     "    --live-ring:rgba(255,77,125,.55);\n"
     "    --gold:#f2c56b;\n"
     "    --gold-fill:#f2c56b;\n"
     "    --gold-ink:#1a1405;\n"
     "    --grad-a:#6d4bff;\n"
     "    --grad-b:#0f6bc4;\n"
     "    --tag-violet-bg:rgba(168,147,255,.16); --tag-violet-ink:#c3b4ff;\n"
     "    --tag-cyan-bg:rgba(103,213,255,.14);   --tag-cyan-ink:#7fdcff;\n"
     "    --tag-pink-bg:rgba(255,77,125,.14);    --tag-pink-ink:#ff9cba;\n"
     "    --shadow:0 18px 44px rgba(0,0,0,.50);\n"
     "    --shadow-sm:0 4px 16px rgba(0,0,0,.35);\n"
     "    --aurora-1:rgba(124,92,255,.32);\n"
     "    --aurora-2:rgba(56,189,248,.24);\n"
     "    --aurora-3:rgba(255,77,125,.20);\n"
     "    --bar-bg:rgba(11,12,20,.97);\n"
     "  }\n"
     "}\n",
     ":root{\n"
     "  color-scheme:dark;\n"
     "  --bg:#09090f;\n"
     "  --bg-2:#0f101a;\n"
     "  --surface:rgba(255,255,255,.05);\n"
     "  --surface-2:rgba(255,255,255,.085);\n"
     "  --surface-flat:#12131f;\n"
     "  --hairline:rgba(255,255,255,.09);\n"
     "  --hairline-2:rgba(255,255,255,.16);\n"
     "  --ink:#f3f4fb;\n"
     "  --ink-2:#c6cae0;\n"
     "  --muted:#9aa1bd;\n"
     "  --accent:#a893ff;\n"
     "  --accent-2:#67d5ff;\n"
     "  --accent-soft:rgba(168,147,255,.14);\n"
     "  --live:#ff4d7d;\n"
     "  --live-ink:#ff7a9e;\n"
     "  --live-solid:#d81b60;\n"
     "  --live-soft:rgba(255,77,125,.14);\n"
     "  --live-line:rgba(255,77,125,.42);\n"
     "  --live-ring:rgba(255,77,125,.55);\n"
     "  --gold:#f2c56b;\n"
     "  --gold-fill:#f2c56b;\n"
     "  --gold-ink:#1a1405;\n"
     "  --grad-a:#6d4bff;\n"
     "  --grad-b:#0f6bc4;\n"
     "  --tag-violet-bg:rgba(168,147,255,.16); --tag-violet-ink:#c3b4ff;\n"
     "  --tag-cyan-bg:rgba(103,213,255,.14);   --tag-cyan-ink:#7fdcff;\n"
     "  --tag-pink-bg:rgba(255,77,125,.14);    --tag-pink-ink:#ff9cba;\n"
     "  --shadow:0 18px 44px rgba(0,0,0,.50);\n"
     "  --shadow-sm:0 4px 16px rgba(0,0,0,.35);\n"
     "  --aurora-1:rgba(124,92,255,.32);\n"
     "  --aurora-2:rgba(56,189,248,.24);\n"
     "  --aurora-3:rgba(255,77,125,.20);\n"
     "  --bar-bg:rgba(11,12,20,.97);\n"
     "  --pad:16px;\n"
     "  --sans:'Pretendard', sans-serif;\n"
     "  --cond:'Barlow Condensed', 'Pretendard', sans-serif;\n"
     "}\n"),

    ("imgProxy → 원본 CDN 주소",
     "function imgProxy(u){ return u ? ('/api/img?url=' + encodeURIComponent(u)) : ''; }",
     "/* 모바일(정적 GitHub Pages)에서는 이미지 프록시가 없다 — 공개 HTTPS CDN 주소를 그대로 <img> 에 쓴다 */\n"
     "function imgProxy(u){\n"
     "  if (!u) return '';\n"
     "  var s = String(u);\n"
     "  if (s.indexOf('/api/img?url=') === 0){\n"
     "    try { s = decodeURIComponent(s.slice('/api/img?url='.length)); } catch (e) { return ''; }\n"
     "  }\n"
     "  return /^https?:\\/\\//i.test(s) ? s : '';\n"
     "}"),

    ("clips fetch → data/clips-<period>.json",
     "fetch('/api/clips?period=' + encodeURIComponent(period) + (force ? '&force=1' : ''), { cache: 'no-store' })",
     "fetch('./data/clips-' + encodeURIComponent(period) + '.json?t=' + Math.floor(Date.now() / 60000) + (force ? '&r=' + Date.now() : ''), { cache: 'no-store' })"),

    ("live fetch → data/live.json",
     "fetch('/api/live', { cache: 'no-store' })",
     "fetch('./data/live.json?t=' + Math.floor(Date.now() / 60000), { cache: 'no-store' })"),

    ("load fetch → data/load.json",
     "fetch('/api/load', { cache: 'no-store' })",
     "fetch('./data/load.json?t=' + Math.floor(Date.now() / 60000), { cache: 'no-store' })"),

    ("refresh fetch → data/load.json (cache-bust)",
     "fetch('/api/refresh', { method: 'GET', cache: 'no-store' })",
     "fetch('./data/load.json?t=' + Date.now(), { cache: 'no-store' })"),

    ("service worker register",
     "navigator.serviceWorker.register('/sw.js')",
     "navigator.serviceWorker.register('./sw.js')"),

    ("안내 문구 (하단)",
     '<p class="foot-note">스텔 타임즈는 스텔라이브 팬이 만든 뉴스·방송 허브 앱이에요. 새 소식은 화면을 열거나 ‘새로고침’을 누를 때 확인하고, 안드로이드는 ‘앱 설치’, 아이폰은 공유(□↑) → ‘홈 화면에 추가’로 진짜 앱처럼 열 수 있어요.</p>',
     '<p class="foot-note">스텔 타임즈는 스텔라이브 팬이 만든 뉴스·방송 허브 앱이에요. <b>10분마다 자동 갱신 · 무료 GitHub 버전</b>이라 새 소식은 화면을 열거나 ‘새로고침’을 누를 때 바로 확인돼요. 안드로이드는 ‘앱 설치’, 아이폰은 공유(□↑) → ‘홈 화면에 추가’로 진짜 앱처럼 열 수 있어요.</p>'),

    ("설치된 앱 판별 (네이티브 APK UA 포함)",
     "function isStandalone(){\n  try {\n    if (typeof navigator !== 'undefined' && navigator && navigator.standalone === true) return true;",
     "function isStandalone(){\n  try {\n    if (/StellTimesAndroid/i.test(uaString())) return true;   /* 안드로이드 APK(WebView) 래퍼 안 */\n    if (typeof navigator !== 'undefined' && navigator && navigator.standalone === true) return true;"),

    ("10분 자동 갱신용 시각 변수",
     "var lastAutoRefresh = 0;",
     "var lastAutoRefresh = 0;\nvar LAST_LOAD_AT = 0;   /* 모바일(정적): 마지막으로 load.json 을 받은 시각 — 10분마다 자동 갱신 판단용 */"),

    ("pingLive: 10분마다 load.json 자동 재조회",
     "    notifOnData('live');\n    if (j && j.feed_stale && (Date.now() - lastAutoRefresh > 180000)){\n      lastAutoRefresh = Date.now();\n      doRefresh(true);\n    }",
     "    notifOnData('live');\n    if (j && j.feed_stale && (Date.now() - lastAutoRefresh > 180000)){\n      lastAutoRefresh = Date.now();\n      doRefresh(true);\n    }\n"
     "    /* GitHub Pages 데이터는 10분마다 새로 올라온다 — 화면을 보는 동안 10분마다 전체 JSON 을 다시 받는다 */\n"
     "    if (LAST_LOAD_AT && Date.now() - LAST_LOAD_AT > 600000 && Date.now() - lastAutoRefresh > 180000){\n"
     "      lastAutoRefresh = Date.now();\n"
     "      doRefresh(true);\n"
     "    }"),

    ("loadAll: LAST_LOAD_AT 기록",
     "    DATA = next; rebuildMap();\n    if (j && j.fetched_at) LIVE_FETCHED_AT = j.fetched_at;\n    renderAll();\n    notifOnData('full');",
     "    DATA = next; rebuildMap();\n    if (j && j.fetched_at) LIVE_FETCHED_AT = j.fetched_at;\n    LAST_LOAD_AT = Date.now();\n    renderAll();\n    notifOnData('full');"),

    ("doRefresh: LAST_LOAD_AT 기록",
     "    if (j.fetched_at) LIVE_FETCHED_AT = j.fetched_at;\n    lastAutoRefresh = Date.now();",
     "    if (j.fetched_at) LIVE_FETCHED_AT = j.fetched_at;\n    lastAutoRefresh = Date.now();\n    LAST_LOAD_AT = Date.now();"),

    # ── v1.2.1: 안드로이드 앱(WebView) 네이티브 알림 브리지 연결 ─────────────────────
    #    Android WebView 에는 웹 Notification API 가 없어서, 앱(MainActivity)이 심는
    #    window.StellTimesNative(isAvailable/hasPermission/requestPermission/showNotification)를
    #    알림 지원 판별·권한·발송 곳곳에서 먼저 사용하도록 바꾼다.
    ("알림 지원/권한 판별 → 네이티브 브리지 우선",
     "function notifSupported(){ return typeof Notification !== 'undefined'; }\n"
     "function notifPerm(){\n"
     "  if (!notifSupported()) return 'unsupported';\n"
     "  try { return Notification.permission || 'default'; } catch (e) { return 'unsupported'; }\n"
     "}",
     "/* ── 안드로이드 APK(WebView) 네이티브 알림 브리지 ─────────────────────────────\n"
     "   Android WebView 에는 웹 Notification API 가 없어서, 앱(MainActivity)이 심는 window.StellTimesNative\n"
     "   (isAvailable / hasPermission / requestPermission / showNotification)를 대신 쓴다. */\n"
     "function nativeBridge(){\n"
     "  try {\n"
     "    var b = (typeof window !== 'undefined') ? window.StellTimesNative : null;\n"
     "    if (b && typeof b.isAvailable === 'function' && b.isAvailable()) return b;\n"
     "  } catch (e) {}\n"
     "  return null;\n"
     "}\n"
     "var NATIVE_PENDING_NOTIF = null;\n"
     "/* 네이티브 알림 발송. 권한이 없으면 false(권한 요청)를 돌려주고, 허용되는 순간 보여 줄 알림을 기억해 둔다. */\n"
     "function nativeShowNotif(title, body, url, vibrate){\n"
     "  var nb = nativeBridge();\n"
     "  if (!nb) return false;\n"
     "  try {\n"
     "    var ok = !!nb.showNotification(title || '스텔 타임즈', body || '', url || '', !!vibrate);\n"
     "    if (ok){ NATIVE_PENDING_NOTIF = null; return true; }\n"
     "    if (notifPerm() !== 'granted'){\n"
     "      /* 권한이 아직 없음 — 허용되는 순간 보여 줄 알림을 기억해 두고 권한을 요청한다 */\n"
     "      NATIVE_PENDING_NOTIF = { title: title || '스텔 타임즈', body: body || '', url: url || '', vibrate: !!vibrate };\n"
     "      try { nb.requestPermission(); } catch (e) {}\n"
     "    } else {\n"
     "      NATIVE_PENDING_NOTIF = null;\n"
     "    }\n"
     "    return false;\n"
     "  } catch (e) { return false; }\n"
     "}\n"
     "/* 네이티브 권한 요청 결과가 오면(MainActivity.onRequestPermissionsResult) UI 를 다시 그리고 대기 중이던 알림을 띄운다 */\n"
     "window.stellNativePermResult = function(){\n"
     "  try { syncNotifUI(); } catch (e) {}\n"
     "  if (NATIVE_PENDING_NOTIF && notifPerm() === 'granted'){\n"
     "    var p = NATIVE_PENDING_NOTIF;\n"
     "    NATIVE_PENDING_NOTIF = null;\n"
     "    nativeShowNotif(p.title, p.body, p.url, p.vibrate);\n"
     "  }\n"
     "};\n"
     "function notifSupported(){ return !!nativeBridge() || typeof Notification !== 'undefined'; }\n"
     "function notifPerm(){\n"
     "  var nb = nativeBridge();\n"
     "  if (nb){\n"
     "    try { return nb.hasPermission() ? 'granted' : 'default'; } catch (e) { return 'unsupported'; }\n"
     "  }\n"
     "  if (!notifSupported()) return 'unsupported';\n"
     "  try { return Notification.permission || 'default'; } catch (e) { return 'unsupported'; }\n"
     "}"),

    ("sysNotify → 네이티브 브리지 showNotification",
     "function sysNotify(a, vibrate){\n"
     "  if (!notifSupported() || notifPerm() !== 'granted') return false;",
     "function sysNotify(a, vibrate){\n"
     "  /* 안드로이드 APK: WebView 에는 Notification API 가 없으므로 네이티브 브리지로 알림을 띄운다(진동 포함) */\n"
     "  if (nativeBridge()){\n"
     "    if (notifPerm() !== 'granted') return false;\n"
     "    var okNative = nativeShowNotif(a.title || '스텔 타임즈', a.body || '', a.url || '', !!vibrate);\n"
     "    if (okNative) NATIVE_PENDING_NOTIF = null;\n"
     "    return okNative;\n"
     "  }\n"
     "  if (!notifSupported() || notifPerm() !== 'granted') return false;"),

    ("askNotifPermission → 네이티브 권한 요청",
     "function askNotifPermission(then){\n"
     "  if (!notifSupported() || typeof Notification.requestPermission !== 'function'){ syncNotifUI(); return; }",
     "function askNotifPermission(then){\n"
     "  /* 안드로이드 APK: 네이티브 POST_NOTIFICATIONS 권한 요청 창을 띄운다(결과는 stellNativePermResult 로) */\n"
     "  var nb = nativeBridge();\n"
     "  if (nb){\n"
     "    try { nb.requestPermission(); } catch (e) {}\n"
     "    syncNotifUI();\n"
     "    return;\n"
     "  }\n"
     "  if (!notifSupported() || typeof Notification.requestPermission !== 'function'){ syncNotifUI(); return; }"),

    ("테스트 알림 → 네이티브 알림+진동 즉시 호출",
     "  showBanner(a);\n"
     "  var vib = vibrateAlert(true);\n"
     "  if (!vib && !prefersReducedMotion()) shakeBanner();\n"
     "  playAlertSound(true);\n"
     "  if (notifPerm() === 'granted') sysNotify(a, true);\n"
     "  else if (notifPerm() === 'default') askNotifPermission(function(){ sysNotify(a, true); });\n"
     "  syncNotifUI();",
     "  showBanner(a);\n"
     "  /* 안드로이드 APK: 테스트 버튼을 누르면 곧바로 네이티브 알림 + 진동을 호출한다.\n"
     "     (권한이 아직 없으면 권한을 요청하고, 허용되는 순간 같은 알림을 띄운다) */\n"
     "  if (nativeBridge()){\n"
     "    var nativeOk = nativeShowNotif(a.title, a.body, a.url, true);\n"
     "    if (!nativeOk && !prefersReducedMotion()) shakeBanner();\n"
     "    playAlertSound(true);\n"
     "    syncNotifUI();\n"
     "    return;\n"
     "  }\n"
     "  var vib = vibrateAlert(true);\n"
     "  if (!vib && !prefersReducedMotion()) shakeBanner();\n"
     "  playAlertSound(true);\n"
     "  if (notifPerm() === 'granted') sysNotify(a, true);\n"
     "  else if (notifPerm() === 'default') askNotifPermission(function(){ sysNotify(a, true); });\n"
     "  syncNotifUI();"),
]

ICONS = ["icon-192.png", "icon-512.png", "maskable-192.png", "maskable-512.png",
         "apple-touch-icon.png", "favicon-32.png"]


def build(out_dir):
    src = os.path.join(REPO_ROOT, "index.html")
    with open(src, "r", encoding="utf-8") as f:
        html = f.read()

    for name, old, new in REPLACEMENTS:
        cnt = html.count(old)
        if cnt != 1:
            raise SystemExit("[build_mobile_site] '%s' 패턴이 원본 index.html 에서 %d번 발견됨 (정확히 1번이어야 함)" % (name, cnt))
        html = html.replace(old, new, 1)

    if "/api/" in html.replace("/api/img?url=", ""):
        # 주석에 남은 '/api/load' 같은 언급은 괜찮지만, 실제 fetch 호출이 남아 있으면 알려 준다.
        import re
        left = [m.group(0) for m in re.finditer(r"fetch\('/api/[^']*'", html)]
        if left:
            raise SystemExit("[build_mobile_site] 변환되지 않은 API fetch 호출: %s" % left)

    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "index.html"), "w", encoding="utf-8", newline="\n") as f:
        f.write(html)

    shutil.copyfile(os.path.join(REPO_ROOT, "mobile", "manifest.json"), os.path.join(out_dir, "manifest.json"))
    shutil.copyfile(os.path.join(REPO_ROOT, "mobile", "sw.js"), os.path.join(out_dir, "sw.js"))

    icons_out = os.path.join(out_dir, "icons")
    os.makedirs(icons_out, exist_ok=True)
    for name in ICONS:
        target = name
        src_name = "favicon.png" if name == "favicon-32.png" else name
        shutil.copyfile(os.path.join(REPO_ROOT, "icons", src_name), os.path.join(icons_out, target))
    # favicon-32.png (32x32) — favicon.png(64x64)를 줄여 만든다(Pillow 가 있으면).
    try:
        from PIL import Image
        im = Image.open(os.path.join(REPO_ROOT, "icons", "favicon.png")).convert("RGBA")
        im.resize((32, 32), Image.LANCZOS).save(os.path.join(icons_out, "favicon-32.png"))
    except Exception as e:  # noqa: BLE001
        print("[build_mobile_site] favicon-32 리사이즈 생략(64px 원본 복사): %s" % e, file=sys.stderr)
        shutil.copyfile(os.path.join(REPO_ROOT, "icons", "favicon.png"), os.path.join(icons_out, "favicon-32.png"))

    print("mobile-site 빌드 완료 → %s (index.html %d bytes)" % (out_dir, len(html.encode("utf-8"))))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join("mobile-site"))
    args = ap.parse_args()
    out_dir = args.out if os.path.isabs(args.out) else os.path.join(REPO_ROOT, args.out)
    build(out_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
