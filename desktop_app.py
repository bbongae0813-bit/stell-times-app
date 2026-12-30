# -*- coding: utf-8 -*-
"""스텔 타임즈 (STELL TIMES) — 데스크톱 단독 앱 런처.

`StellTimes.exe`(PyInstaller --onefile --noconsole)와 `python desktop_app.py` 둘 다에서
같은 코드로 동작한다.

  1. Flask 서버(app.py)를 127.0.0.1 의 '비어 있는 포트'에 백그라운드 스레드로 띄운다.
     (werkzeug make_server 에 포트 0 을 넘겨 운영체제가 빈 포트를 고르게 한다)
  2. pywebview 로 주소창·탭 없는 단독 데스크톱 창("스텔 타임즈")을 연다.
     - `target="_blank"` 링크(모든 카드·제목·버튼)는 pywebview 기본 동작으로
       시스템 기본 웹 브라우저에서 열린다(OPEN_EXTERNAL_LINKS_IN_BROWSER).
  3. 창을 닫으면 서버를 깔끔하게 내리고 프로세스를 끝낸다.

PyInstaller --noconsole 환경에서는 sys.stdout / sys.stderr 가 None 이라 print·logging 이
조용히 죽을 수 있다. 그래서 시작하자마자 둘을 로그 파일로 바꿔 끼우고,
파일 로그(%LOCALAPPDATA%\\StellTimes\\desktop.log 등)에 기록한다.
치명적 오류는 윈도우 메시지 상자(MessageBoxW)로도 보여 준다.
"""
from __future__ import annotations

import logging
import os
import socket
import sys
import tempfile
import threading
import time
import urllib.request
from logging.handlers import RotatingFileHandler

APP_TITLE = "스텔 타임즈"
APP_ID = "StellTimes"

# 기본 창 크기: PC 화면에 맞춘 넉넉한 크기(index.html 의 넓은 화면 레이아웃).
WINDOW_WIDTH = 1120
WINDOW_HEIGHT = 780
MIN_SIZE = (380, 600)
BACKGROUND_COLOR = "#09090f"

SERVER_HOST = "127.0.0.1"
READY_TIMEOUT = 12.0
LOG_FILE_NAME = "desktop.log"

# ---------------------------------------------------------------- WebView2 경량화
# webview.start() 전에 WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS 환경변수로 넣는 Chromium 플래그.
# Microsoft WebView2 문서(CreateCoreWebView2EnvironmentWithOptions): 이 환경변수 값이 있으면
# pywebview 가 넘기는 AdditionalBrowserArguments 뒤에 "덧붙는다". 그래서 pywebview 버전과 상관없이 적용된다.
#
# · 배경 통신·자동 구성요소 업데이트·동기화·확장·번역·크래시 리포터 등 숨어서 도는 일을 끈다.
# · V8 힙 상한 128MB / 디스크·미디어 캐시 상한으로 WebView2 프로세스들의 메모리 상한을 낮춘다.
# · 렌더링·외부 링크 열기(pywebview 의 target=_blank → 기본 브라우저)에는 영향 없는 플래그만 고름.
#   (--disable-gpu, --single-process, --disable-renderer-backgrounding 같은 위험한 플래그는 넣지 않음)
WEBVIEW2_FLAGS = " ".join([
    "--disable-background-networking",
    "--disable-background-mode",
    "--disable-component-update",
    "--disable-component-extensions-with-background-pages",
    "--disable-default-apps",
    "--disable-sync",
    "--disable-extensions",
    "--disable-domain-reliability",
    "--disable-client-side-phishing-detection",
    "--disable-breakpad",
    "--metrics-recording-only",
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-features=ElasticOverscroll,Translate,OptimizationHints,OptimizationGuideModelDownloading,"
    "MediaRouter,InterestFeedContentSuggestions,AutofillServerCommunication,msSmartScreenProtection",
    "--js-flags=--max-old-space-size=128",
    "--disk-cache-size=20971520",
    "--media-cache-size=10485760",
])


def _apply_webview2_env():
    """WebView2 프로세스 플래그를 환경변수로 설정한다(사용자가 이미 지정했으면 그것을 존중)."""
    os.environ.setdefault("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", WEBVIEW2_FLAGS)


log = logging.getLogger("stell-times.desktop")

# 127.0.0.1 확인용 요청은 시스템 프록시 설정을 타지 않게 한다.
_DIRECT_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


# ---------------------------------------------------------------- 경로 도우미
def _log_dir():
    """로그·캐시 폴더. app.py 의 DATA_DIR 규칙과 같다."""
    env = os.environ.get("DATA_DIR", "").strip()
    if env:
        return env
    frozen = bool(getattr(sys, "frozen", False)) or bool(getattr(sys, "_MEIPASS", None))
    if not frozen:
        return os.path.join(tempfile.gettempdir(), "stell-times-data")
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA", "").strip() or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    elif sys.platform == "darwin":
        base = os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    else:
        base = os.environ.get("XDG_DATA_HOME", "").strip() or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, APP_ID)


def _icon_path(stapp):
    """창 아이콘(.ico on Windows / .png on Linux). 없으면 None."""
    rdir = getattr(stapp, "RESOURCE_DIR", None) or getattr(stapp, "BASE_DIR", None)
    if not rdir:
        rdir = os.path.dirname(os.path.abspath(__file__))
    name = "app.ico" if os.name == "nt" else "icon-512.png"
    path = os.path.join(rdir, "icons", name)
    return path if os.path.exists(path) else None


# ---------------------------------------------------------------- 로그·스트림
def _ensure_standard_streams(log_dir):
    """--noconsole 로 실행하면 sys.stdout / sys.stderr 가 None 이다.

    None 이면 로그 파일 스트림으로 바꿔 끼워 라이브러리들이 print·logging 할 때
    AttributeError 가 나지 않게 한다. 새로 연 스트림(바꿀 게 없었으면 None)을 돌려준다.
    """
    if sys.stdout is not None and sys.stderr is not None:
        return None
    try:
        os.makedirs(log_dir, exist_ok=True)
        stream = open(
            os.path.join(log_dir, "desktop-stream.log"),
            "a",
            encoding="utf-8",
            errors="replace",
            buffering=1,
        )
    except Exception:
        stream = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = stream
    if sys.stderr is None:
        sys.stderr = stream
    return stream


def _setup_logging(log_dir, console=False):
    """회전 파일 로그(%LOCALAPPDATA%\\StellTimes\\desktop.log) 설정. 로그 파일 경로 반환."""
    os.makedirs(log_dir, exist_ok=True)
    path = os.path.abspath(os.path.join(log_dir, LOG_FILE_NAME))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    def _has(handler_cls):
        return any(type(h) is handler_cls and os.path.abspath(getattr(h, "baseFilename", "")) == path for h in root.handlers)

    if not _has(RotatingFileHandler):
        fh = RotatingFileHandler(path, maxBytes=512 * 1024, backupCount=2, encoding="utf-8")
        fh.setFormatter(fmt)
        fh.setLevel(logging.INFO)
        root.addHandler(fh)
    if console and not any(type(h) is logging.StreamHandler for h in root.handlers):
        sh = logging.StreamHandler(sys.stderr)
        sh.setFormatter(fmt)
        sh.setLevel(logging.INFO)
        root.addHandler(sh)
    # 요청마다 찍히는 werkzeug 로그는 소음이 커서 경고 이상만 남긴다.
    logging.getLogger("werkzeug").setLevel(logging.WARNING)
    return path


# ---------------------------------------------------------------- 로컬 서버
def find_free_port(host=SERVER_HOST):
    """운영체제가 고른 빈 TCP 포트 하나."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind((host, 0))
        return s.getsockname()[1]
    finally:
        s.close()


def _server_port(server):
    for attr in ("server_port", "port"):
        try:
            val = getattr(server, attr, None)
            if isinstance(val, int) and val > 0:
                return val
        except Exception:
            pass
    addr = getattr(server, "server_address", None)
    if isinstance(addr, (tuple, list)) and len(addr) >= 2 and isinstance(addr[1], int):
        return addr[1]
    return 0


def make_local_server(flask_app, host=SERVER_HOST, attempts=5):
    """127.0.0.1 의 빈 포트에 Flask 앱을 받는 werkzeug 서버를 만든다. (server, port) 반환.

    make_server 에 포트 0 을 주면 운영체제가 빈 포트를 골라 준다(바인딩 후 실제 번호 확인).
    그래도 번호를 못 읽으면 socket 으로 빈 포트를 하나 고른 뒤 그 번호로 다시 시도한다.
    """
    from werkzeug.serving import make_server

    last_err = None
    for _ in range(attempts):
        try:
            server = make_server(host, 0, flask_app, threaded=True)
            port = _server_port(server)
            if port > 0:
                return server, port
            try:
                server.server_close()
            except Exception:
                pass
        except OSError as e:
            last_err = e
            time.sleep(0.1)
    for _ in range(attempts):
        port = find_free_port(host)
        try:
            server = make_server(host, port, flask_app, threaded=True)
            return server, port
        except OSError as e:
            last_err = e
            time.sleep(0.1)
    raise RuntimeError("로컬 서버를 열 포트를 찾지 못했어요: %s" % (last_err,))


def wait_until_ready(base_url, timeout=READY_TIMEOUT, path="/api/health"):
    """서버가 /api/health 에 답할 때까지 잠깐 기다린다."""
    deadline = time.time() + timeout
    url = base_url.rstrip("/") + path
    last = None
    while time.time() < deadline:
        try:
            with _DIRECT_OPENER.open(url, timeout=1.0) as resp:
                if getattr(resp, "status", 200) == 200:
                    return True
        except Exception as e:  # noqa: BLE001
            last = e
        time.sleep(0.1)
    log.warning("서버가 준비되기를 기다리다 시간이 지났어요: %s", last)
    return False


# ---------------------------------------------------------------- 데스크톱 창
def open_window(url, icon_path=None, debug=False, storage_path=None):
    """pywebview 단독 창을 연다. 창이 닫힐 때까지 돌아오지 않는다."""
    # 창을 만들기 전에 WebView2 플래그를 환경변수에 넣는다.
    _apply_webview2_env()
    import webview

    try:
        # target="_blank" 링크를 시스템 기본 브라우저로 (pywebview 기본값이지만 명시)
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    except Exception:
        pass

    webview.create_window(
        APP_TITLE,
        url,
        width=WINDOW_WIDTH,
        height=WINDOW_HEIGHT,
        min_size=MIN_SIZE,
        background_color=BACKGROUND_COLOR,
        text_select=True,
        confirm_close=False,
    )

    start_kwargs = {"debug": bool(debug)}
    if icon_path and os.path.exists(icon_path):
        start_kwargs["icon"] = icon_path
    # 관심 멤버·읽음 표시(localStorage)가 앱을 껐다 켜도 남도록 비공개 모드를 끄고
    # 웹뷰 데이터 폴더를 사용자 폴더(%LOCALAPPDATA%\\StellTimes\\webview) 안에 둔다.
    if storage_path:
        try:
            os.makedirs(storage_path, exist_ok=True)
            start_kwargs["private_mode"] = False
            start_kwargs["storage_path"] = storage_path
        except OSError:
            log.warning("웹뷰 저장 폴더를 만들지 못해 기본 모드로 엽니다: %s", storage_path)
    try:
        webview.start(**start_kwargs)
    except TypeError as e:
        # 아주 오래된 pywebview 는 icon·storage_path 인자를 모를 수 있다.
        log.warning("webview.start(%s) 인자 오류, 기본 인자로 다시 시도합니다: %s", sorted(start_kwargs), e)
        for kw in ({"debug": bool(debug)}, {}):
            try:
                webview.start(**kw)
                return
            except TypeError:
                continue
        raise


def _fatal_dialog(text):
    """치명적 오류를 윈도우 메시지 상자로 보여 준다(콘솔이 없어도)."""
    try:
        if os.name == "nt":
            import ctypes

            ctypes.windll.user32.MessageBoxW(0, str(text), APP_TITLE, 0x10)  # MB_ICONERROR
            return
    except Exception:
        pass
    try:
        print(text, file=sys.stderr)
    except Exception:
        pass


# ---------------------------------------------------------------- 진입점
def main(argv=None):
    log_dir = _log_dir()
    had_console = sys.stdout is not None and sys.stderr is not None
    stream = _ensure_standard_streams(log_dir)
    try:
        log_path = _setup_logging(log_dir, console=had_console)
    except Exception:
        log_path = None
    log.info(
        "==== 스텔 타임즈 데스크톱 앱 시작 (frozen=%s, python=%s) ====",
        getattr(sys, "frozen", False),
        sys.version.split()[0],
    )
    _apply_webview2_env()
    log.info("WebView2 플래그: %s", os.environ.get("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", ""))

    server = None
    try:
        import app as stapp  # 같은 폴더의 Flask 서버 (PyInstaller 로 함께 묶임)

        icon_path = _icon_path(stapp)
        log.info("RESOURCE_DIR=%s DATA_DIR=%s icon=%s", stapp.RESOURCE_DIR, stapp.DATA_DIR, icon_path)

        server, port = make_local_server(stapp.app, SERVER_HOST)
        base_url = "http://%s:%d/" % (SERVER_HOST, port)
        threading.Thread(
            target=server.serve_forever,
            kwargs={"poll_interval": 0.5},
            name="stell-times-http",
            daemon=True,
        ).start()
        log.info("로컬 서버 시작: %s", base_url)

        ready = wait_until_ready(base_url)
        log.info("서버 준비 완료=%s", ready)

        try:
            import webview  # noqa: F401
        except Exception as e:  # noqa: BLE001
            raise RuntimeError(
                "데스크톱 창(pywebview)을 불러오지 못했어요. "
                "윈도우에서는 Microsoft Edge WebView2 Runtime 이 필요합니다.\n(%s: %s)"
                % (type(e).__name__, e)
            ) from e

        debug = os.environ.get("STELL_DESKTOP_DEBUG", "").strip().lower() in ("1", "true", "yes")
        storage_path = os.path.join(stapp.DATA_DIR, "webview")
        open_window(base_url, icon_path=icon_path, debug=debug, storage_path=storage_path)
        log.info("창이 닫혔습니다. 서버를 정리합니다.")
        return 0
    except KeyboardInterrupt:
        log.info("Ctrl+C 로 종료합니다.")
        return 0
    except Exception as e:  # noqa: BLE001
        log.exception("스텔 타임즈를 실행하지 못했어요")
        _fatal_dialog(
            "스텔 타임즈를 열지 못했어요.\n\n%s: %s\n\n자세한 기록: %s"
            % (type(e).__name__, e, log_path or log_dir)
        )
        return 1
    finally:
        if server is not None:
            try:
                server.shutdown()
                server.server_close()
            except Exception:
                log.debug("서버 정리 중 오류", exc_info=True)
        if stream is not None:
            try:
                stream.flush()
            except Exception:
                pass


if __name__ == "__main__":
    sys.exit(main())
