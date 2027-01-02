# 스텔 타임즈 (STELL TIMES) — 폰·PC 앱 패키지

스텔라이브 멤버 14명의 **치지직 생방송 현황**, **실시간 방송 미리보기**, **진짜 치지직 프로필**, **🔥 핫클립(키리누키) 추천**, **공식 공지**, **공식·멤버 X**, **공식·멤버 유튜브 새 영상**, **다가오는 일정**을 한곳에서 보는 허브입니다.

> 📱 **안드로이드·아이폰(모바일) 지원 (v1.2.0)** — **서버 없이 GitHub Pages**에서 바로 열리는 무료 모바일 웹앱: <https://bbongae0813-bit.github.io/stell-times-app/app/> (데이터는 GitHub Actions가 10분마다 자동 갱신). 안드로이드는 크롬 “앱 설치”, 아이폰은 사파리 “공유(□↑) → 홈 화면에 추가”로 진짜 앱처럼 쓸 수 있어요. → [무료 모바일 웹앱(서버 없음)](#무료-모바일-웹앱서버-없이-github-pages--v120) · [2장 Render 3분 배포](#2-무료-서버rendercom에-올려서-주소-하나로-어디서나-쓰기) · [3장 폰 설치](#3-폰안드로이드아이폰에-앱처럼-설치하기--pwa)

## 무료 모바일 웹앱(서버 없이 GitHub Pages) — v1.2.0

같은 화면(`index.html`)을 정적 JSON 피드로 바꿔 **gh-pages 브랜치의 `/app/`** 에 올린 서버리스 버전입니다. 서버·가입·결제가 필요 없고 데이터는 GitHub Actions가 10분마다 새로 만듭니다.

- **라이브 주소**: <https://bbongae0813-bit.github.io/stell-times-app/app/>
- `scripts/export_static_feed.py` — 기존 `app.py` 의 수집 함수를 그대로 재사용해 `mobile-site/data/load.json` · `live.json` · `clips-now|day|week|year.json` 을 만듭니다(`static_mode: true`, 이미지는 프록시 없이 공개 CDN 주소 그대로, `?type=w160`/`?type=w480` 유지).
- `scripts/build_mobile_site.py` — 루트 `index.html` 을 복사해 `/api/*` → `./data/*.json`, `/api/img` → 원본 CDN 주소로 바꾼 모바일용 `mobile-site/` 를 만듭니다. `mobile/manifest.json`(`start_url/scope: /stell-times-app/app/`) · `mobile/sw.js`(캐시 `stell-times-mobile-v5`, 데이터 JSON 은 항상 네트워크 우선, `push` 백그라운드 알림) 템플릿을 씁니다. 상단 `PUSH_API_BASE` 기본값은 `""`(기존 정적 모드 그대로)이고, Cloudflare Worker 주소를 넣으면 실시간 `/api/live` 조회와 백그라운드 푸시가 켜집니다.
- `cloudflare-worker/` — 무료 Cloudflare Workers + KV + Cron(2분)으로 **실시간 라이브 조회(1~2초)** 와 **화면을 꺼도 오는 Web Push 알림+진동**을 제공하는 Worker(`worker.js` · `wrangler.toml` · `generate_vapid.py` · 초보자용 `README.md`). VAPID 비공개키는 공개 저장소에 커밋하지 마세요.
- `android/` — `kr.stelltimes.app` 안드로이드 웹뷰 래퍼(Java, 외부 링크는 시스템 브라우저/해당 앱으로). `android/build-android-apk.workflow.yml` 을 `.github/workflows/build-android-apk.yml` 로 복사하면 Actions가 `StellTimes-1.2.0.apk`(debug 서명, 바로 설치 가능)를 만들어 줍니다.
- `mobile/update-mobile-data.workflow.yml` — `.github/workflows/update-mobile-data.yml` 로 복사하면 매 10분마다 `gh-pages` 의 `app/data/*.json` 만 커밋·푸시합니다(랜딩과 앱 껍데기는 그대로).
- 직접 갱신: `python scripts/build_mobile_site.py && python scripts/export_static_feed.py --out mobile-site/data` 후 `mobile-site/` 를 gh-pages `app/` 로 복사.

## v1.2.2 PC 가로 넘기기 — NEW

- **PC 마우스로 옆으로 넘기기** — `.rail`(라이브 카드 레일)과 `.chiprow`(필터·바로가기 칩 줄) 위에서 마우스 휠을 굴리면 좌우로 스크롤되고, 끝에 닿으면 페이지 세로 스크롤로 자연스럽게 넘어갑니다. 마우스 왼쪽 버튼을 잡고 6px 이상 끌어도 넘어가며(드래그 직후의 링크 클릭만 차단), PC에서는 양쪽 ‹ › 화살표 버튼과 6px 얇은 스크롤바가 나타납니다. 터치 기기의 손가락 스와이프는 그대로입니다.
- 버전 `1.2.2` · `sw.js` 캐시 `stell-times-shell-v6` · 모바일 `sw.js` 캐시 `stell-times-mobile-v5`.

## 🔔 백그라운드 푸시(Cloudflare Workers + Web Push) — 모바일 웹앱

- **실시간 라이브 조회** — 모바일 앱에 `PUSH_API_BASE` Worker 주소를 넣으면 앱을 열 때·보이는 동안 15초마다 Worker `GET /api/live` 를 먼저 불러 16개 채널의 방송 상태를 1~2초 안에 반영합니다(실패하면 기존 `data/live.json` 으로 자동 폴백).
- **화면을 꺼도 오는 알림 + 진동** — 알림 설정 시트의 **백그라운드 푸시(화면 꺼도 알림)** 토글을 켜면 `pushManager.subscribe` → `POST /api/subscribe` 로 구독을 저장하고, Worker Cron(`*/2 * * * *`)이 새로 방송을 켠 멤버를 찾아 Web Push(VAPID ES256 + `aes128gcm`)로 알립니다. **🔔 테스트 푸시** 버튼으로 바로 확인할 수 있어요.
- **설정은 `cloudflare-worker/README.md`** — Cloudflare 무료 가입 → Worker 생성·`worker.js` 붙여 넣기 → KV `STELL_KV` 연결 → `VAPID_PUBLIC_KEY`·`VAPID_PRIVATE_KEY`·`VAPID_SUBJECT` 등록 → Cron `*/2 * * * *` → Worker 주소를 피클에게 알려주기. (비공개키는 절대 커밋 금지)

## v1.2.0 모바일(안드로이드·아이폰) PWA 지원 — 새로 추가

- **모바일 PWA 최적화** — `viewport-fit=cover` + iOS Safari PWA 메타(`apple-mobile-web-app-capable`, `status-bar-style: black-translucent`, `apple-mobile-web-app-title: 스텔 타임즈`, `apple-touch-icon` 180×180, `theme-color`). 노치·홈바 대응 `env(safe-area-inset-top/bottom/left/right)`, `100dvh`(구형 브라우저는 `100vh` 폴백), 가로 넘침 방지(`overflow-x: clip`). 알림 설정 시트의 닫기·스위치·카테고리 버튼을 44px 터치 영역으로 키웠어요.
- **앱으로 설치 안내** — 안드로이드 크롬·삼성인터넷·엣지의 `beforeinstallprompt`를 붙잡아 화면 아래 1줄 안내 바와 알림 설정 시트의 **📱 앱 설치** 버튼으로 설치 창을 띄웁니다. 아이폰(사파리 등)은 설치 창을 코드로 띄울 수 없어 **“공유(□↑) → 홈 화면에 추가”** 안내를 보여 줍니다. 닫으면 `localStorage`(`stell:install`)에 기억해 다시 조르지 않고, 이미 홈 화면 앱(standalone)으로 열면 안내하지 않아요.
- **`manifest.json`** — `orientation: portrait`, `lang: ko`, `start_url/scope: /`, `display: standalone`, 192·512 `any` + `maskable` 아이콘(실제 파일 확인).
- **`sw.js`** — 캐시 `stell-times-shell-v6`(껍데기·manifest·아이콘 캐시, `/api/*`는 항상 네트워크), `notificationclick` 유지.
- **Render 원클릭 배포** — <https://render.com/deploy?repo=https://github.com/bbongae0813-bit/stell-times-app> (Blueprint, 무료 플랜, `PORT` 바인딩, `gunicorn --timeout 60`, `healthCheckPath: /api/health`, 쓰기 가능한 `STELL_DATA_DIR=/tmp/stell-times`). `app.py`는 `DATA_DIR`과 `STELL_DATA_DIR` 둘 다 읽습니다(PC 실행 방식은 그대로).
- v1.1.1 램·CPU 최적화(합성 전용 애니메이션, `backdrop-filter` 없음)와 v1.2.0 알림·진동 기능은 그대로 유지합니다.

## v1.2.0 새 기능 (새 소식 알림 · 진동)

- **실시간 새 소식 감지** — 앱을 보는 동안 60초마다 생방송 현황을 가볍게 확인하고, 새 소식이 필요할 때만 자동 새로고침해 **새로 켜진 생방송 · 새 공식 공지 · 새 유튜브 영상 · 새 X 글**을 감지합니다. 처음 실행(기준선 없음)에서는 지금 항목을 기준선(`localStorage` `stell:notif:seen`)으로만 저장하고 알리지 않아 알림이 쏟아지지 않아요. 여러 건이 한꺼번에 들어오면 `새 소식 3건 · 아야츠노 유니 생방송 외`처럼 **요약 1건**으로 묶습니다.
- **알림 + 진동 + 알림음** — 모바일 PWA·안드로이드에서는 `navigator.vibrate([120, 60, 120])` 진동과 서비스 워커 `showNotification`(vibrate·tag·data.url, 알림 클릭 시 앱 창 포커스 또는 해당 주소 열기)을 사용합니다. PC(`StellTimes.exe`·WebView2)는 진동 모터가 없어 **Web Audio 짧은 차임**(외부 파일 없는 오실레이터 두 음) + **상단 배너**(진동 ON이면 미세 shake, `prefers-reduced-motion` 존중) + 시스템 알림(권한 허용 시)으로 대신합니다.
- **알림 설정 패널(헤더 벨 아이콘)** — 전체 알림 ON/OFF(켤 때 시스템 알림 권한 요청), 받을 소식 토글(생방송 시작 · 공식 공지 · 유튜브 · X), **관심 멤버만 받기**, 진동 ON/OFF, 알림음 ON/OFF, **🔔 테스트 알림** 버튼. 설정은 `localStorage`(`stell:notif`)에 저장됩니다.
- 창이 숨겨진 동안에는 60초 폴링 타이머도 같이 멈춰 v1.1.1의 유휴 CPU·램 최적화를 그대로 유지합니다.
- `sw.js` 캐시 `stell-times-shell-v6` + `notificationclick` 핸들러.

## v1.1.1 최적화 (램·CPU 절감)

디자인·기능(치지직 프필 16/16, 라이브 미리보기, 🔥 핫클립 4기간)은 그대로 두고 메모리·유휴 CPU만 줄였습니다.

- **이미지 해상도를 표시 크기에 맞춤** — 치지직 프로필 원본(800~1686px, 최대 3.4MB PNG)을 `?type=w160`(160px)으로, 라이브 미리보기는 `640`→`480`, 치지직 클립 썸네일은 `?type=w480`(1280x720→480x270), 유튜브 키리누키 썸네일은 `hq720`(1280x720)→`hqdefault`(480x360)로 받습니다. 디코딩 비트맵 메모리가 아바타·썸네일마다 크게 줄어듭니다(리사이즈 판이 404면 `/api/img`가 원본으로 자동 폴백).
- **`/api/img` 프록시 스트리밍** — 응답을 통째로 메모리에 읽지 않고 16KB씩 흘려보내며 8MB 상한을 지키고, `Cache-Control: public, max-age=3600`으로 재요청을 막습니다. 외부 요청은 `requests.Session`으로 TCP 연결을 재사용합니다.
- **치지직 클립 풀을 SQLite 표(`chzzk_clips`)로** — 1,349개 JSON 덩어리를 매 요청마다 파싱하지 않고, 필요한 열만 표에 저장해 두고 기간별 상위 12건만 SQL로 뽑습니다. 캐시로 응답할 땐 DB 쓰기도 하지 않습니다. (첫 실행 때 예전 캐시는 한 번 비워 새 형식으로 채웁니다.)
- **유휴 CPU 5% 주범 제거** — `backdrop-filter: blur()` 중첩(스크롤·애니메이션마다 GPU 블러 재계산), `box-shadow` 펄스 애니메이션(매 프레임 리페인트), 오로라 `filter: blur(80px)`를 없애거나 `transform·opacity` 합성 전용 애니메이션으로 바꿨습니다. 창이 숨겨지거나 최소화(`document.hidden`)되면 모든 애니메이션을 일시정지합니다.
- **타이머·DOM 정리** — 1초 카운트다운 타이머는 `#ddayCount`가 화면에 있고 창이 보일 때만 돌고, 탭을 바꿀 때마다 아바타 16장을 다시 만들지 않습니다. 모든 `<img>`에 `decoding="async"` 적용.
- **WebView2 경량화 플래그** — `desktop_app.py`가 `webview.start()` 전에 `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS`로 배경 통신·자동 업데이트·동기화·확장·번역·크래시 리포터를 끄고, V8 힙 128MB·디스크 캐시 20MB 상한을 겁니다.

## v1.1.0 새 기능

- **진짜 치지직 프로필 사진** — 치지직 공개 API(`service/v1/channels/{id}`)의 `channelImageUrl`을 12시간 캐시해서 멤버 14명·강지 대표·공식 채널의 진짜 프로필을 보여 줍니다. 실패하면 이니셜 배지로 폴백합니다.
- **라이브 중 실시간 미리보기** — 방송 중인 채널은 `live-detail`의 16:9 썸네일 + LIVE 배지 + 시청자 수를 카드 상단에 보여 줍니다.
- **🔥 핫클립(키리누키) 탭** — 유튜브 검색(키리누키·클립, 조회수순)과 치지직 공개 클립 API를 합쳐 **현재 · 일간 · 주간 · 올해** 기간별 추천을 보여 줍니다.
- 새 API: `/api/clips?period=now|day|week|year`, `/api/img?url=...`(치지직·유튜브 이미지 화이트리스트 프록시)
- MSI 설치 파일 정의: `installer/StellTimes.wxs` (per-user 설치, 바탕화면·시작 메뉴 바로가기 자동 생성)

이 폴더는 피클 미니앱으로 만들었던 스텔 타임즈를 **어떤 기기에서든 독립된 앱처럼** 쓸 수 있도록 다시 묶은 패키지입니다.

- 컴퓨터에서는 실행 스크립트를 더블클릭해 켜고 브라우저에서 앱처럼 설치할 수 있습니다.
- 원하시면 **진짜 윈도우 실행 파일 `StellTimes.exe`**(주소창 없는 단독 창)로도 만들 수 있습니다 — GitHub Actions 자동 빌드 제공(5장 참고).
- 무료 클라우드(Render)에 올리면 **주소 하나**로 폰·컴퓨터 어디서나 접속하고, 폰 홈 화면에 앱처럼 설치할 수 있습니다.
- 원하시면 PWABuilder로 진짜 `.apk` 설치 파일도 만들 수 있습니다(6장 참고).

> 모든 카드·제목·버튼은 실제 링크(`<a href="…" target="_blank">`)로 새 탭에서 바로 열립니다.

---

## 0. 들어 있는 파일

| 파일 | 역할 |
| --- | --- |
| `app.py` | 독립 Flask 서버. 화면(`/`)·PWA 파일·아이콘 서빙 + `/api/load`, `/api/live`, `/api/refresh`, `/api/health` |
| `index.html` | 스텔 타임즈 앱 화면(다크/글래스 UI, 12시간제, NEW 배지, 관심 멤버, D-DAY, 검색) |
| `manifest.json` | PWA 앱 정보(이름·아이콘·standalone·portrait) |
| `sw.js` | Service Worker(앱 설치 요건 + 껍데기 v5 캐시, API는 항상 네트워크 통과) |
| `icons/` | 앱 아이콘 `icon-192.png`, `icon-512.png`, `maskable-192.png`, `maskable-512.png`, `apple-touch-icon.png`, `favicon.png`, 윈도우용 `app.ico`(16·32·48·64·128·256px) |
| `desktop_app.py` | 데스크톱 단독 창 런처(Flask를 빈 포트에 띄우고 pywebview 창으로 엶) — `StellTimes.exe`의 본체 |
| `requirements-desktop.txt` | 데스크톱 실행 파일 빌드용 패키지(`flask`, `requests`, `pywebview`, `pyinstaller`) |
| `build-exe.bat` | 윈도우에서 `StellTimes.exe`를 원클릭으로 빌드하는 스크립트 |
| `.github/workflows/build-windows-exe.yml` | GitHub Actions 윈도우 러너 자동 빌드(Artifact로 `StellTimes.exe` 업로드) |
| `start-windows.bat` | 윈도우용 원클릭 실행 스크립트(브라우저로 엶) |
| `start-mac.command` | 맥용 원클릭 실행 스크립트 |
| `requirements.txt` | 웹 서버용 파이썬 패키지(`flask`, `requests`, `gunicorn`) |
| `Procfile` | Heroku/Railway 등에서 쓰는 실행 명령 |
| `render.yaml` | Render.com 무료 배포 설정(Blueprint, 원클릭: <https://render.com/deploy?repo=https://github.com/bbongae0813-bit/stell-times-app>) |
| `Dockerfile` | 도커로 어디서든 띄울 수 있는 설정 |
| `scripts/make_icons.py` | 아이콘을 다시 만들 때 쓰는 개발용 스크립트(앱 실행에는 필요 없음) |
| `installer/StellTimes.wxs` | Windows `.msi` 설치 파일 정의(WiX v4+ 문법, per-user 설치, 바탕화면·시작 메뉴 바로가기) |
| `installer/build-windows-exe.workflow.yml` | EXE + MSI 둘 다 빌드하는 완성형 GitHub Actions 워크플로(그대로 복사해 `.github/workflows/build-windows-exe.yml`로 사용) |

---

## 1. 컴퓨터에서 바로 켜서 쓰기 (가장 쉬움)

### 준비물: Python 3.10 이상 (처음 한 번만)

- **윈도우**: <https://www.python.org/downloads/> 에서 설치 파일을 받아 실행합니다. 설치 첫 화면의 **“Add python.exe to PATH”** 를 꼭 체크하세요.
- **맥**: 같은 주소에서 macOS용 설치 파일을 받아 실행합니다. (맥에 이미 `python3`가 있으면 그냥 쓰셔도 됩니다.)

### 윈도우

1. 압축을 풀어 둔 폴더에서 **`start-windows.bat`을 더블클릭**합니다.
2. 처음 한 번은 필요한 부품을 자동으로 설치하느라 1~2분 걸립니다.
3. 잠시 뒤 기본 브라우저가 **`http://127.0.0.1:5050/`** 로 저절로 열립니다.
4. 앱을 끄려면 검은 창을 닫거나 `Ctrl+C`를 누릅니다.

> 스크립트가 처음 실행할 때 `.venv` 폴더(전용 파이썬 환경)를 이 폴더 안에 만듭니다. 지워도 다음 실행 때 다시 만들어집니다.

### 맥

1. 압축을 풀어 둔 폴더에서 **`start-mac.command`을 더블클릭**합니다.
2. 처음 한 번은 부품 설치로 1~2분 걸립니다.
3. 잠시 뒤 기본 브라우저가 **`http://127.0.0.1:5050/`** 로 열립니다.
4. “확인되지 않은 개발자” 경고가 뜨면 파일을 **오른쪽 클릭 → 열기**를 한 번 눌러 주시면 됩니다. (또는 터미널에서 `chmod +x start-mac.command`)

### 직접 실행하고 싶다면

```bash
pip install -r requirements.txt
python app.py
# 기본: http://127.0.0.1:5000/  (환경변수 PORT, HOST, AUTO_OPEN 사용 가능)
```

| 환경변수 | 기본값 | 설명 |
| --- | --- | --- |
| `PORT` | `5000` | 서버 포트. 실행 스크립트는 맥의 AirPlay(5000번)와 겹치지 않게 `5050`을 씁니다. |
| `HOST` | `127.0.0.1` (단, `PORT`가 주입된 클라우드에서는 `0.0.0.0`) | 접속을 받을 주소 |
| `AUTO_OPEN` | (없음) | `1`이면 서버가 뜬 뒤 기본 브라우저를 자동으로 엽니다. |
| `DATA_DIR` | 시스템 임시 폴더 | 뉴스·생방송 캐시 SQLite 파일이 저장되는 곳 |
| `STELL_DATA_DIR` | (없음) | `DATA_DIR`이 없을 때 대신 쓰는 캐시 폴더 (Render 등 클라우드용 별칭) |

---

## 2. 무료 서버(Render.com)에 올려서 주소 하나로 어디서나 쓰기

목표: `https://내앱이름.onrender.com` 같은 **주소 하나**만 있으면 폰·회사 PC·집 PC 어디서나 접속하고, 홈 화면에 앱처럼 설치할 수 있게 됩니다. (HTTPS 주소라야 PWA 설치와 APK 변환이 가능합니다.)

준비물: **GitHub 계정**, **Render 계정** (둘 다 무료, 이메일 또는 GitHub 로그인으로 바로 가입).

### 1단계 — GitHub에 이 폴더 올리기

이미 <https://github.com/bbongae0813-bit/stell-times-app> 저장소에 올라가 있으니, 내 저장소로 복사(포크)하거나 그대로 써도 됩니다. 직접 올리는 경우:

1. <https://github.com/new> 에서 새 저장소를 만듭니다. 이름 예: `stell-times-app`, 공개(Public)로 둡니다.
2. 저장소 첫 화면의 **“uploading an existing file”** 링크를 누릅니다.
3. 이 폴더(`stell-times-app`) **안의 파일과 `icons` 폴더**를 전부 끌어다 놓고 **Commit changes**를 누릅니다.
   - `.venv` 폴더는 올리지 마세요(압축 파일에도 들어 있지 않습니다).

> `git`을 쓸 줄 아시면: 폴더에서 `git init` → `git add .` → `git commit -m "first"` → `git branch -M main` → `git remote add origin <저장소 주소>` → `git push -u origin main`.

### 2단계 — Render에 배포하기 (원클릭, 약 3분)

가장 빠른 방법 — 아래 버튼을 누르면 Render Blueprint 화면이 바로 열립니다:

**▶ <https://render.com/deploy?repo=https://github.com/bbongae0813-bit/stell-times-app>**

1. Render 가입/로그인(이메일 또는 GitHub 계정, 무료) 후 저장소 접근을 허용합니다.
2. `render.yaml` 설정이 자동으로 채워집니다 — 서비스 `stell-times`, 무료 플랜, `gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --threads 4 --timeout 60`, 헬스 체크 `/api/health`.
3. **Apply / Deploy**를 누르고 2~3분 기다립니다.

직접 만들고 싶다면: <https://render.com> → **New + → Blueprint** → 이 저장소 선택 → Apply (또는 **New + → Web Service**로 Runtime **Python**, Build Command `pip install -r requirements.txt`, Start Command `gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --threads 4 --timeout 60`, Instance Type **Free**).
4. 배포가 끝나면 화면 위쪽에 **`https://<이름>.onrender.com`** 같은 주소가 나옵니다. 이 주소를 폰·PC 브라우저에 입력하면 됩니다.

> **무료 플랜 참고**
> - 15분쯤 아무도 접속하지 않으면 서버가 잠들고, 다음 첫 접속 때 깨어나는 데 **30~60초** 걸립니다. 한 번 깨어나면 다시 빠릅니다.
> - 무료 플랜은 디스크가 임시 저장소(`/tmp`)라 재배포/재시작 때 캐시가 비워집니다. `render.yaml`은 캐시 폴더로 `STELL_DATA_DIR=/tmp/stell-times`를 넣습니다. 앱이 다시 소식을 받아오면 되므로 사용에는 문제없습니다.
> - 배포 후 `render.yaml`의 `name`을 바꾸면 주소가 그 이름으로 만들어집니다.
> - `app.py`는 `PORT`·`HOST=0.0.0.0` 환경변수를 그대로 받아 쓰고, `/api/health`가 `{"ok": true}`를 돌려줍니다.

### 다른 무료 서버를 쓴다면

`Procfile`과 `Dockerfile`이 들어 있으므로 Railway, Fly.io, Koyeb 같은 Docker/Python 지원 플랫폼에서도 같은 방식으로 띄울 수 있습니다. 이때도 서버가 `PORT`·`HOST=0.0.0.0` 환경변수를 받도록 되어 있습니다.

---

## 3. 폰(안드로이드·아이폰)에 앱처럼 설치하기 — PWA

**HTTPS 주소**(2장의 Render 주소)로 접속할 때 가장 잘 됩니다. (같은 와이파이의 `http://192.168.x.x:5050` 주소는 브라우저 보안 규칙 때문에 앱 설치가 안 될 수 있습니다.)

### 안드로이드 (크롬 · 삼성 인터넷 · 엣지)

1. **크롬(Chrome)** 앱에서 배포 주소를 엽니다.
2. 화면 아래에 뜨는 **1줄 “스텔 타임즈를 홈 화면에 추가…” 안내 바의 [설치]** 버튼을 누르거나, 오른쪽 위 **⋮ (메뉴) → “앱 설치” / “홈 화면에 추가” → “설치”** 를 선택합니다.
   - 헤더의 벨 아이콘(알림 설정) 안에도 **📱 앱으로 설치** 버튼이 있어요. (안내 바를 닫아도 여기서 언제든 설치할 수 있고, 닫은 기억은 `localStorage`에 남습니다.)
   - 메뉴에 항목이 안 보이면 같은 메뉴의 **“PC용 사이트”** 가 꺼져 있는지 확인하고, 페이지를 한 번 새로고침해 보세요.
3. 홈 화면(또는 앱 목록)에 **스텔 타임즈** 달·별 아이콘이 생깁니다. 누르면 주소창 없는 앱 화면으로 열리고, 최근 앱 목록에서도 다른 앱처럼 보입니다.
4. 안드로이드 PWA에서는 **진동**(`navigator.vibrate`)과 **시스템 알림**(Service Worker `showNotification`)이 함께 동작합니다.

> 삼성 인터넷 브라우저도 **메뉴 → “앱 추가” / “홈 화면에 추가”** 로 비슷하게 설치할 수 있습니다. 파이어폭스는 홈 화면에 바로가기만 추가됩니다.

### 아이폰 · 아이패드 (Safari)

Apple 정책상 아이폰은 무료로 만든 `.ipa`를 직접 배포·설치할 수 없습니다. 그래서 아이폰에서는 **Safari의 “홈 화면에 추가”(PWA)** 가 정식 무료 방법이에요.

1. **Safari**로 배포 주소를 엽니다.
2. 화면 아래 **공유 버튼(□↑)** 을 누릅니다.
3. 메뉴를 내려 **“홈 화면에 추가”** 를 누르고 **추가**를 누릅니다.
4. 홈 화면에 생긴 **스텔 타임즈** 아이콘으로 열면 주소창 없는 앱 화면이 됩니다.

> 아이폰 PWA 제약: **진동은 되지 않을 수 있고**, 시스템 알림은 홈 화면에 추가한 뒤 **iOS 16.4 이상**에서만 제한적으로 동작합니다(설정에서 알림 허용 필요). 앱 안에서는 아이폰으로 열면 “공유(□↑) → 홈 화면에 추가” 안내 바가 자동으로 뜹니다.

---

## 4. 컴퓨터(윈도우·맥)에 앱처럼 설치하기 — PWA

크롬이나 엣지로 **로컬 주소(`http://127.0.0.1:5050/`)** 든 **Render HTTPS 주소**든 접속한 뒤:

1. 주소창 오른쪽 끝의 **설치 아이콘(모니터+아래 화살표 모양)** 을 누릅니다.
   - 아이콘이 안 보이면 **주소창 오른쪽의 ⋮/… 메뉴 → “앱 저장” / “앱 설치” / “스텔 타임즈 설치”** 를 선택합니다.
2. 확인 창에서 **설치**를 누릅니다.
3. 바탕화면·시작 메뉴(윈도우) / 응용 프로그램·Launchpad(맥)에 **스텔 타임즈** 앱이 생깁니다.
   - 윈도우에서는 설치 후 작업 표시줄에 고정할 수 있습니다.
   - 앱 창에서도 우클릭 → “작업 표시줄에 고정” 또는 “앱을 바탕화면에 만들기”를 쓸 수 있습니다.

> 컴퓨터에 앱을 설치했는데 서버를 꺼 두면 앱 화면은 열리지만 소식이 없습니다. 늘 켜져 있는 상태로 쓰려면 2장의 Render 주소로 설치하세요.

---

## 5. 진짜 윈도우 실행 파일(`StellTimes.exe`) 만들기

브라우저·파이썬 설치 없이 **더블클릭 한 번으로 주소창 없는 단독 창**이 열리는 윈도우 실행 파일입니다.
`desktop_app.py`가 Flask 서버(`app.py`)를 `127.0.0.1`의 빈 포트에 백그라운드로 띄우고, `pywebview`(Microsoft Edge WebView2)로 제목이 **스텔 타임즈**인 데스크톱 창(1120×780, 최소 380×600, 배경 `#09090f`)을 엽니다. 창을 닫으면 서버도 함께 꺼집니다. 카드·제목·버튼(`target="_blank"` 링크)을 누르면 기본 웹 브라우저에서 열립니다.

> 파일 이름이 `StellTimes.exe`(영문)인 이유: 한글 파일명은 일부 윈도우·PyInstaller 환경에서 오류가 나기 때문입니다. **창 제목·작업 표시줄 이름은 한글 “스텔 타임즈”** 그대로입니다.

### 방법 A — GitHub Actions 로 자동 빌드 (추천)

저장소에 들어 있는 `.github/workflows/build-windows-exe.yml` 이 `main` 브랜치 푸시 또는 수동 실행 때 윈도우 러너로 실행 파일을 만들어 줍니다.

1. GitHub 저장소 → **Actions** 탭 → **Build Windows EXE (StellTimes.exe)** → **Run workflow** 를 누릅니다(푸시하면 자동으로도 돕니다).
2. 4~6분쯤 뒤 실행 기록 페이지 아래쪽 **Artifacts** 에서 **`StellTimes-Windows-exe`** 를 내려받습니다(zip, 보관 30일).
3. zip 을 풀면 `StellTimes.exe` 하나가 나옵니다. 더블클릭하면 바로 열립니다.

- 처음 실행할 때 “Windows의 PC 보호” 창이 뜨면 **추가 정보 → 실행**을 누르세요(서명하지 않은 개인 빌드라서 뜨는 안내입니다).
- 윈도우 10/11 이면 **Microsoft Edge WebView2 Runtime** 이 대부분 이미 깔려 있습니다. 창이 안 뜨면 <https://developer.microsoft.com/microsoft-edge/webview2/> 에서 “Evergreen Bootstrapper”를 설치하세요.

### 방법 B — 내 윈도우 PC에서 직접 빌드

1. Python 3.10 이상이 설치되어 있어야 합니다(1장 준비물과 같음).
2. 이 폴더에서 **`build-exe.bat`을 더블클릭**합니다.
3. `.venv-build` 가상환경 생성 → `requirements-desktop.txt` 설치 → 문법 확인 → PyInstaller 빌드까지 자동으로 진행됩니다(처음엔 몇 분).
4. 완성되면 **`dist\StellTimes.exe`** 가 만들어집니다. 이 파일 하나만 바탕화면 등으로 복사해 쓰면 됩니다.

직접 명령으로 빌드하려면 (폴더 안에서):

```bat
python -m venv .venv-build
.venv-build\Scripts\python.exe -m pip install -r requirements-desktop.txt
.venv-build\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --noconsole --name StellTimes ^
  --icon "icons\app.ico" --add-data "index.html;." --add-data "manifest.json;." --add-data "sw.js;." ^
  --add-data "icons;icons" --collect-all webview --collect-all clr_loader --collect-all pythonnet ^
  --hidden-import clr --hidden-import webview.platforms.winforms --hidden-import webview.platforms.edgechromium ^
  desktop_app.py
```

> 개발 중에는 `pip install -r requirements-desktop.txt` 후 `python desktop_app.py` 로도 같은 창을 띄워 볼 수 있습니다.
> 실행 파일로 돌 때 캐시와 로그는 임시 풀림 폴더가 아니라 `%LOCALAPPDATA%\StellTimes\`(`stell_times_cache.sqlite3`, `desktop.log`)에 저장됩니다. 관심 멤버·읽음 표시 같은 웹 저장소(localStorage)도 `%LOCALAPPDATA%\StellTimes\webview\`에 보관되어 앱을 껐다 켜도 그대로 남습니다.

---

## 6. 진짜 `.apk` 설치 파일로 만드는 법 (PWABuilder)

“Play 스토어에 올리고 싶다” 또는 “APK 파일을 폰으로 직접 보내 설치하고 싶다”는 경우에는 **PWABuilder**라는 무료 공식 도구를 쓰면 됩니다. 우리가 만든 앱은 이미 PWA 요건(manifest·service worker·아이콘)을 갖추고 있어서 **서버 주소만 넣으면** APK 초안을 만들어 줍니다. (아이폰 `.ipa`는 Apple 정책상 무료 직접 배포가 불가능해요 — 아이폰은 3장의 Safari “홈 화면에 추가”를 쓰세요.)

### 순서

1. 먼저 2장대로 Render에 올려서 **HTTPS 주소**(예: `https://stell-times.onrender.com`)를 준비합니다.
   - ⚠️ `127.0.0.1` 같은 내 컴퓨터 주소로는 APK를 만들 수 없습니다. 무조건 인터넷에 공개된 HTTPS 주소여야 합니다.
2. <https://www.pwabuilder.com> 에 접속해 주소를 넣고 **Start**를 누릅니다.
3. 점수가 나오면 **Package For stores** → **Android**를 선택합니다.
4. 패키지 설정에서:
   - **Package ID**: 예 `com.stelltimes.app` (한 번 정하면 바꾸기 어렵습니다)
   - **App name**: `스텔 타임즈`
   - **Version**: `1.0.0`, 신규 서명 키 생성(또는 기존 키 가져오기)
   - 아이콘·시작 화면은 자동으로 채워집니다. 원하면 `icons/`의 512 아이콘으로 바꿔도 됩니다.
5. **Download Package**를 누르면 zip이 받아지며, 그 안에 `.apk`(바로 설치용, **signed** 버전)와 `.aab`(Play 스토어 제출용)가 들어 있습니다.
6. 받은 zip 안의 **서명 키(`.keystore`)와 비밀번호를 반드시 안전하게 보관**하세요. 나중에 앱을 업데이트할 때 같은 키가 있어야 합니다. 잃어버리면 기존 앱을 덮어 업데이트할 수 없고 새 앱으로 다시 올려야 합니다.
7. 폰에 APK를 옮겨 설치할 때는 “출처를 알 수 없는 앱 설치”를 한 번 허용해야 합니다. (Play 스토어에 올리려면 Google Play Console 개발자 계정이 필요하며 무료가 아닙니다 — 2024년 기준 1회 25달러.)

### 장점과 단점

| | 장점 | 단점 |
| --- | --- | --- |
| **PWA 설치 (3·4장)** | 무료, 즉시, 업데이트 자동(서버만 고치면 끝) | 앱스토어에는 안 올라감, 일부 제조사 폰에서 알림 등 기능 제한 |
| **PWABuilder APK** | 앱 목록에 진짜 앱처럼 보이고 APK 파일로 직접 배포 가능 | 배포 주소가 HTTPS여야 함, 서버가 잠들면 앱 첫 화면도 느림, 앱 내용을 고칠 때마다 APK를 다시 만들어 설치해야 함, 서명 키 관리 필요, Play 스토어 배포는 별도 심사·비용 |

> 개인적으로 쓰는 용도라면 **3장의 PWA 홈 화면 설치**가 가장 간편하고 유지비도 들지 않습니다.

---

## 7. 자주 묻는 문제

- **“포트가 이미 사용 중”이라고 나와요** → 다른 프로그램이 5050(또는 5000)번 포트를 쓰고 있습니다. `PORT=5060` 처럼 다른 번호를 지정하거나, 실행 스크립트에서 `set PORT=5060`(윈도우) / `export PORT=5060`(맥)으로 바꿔 실행하세요.
- **브라우저가 안 열려요** → 주소창에 직접 `http://127.0.0.1:5050/` 을 입력하세요. 서버는 검은 창이 켜져 있는 동안만 동작합니다.
- **화면은 뜨는데 소식이 비어 보여요** → 오른쪽 위 새로고침(↻)을 누르거나 잠시 기다려 보세요. 인터넷이 안 되거나 외부 소스(치지직 현황·X RSS·YouTube RSS·스텔라이브 공지)가 잠시 응답하지 않으면, 내장된 기본 소식을 보여 줍니다.
- **Render 첫 접속이 너무 느려요** → 무료 플랜의 잠들기 기능 때문입니다. 자주 쓰신다면 유료 인스턴스나 다른 상시 서버를 쓰시면 해결됩니다.
- **폰에서 “앱 설치” 메뉴가 안 보여요** → HTTPS 주소인지 확인하고, 크롬에서 페이지를 새로고침한 뒤 다시 메뉴를 열어 보세요. 그래도 안 되면 “홈 화면에 추가”로도 바로가기가 만들어집니다(안드로이드). 아이폰은 Safari의 공유(□↑) → “홈 화면에 추가”를 쓰세요.
- **아이폰에서 알림·진동이 안 와요** → Apple 제약으로 진동은 지원되지 않을 수 있고, 시스템 알림은 홈 화면에 추가한 PWA에서 iOS 16.4 이상 + 알림 허용 시에만 제한적으로 동작합니다. 화면 배너·알림음은 그대로 동작해요.
- **검색·관심 멤버·읽음 표시가 기기마다 달라요** → 그 정보는 각 기기의 브라우저 저장공간에 저장되기 때문에 기기끼리 동기화되지는 않습니다.
- **`StellTimes.exe` 를 켰는데 창이 안 떠요** → 먼저 Microsoft Edge WebView2 Runtime 이 설치되어 있는지 확인하세요(위 5장). 실행 기록은 `%LOCALAPPDATA%\StellTimes\desktop.log` 에 남습니다.
- **실행 파일 첫 실행 때 “Windows의 PC 보호”가 떠요** → 서명하지 않은 개인 빌드라서 나오는 안내입니다. **추가 정보 → 실행**을 누르면 됩니다.
- **`.exe` 를 다른 PC로 옮겨도 되나요?** → 네. 윈도우 10/11 이면 `StellTimes.exe` 파일 하나만 복사해 실행하면 됩니다(파이썬 설치 불필요).

---

## 8. 원본과 출처

- 데이터 출처: 스텔 DB(치지직 생방송 현황), teapawt(X RSS), YouTube RSS, 스텔라이브 공식 공지(`stellive.me`), steldatabase(일정).
- 스텔 타임즈는 **팬이 만든 비공식 앱**이며, 스텔라이브 및 각 멤버·치지직·X·YouTube와 공식적인 관련이 없습니다.
- 로컬 캐시는 `DATA_DIR`(기본 시스템 임시 폴더) 아래 `stell_times_cache.sqlite3`에 저장되며, 압축 파일에는 포함되지 않습니다.

---

## 9. API 요약 (참고)

| 경로 | 설명 |
| --- | --- |
| `GET /` | 앱 화면(`index.html`) |
| `GET /manifest.json`, `GET /sw.js`, `GET /icons/<파일>` | PWA 파일과 아이콘 |
| `GET /api/load` | 처음 열 때 전체 내용(멤버·라이브·공지·X·영상·일정) |
| `GET /api/live` | 생방송 현황 + `fetched_at` + 소스 상태 |
| `GET /api/refresh` | 모든 소스를 강제로 다시 확인 |
| `GET /api/health` | 서버 살아 있는지 확인(`{"ok": true}`) |
