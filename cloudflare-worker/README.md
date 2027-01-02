# 스텔 타임즈 — Cloudflare Workers 실시간 라이브 + 백그라운드 푸시(Web Push) 설정 가이드

스텔 타임즈 모바일 웹앱(GitHub Pages `/app/`)에 **1~2초 안에 뜨는 실시간 라이브 현황**과
**폰 화면을 꺼 둔 상태에서도 오는 알림·진동(백그라운드 푸시)**을 붙이기 위한 무료 서버입니다.
Cloudflare Workers 무료 플랜 + KV + Cron Trigger(2분마다) 만으로 돌아가며, 따로 컴퓨터를 켜 둘 필요가 없습니다.

- `worker.js` — Worker 본체 (외부 npm 패키지 0개, Cloudflare 내장 Web Crypto 로 VAPID ES256 + aes128gcm 암호화)
- `generate_vapid.py` — VAPID(P-256) 키쌍을 내 컴퓨터에서 만드는 도우미 (키는 화면에만 출력, 파일 저장 안 함)
- `wrangler.toml` — `wrangler deploy` 로 올릴 때 쓰는 설정 (대시보드만 쓸 거면 없어도 됨)

> ⚠️ **가장 중요**: `VAPID_PRIVATE_KEY`(비공개키)는 절대 이 저장소(공개 GitHub)에 커밋하지 마세요.
> 비공개키는 Cloudflare 대시보드의 **Secret** 에만 넣습니다. 이 저장소에는 키가 한 개도 들어 있지 않습니다.

---

## 딱 3줄 요약

1. `python cloudflare-worker/generate_vapid.py` → 나온 세 값(공개키·비공개키·메일 주소)을 Cloudflare Worker Settings 에 넣고, KV `STELL_KV` 와 Cron `*/2 * * * *` 를 붙인 뒤 `worker.js` 를 붙여 넣어 배포.
2. `https://stell-times-push.<내서브도메인>.workers.dev/health` 가 `{"ok":true,...}` 를 돌려주면 성공.
3. 그 Worker 주소를 피클에게 알려주기 → `scripts/build_mobile_site.py` 의 `PUSH_API_BASE` 한 줄만 바꿔 모바일 앱을 다시 배포하면 끝.

---

## 준비물

- **Cloudflare 무료 계정** — <https://dash.cloudflare.com/sign-up> (카드 등록 없이 무료 플랜)
- **Python 3.10 이상** (VAPID 키를 만들 때만) — 이미 스텔 타임즈를 쓰고 있다면 준비돼 있음. `cryptography` 패키지가 없어도 `openssl` 명령으로 대신 만듭니다.
- 휴대폰은 **크롬(안드로이드)** 또는 **홈 화면에 추가한 PWA(아이폰 iOS 16.4+)** 에서 백그라운드 푸시가 동작합니다.

---

## 1단계 — VAPID 키쌍 만들기 (내 컴퓨터에서 1초)

저장소 폴더에서:

```bash
python cloudflare-worker/generate_vapid.py --subject mailto:내메일@example.com
```

출력 예시(값은 매번 새로 만들어집니다):

```
VAPID_PUBLIC_KEY  = BEl6... (약 87자, 0x04 로 시작하는 65바이트)
VAPID_PRIVATE_KEY = xYz1... (약 43자, 32바이트)
VAPID_SUBJECT     = mailto:내메일@example.com
```

- `VAPID_SUBJECT` 는 본인 메일 주소(`mailto:...`)나 본인 사이트(`https://...`) 아무거나 됩니다. (푸시 서비스가 문제 발생 시 연락할 곳)
- 이 값을 메신저·메모장 등 **사적인 곳**에 잠깐 복사해 둡니다. GitHub 이슈/커밋/공개 채팅에는 붙이지 마세요.
- `--json` 을 붙이면 JSON 한 줄로, `--subject` 를 안 주면 예시 주소로 나옵니다.

---

## 2단계 — Cloudflare 에서 Worker 만들기 (대시보드, 5분)

1. <https://dash.cloudflare.com> 로그인 → 왼쪽 **Workers & Pages** → **Create** → **Create Worker**.
2. 이름을 `stell-times-push` 로 정하고 **Deploy**.
3. **Edit code** 버튼을 눌러 편집기를 연 뒤, 왼쪽 코드(`worker.js` 내용)를 **전부 지우고** 이 저장소의
   [`cloudflare-worker/worker.js`](./worker.js) 전체를 그대로 붙여 넣습니다.
4. 오른쪽 위 **Deploy** 로 저장합니다.

> 명령어로 올리는 게 편하면: `npm i -g wrangler` → `wrangler login` → `wrangler deploy` (아래 6단계의 `wrangler.toml` 안내 참고).

---

## 3단계 — KV 네임스페이스 `STELL_KV` 만들고 연결하기

구독(기기 알림 주소)과 마지막 방송 상태를 저장할 KV 가 필요합니다.

1. Cloudflare 대시보드 왼쪽 **Workers & Pages → KV** → **Create a namespace** → 이름 `STELL_KV` 로 만들기.
2. 다시 `stell-times-push` Worker 화면 → **Settings → Bindings** → **Add → KV namespace**.
   - **Variable name**: `STELL_KV` (정확히 이 이름!)
   - **KV namespace**: 방금 만든 `STELL_KV`
3. 저장합니다.

---

## 4단계 — 환경변수/Secret 등록 (VAPID)

`stell-times-push` Worker → **Settings → Variables and Secrets → Add** 에서 아래 세 개를 등록합니다.

| 이름 | 값 | 종류 |
|---|---|---|
| `VAPID_PUBLIC_KEY` | 1단계에서 나온 공개키 | Text |
| `VAPID_PRIVATE_KEY` | 1단계에서 나온 비공개키 | **Secret** (Type: Secret) — 커밋 금지! |
| `VAPID_SUBJECT` | `mailto:내메일@example.com` 또는 `https://내주소` | Text |

저장 후 **Deploy** 로 반영합니다.

---

## 5단계 — Cron Trigger (2분마다 새 생방송 감시)

1. `stell-times-push` Worker → **Settings → Trigger Events (Cron Triggers)** → **Add Cron Trigger**.
2. Cron 식: `*/2 * * * *`  (2분마다 실행 → 16개 채널을 확인해 새로 방송을 켠 멤버가 있으면 구독 기기에 푸시 발송)
3. 저장합니다.

> 첫 실행은 **기준선만 저장**하고 알림을 보내지 않습니다(이미 켜져 있던 방송으로 알림이 쏟아지지 않게).
> 그다음 실행부터 새로 `live` 가 된 방송만 알립니다.
> 무료 플랜 한도: Workers 10만 요청/일, Cron 5개, KV 읽기 10만/일·쓰기 1,000/일. 2분 Cron(하루 720회) + 채널 16개 조회(하루 약 11,520회)로 충분히 여유 있습니다.

---

## 6단계 — 잘 돌아가는지 확인

브라우저 주소창에 아래를 차례로 열어 봅니다. (`<내서브도메인>` 은 본인 Worker 주소)

| 주소 | 기대 결과 |
|---|---|
| `https://stell-times-push.<내서브도메인>.workers.dev/health` | `{"ok":true,"service":"stell-times-push","configured":{"kv":true,"vapid":true},...}` |
| `https://stell-times-push.<내서브도메인>.workers.dev/api/live` | `live.items` 에 16명, 방송 중이면 `"live":true` 와 `"url":"https://chzzk.naver.com/live/<32자리 channelId>"` |
| `https://stell-times-push.<내서브도메인>.workers.dev/api/vapid-public-key` | `{"ok":true,"publicKey":"BEl6..."}` |

- `configured.kv` 가 `false` 면 3단계(KV 바인딩 이름 `STELL_KV`)를 확인하세요.
- `configured.vapid` 가 `false` 면 4단계(VAPID 공개키·비공개키)를 확인하세요.

### wrangler 로 올리는 경우 (선택)

```bash
cd cloudflare-worker
npm i -g wrangler
wrangler login
wrangler kv namespace create STELL_KV      # 출력된 id 를 wrangler.toml 의 [[kv_namespaces]] 주석 해제 후 입력
wrangler secret put VAPID_PRIVATE_KEY      # 실행 후 비공개키 붙여 넣기
wrangler secret put VAPID_SUBJECT
wrangler deploy
```

`wrangler.toml` 에는 `name = "stell-times-push"`, `main = "worker.js"`, `compatibility_date`, `[triggers] crons = ["*/2 * * * *"]` 가 들어 있고, KV 바인딩(`STELL_KV`) 부분은 주석으로 안내돼 있습니다.

---

## 7단계 — 스텔 타임즈 모바일 앱에 연결

1. 6단계에서 확인한 Worker 주소(`https://stell-times-push.<내서브도메인>.workers.dev`, 끝 `/` 없이)를 **피클에게 알려주기**.
2. 피클이 `scripts/build_mobile_site.py` 의 아래 한 줄만 바꿔 모바일 앱을 다시 빌드·배포합니다:

   ```python
   PUSH_API_BASE = ""   # ← 여기에 Worker 주소를 넣으면 즉시 켜짐
   ```

   (기본값 `""` 은 기존 정적 모드 100% 그대로 — Worker 주소를 넣기 전에는 아무 것도 바뀌지 않습니다.)
3. 폰에서 스텔 타임즈 앱(https://bbongae0813-bit.github.io/stell-times-app/app/)을 새로고침 → 우측 상단 **알림(🔔) 설정** 시트 열기:
   - **백그라운드 푸시(화면 꺼도 알림)** 토글을 켜고 알림 권한을 허용
   - **🔔 테스트 푸시** 버튼을 눌러 알림이 오는지 확인
   - 폰 화면을 끈 뒤, 방송을 켜면(또는 2분 안에 Cron 이 감지하면) 알림 + 진동이 옵니다.

> 아이폰은 **홈 화면에 추가한 PWA**에서만 백그라운드 푸시가 동작합니다(사파리 탭 상태로는 제한).
> 알림 권한을 한 번 거부하면 브라우저 사이트 설정에서 직접 허용으로 바꿔야 합니다.

---

## 동작 방식 (참고)

| 경로 | 설명 |
|---|---|
| `GET /` · `GET /health` | 상태 + 설정 여부(`kv`, `vapid`) |
| `GET /api/live` | 16개 채널 치지직 `polling/v2/channels/{channelId}/live-status` 병렬 조회. 20초 메모리 캐시. 응답은 `/app/data/live.json` 과 같은 모양(`fetched_at`, `live.available`, `live.items`). 링크는 항상 32자리 `channelId` |
| `GET /api/vapid-public-key` | `env.VAPID_PUBLIC_KEY` 반환 |
| `POST /api/subscribe` | `{ subscription: { endpoint, keys: { p256dh, auth } }, members: ["all"] }` (members 생략 시 `["all"]`) → KV `sub:<endpoint SHA-256>` 에 저장 |
| `POST /api/unsubscribe` | `{ endpoint }` (또는 `{ subscription: { endpoint } }`) → KV 에서 삭제 |
| `POST /api/test-push` | `{ subscription }` 또는 `{ endpoint }` 로 즉시 테스트 푸시(`스텔 타임즈 테스트 알림`, 진동·클릭 URL 포함) |
| Cron `*/2 * * * *` | 16개 채널 상태를 KV `last_live_state` 와 비교 → 새로 방송한 멤버를 구독한 기기에 Web Push 발송. 푸시 서비스가 `404/410` 을 주면 만료된 구독을 KV 에서 자동 삭제 |

- **CORS**: `https://bbongae0813-bit.github.io` 와 `http://localhost:*` / `http://127.0.0.1:*` 만 허용(`OPTIONS` 프리플라이트 포함).
- **보안**: 구독 endpoint 는 알려진 푸시 서비스 호스트(FCM·Mozilla·Apple·Windows WNS·Samsung)만 허용해 다른 주소로의 요청(SSRF)을 막습니다.
- **Web Push 암호화**: VAPID ES256 JWT(RFC 8292) + `aes128gcm`(RFC 8291/8188)을 Cloudflare 내장 Web Crypto(`crypto.subtle`)만으로 처리합니다.
- **일시 오류**: 치지직 조회가 일부 실패한 채널은 직전 상태를 유지해 거짓 종료·중복 알림을 막습니다.

---

## 자주 겪는 문제

- **`configured.kv: false`** → KV 바인딩의 Variable name 이 `STELL_KV` 인지 확인(대소문자 구분).
- **`configured.vapid: false`** → `VAPID_PUBLIC_KEY` 와 `VAPID_PRIVATE_KEY` 둘 다 등록됐는지 확인.
- **테스트 푸시가 실패(410 subscription_gone)** → 브라우저 구독이 바뀐 것. 앱에서 백그라운드 푸시를 껐다가 다시 켜면 새 구독이 저장됩니다.
- **폰에서 토글을 켰는데 알림이 안 옴** → 시스템 설정에서 브라우저(또는 홈 화면 앱) 알림이 허용인지, 배터리 절전이 앱을 막지 않는지 확인하세요. 안드로이드 크롬은 앱(탭)을 완전히 닫아도 백그라운드 푸시가 옵니다.
- **`/api/live` 가 502** → 치지직 API가 일시적으로 응답하지 않는 경우입니다. 앱은 자동으로 기존 `data/live.json` 으로 폴백하므로 화면은 그대로 보입니다.
- **Cron 이 안 도는 것 같음** → Worker → Settings → Trigger Events 에서 `*/2 * * * *` 가 저장됐는지, Deploy 를 눌렀는지 확인. 첫 실행은 기준선만 저장합니다.
- **비공개키를 실수로 커밋함** → 즉시 `generate_vapid.py` 로 새 키를 만들어 Cloudflare 에 교체하고, 구독 기기는 앱에서 푸시를 껐다 켜세요.
