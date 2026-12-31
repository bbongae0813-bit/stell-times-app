#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""스텔 타임즈 — 정적 피드 내보내기 (서버 없는 GitHub Pages 모바일 웹앱용).

기존 Flask 앱(app.py)의 수집 함수를 그대로 재사용해, 서버 없이도 GitHub Pages 에서
바로 읽을 수 있는 JSON 파일들을 만든다.

  data/load.json        ← /api/load  와 호환  (version, static_mode, generated_at 포함)
  data/live.json        ← /api/live  와 호환
  data/clips-now.json   ← /api/clips?period=now
  data/clips-day.json   ← /api/clips?period=day
  data/clips-week.json  ← /api/clips?period=week
  data/clips-year.json  ← /api/clips?period=year

static_mode 에서는 외부 이미지가 `/api/img?url=...` 프록시를 거치지 않고
치지직/유튜브 공개 HTTPS CDN 주소(nng-phinf.pstatic.net, livecloud-thumb.akamaized.net,
i.ytimg.com …)를 그대로 쓰도록 후처리한다. 리사이즈 파라미터(?type=w160 / ?type=w480)는 유지.

사용법:
  python scripts/export_static_feed.py                 # 기본 출력: mobile-site/data
  python scripts/export_static_feed.py --out mobile-site/data --budget 90
  python scripts/export_static_feed.py --no-clips      # 핫클립 제외(빠른 확인용)
"""
import argparse
import importlib.util
import json
import os
import sys
import tempfile
import time
import urllib.parse
from datetime import datetime

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLIP_PERIODS = ("now", "day", "week", "year")
CLIP_FILE = {"now": "clips-now.json", "day": "clips-day.json",
             "week": "clips-week.json", "year": "clips-year.json"}


def _load_app():
    """app.py 를 모듈로 불러온다(서버를 띄우지 않는다).

    캐시(SQLite)는 임시 폴더에 새로 만들어, 매 실행이 실제 최신 데이터를 받아오게 한다.
    DATA_DIR 이 이미 지정돼 있으면 그곳을 쓴다.
    """
    if not os.environ.get("DATA_DIR", "").strip() and not os.environ.get("STELL_DATA_DIR", "").strip():
        os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="stell-times-export-")
    spec = importlib.util.spec_from_file_location("stell_times_app", os.path.join(REPO_ROOT, "app.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["stell_times_app"] = mod
    spec.loader.exec_module(mod)
    return mod


def _static_image_url(url, app_mod):
    """이미지 주소를 프록시 없는 공개 HTTPS CDN 주소로 바꾼다."""
    if not isinstance(url, str) or not url:
        return url
    u = url.strip()
    if "/api/img?url=" in u:
        try:
            q = urllib.parse.urlsplit(u).query
            target = urllib.parse.parse_qs(q).get("url", [""])[0]
            if target:
                u = target
        except Exception:
            pass
    if u.startswith("http://"):
        try:
            host = (urllib.parse.urlsplit(u).hostname or "").lower()
        except Exception:
            host = ""
        if host in app_mod.IMG_ALLOW_HOSTS or any(host.endswith(s) for s in app_mod.IMG_ALLOW_SUFFIX):
            u = "https://" + u[len("http://"):]
    return u


def _to_static_images(obj, app_mod):
    """dict/list 를 돌며 /api/img 프록시 주소를 원본 CDN 주소로 바꾼다(제자리 수정)."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, str) and ("/api/img?url=" in v or v.startswith("http://")):
                obj[k] = _static_image_url(v, app_mod)
            elif isinstance(v, (dict, list)):
                _to_static_images(v, app_mod)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            if isinstance(v, str) and ("/api/img?url=" in v or v.startswith("http://")):
                obj[i] = _static_image_url(v, app_mod)
            elif isinstance(v, (dict, list)):
                _to_static_images(v, app_mod)
    return obj


def _retry_failed(app_mod, states, attempts=5, pause=1.0):
    """이번 실행에서 실패(timeout·503 등)한 소스만 몇 번 더 새로 받아 본다.

    실패한 소스는 app.py 의 FAIL_RETRY(75초) 안에는 다시 시도하지 않으므로,
    정적 내보내기에서는 오래된 시드/캐시로 굳지 않도록 여기서 직접 한 번 더 부른다.
    유튜브 RSS 는 병렬로 몰아 칠 때 일시적으로 503 을 주는 일이 있어,
    재시도는 연결을 새로 맺고(새 Session) 잠깐 쉬었다가 차례로 부른다.
    """
    specs = app_mod._specs()
    import random
    import requests
    old_session = app_mod._HTTP
    failed = [name for name, st in states.items() if st == "fail" and name in specs]
    if not failed:
        return states
    for name in failed:
        fn = specs[name][0]
        for i in range(attempts):
            try:
                app_mod._HTTP = requests.Session()   # 새 연결로 시도
                app_mod._write_ok(name, fn())
                states[name] = "live"
                break
            except Exception as e:  # noqa: BLE001
                print("[retry %d/%d] %s: %s: %s" % (i + 1, attempts, name, type(e).__name__, str(e)[:120]), file=sys.stderr)
                time.sleep(pause + random.uniform(0.2, 0.9) + i * 0.6)
    app_mod._HTTP = old_session
    return states


def _write_json(path, obj):
    data = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(data)
    return len(data.encode("utf-8"))


def main():
    ap = argparse.ArgumentParser(description="스텔 타임즈 정적 JSON 피드 내보내기")
    ap.add_argument("--out", default=os.path.join("mobile-site", "data"),
                    help="출력 폴더 (기본: mobile-site/data)")
    ap.add_argument("--budget", type=float, default=90.0,
                    help="뉴스·X·유튜브·프로필·라이브 수집을 기다리는 최대 초 (기본 90)")
    ap.add_argument("--no-clips", action="store_true", help="핫클립(clips-*.json)은 만들지 않는다")
    ap.add_argument("--json", action="store_true", help="요약을 JSON 한 줄로 출력")
    args = ap.parse_args()

    out_dir = args.out if os.path.isabs(args.out) else os.path.join(REPO_ROOT, args.out)
    os.makedirs(out_dir, exist_ok=True)

    A = _load_app()
    t0 = time.time()

    # 1) 모든 소스(라이브·공지·공식/멤버 X·공식/멤버 유튜브·일정·치지직 프로필 16명)를 병렬로 새로 받는다.
    states = A.ensure(force_all=True, budget=args.budget)
    if any(v == "fail" for v in states.values()):
        states = _retry_failed(A, states)
    rows = A._read_all()

    def iso_now():
        return datetime.now(A.KST).isoformat(timespec="seconds")

    now_ms = int(time.time() * 1000)

    # 2) load.json — /api/load 호환
    payload = A.build_payload()
    payload["version"] = A.APP_VERSION
    payload["static_mode"] = True
    payload["generated_at"] = iso_now()
    payload["generated_at_ms"] = now_ms
    payload["fetched_at"] = now_ms
    _to_static_images(payload, A)
    sizes = {}
    sizes["load.json"] = _write_json(os.path.join(out_dir, "load.json"), payload)

    # 3) live.json — /api/live 호환
    live_row = rows.get("live")
    live_checked_at = (int(live_row["data_at"] * 1000) if live_row and live_row.get("data_at") else None)
    live_doc = {
        "version": A.APP_VERSION,
        "static_mode": True,
        "generated_at": iso_now(),
        "fetched_at": now_ms,
        "live_checked_at": live_checked_at,
        "live": A._live_block(rows),
        "feed_stale": False,
        "sources": A._summary(states),
    }
    _to_static_images(live_doc, A)
    sizes["live.json"] = _write_json(os.path.join(out_dir, "live.json"), live_doc)

    # 4) clips-<period>.json — /api/clips?period=<p> 호환
    clip_counts = {}
    if not args.no_clips:
        try:
            A._ensure_chzzk_pool_table(force=True)   # 치지직 클립 풀은 한 번만 받아 표에 저장
        except Exception as e:  # noqa: BLE001
            print("[warn] 치지직 클립 풀 수집 실패: %s" % e, file=sys.stderr)
        for period in CLIP_PERIODS:
            try:
                res = A.build_clips(period, force=False)   # 유튜브 검색은 기간별 캐시가 없어 새로 받음
                cc = res.get("counts") or {}
                if not cc.get("youtube") or not cc.get("chzzk"):
                    # 한쪽 출처가 비면 한 번 더 강제로 받아 본다(유튜브 검색 일시 실패·클립 풀 누락 대비)
                    res2 = A.build_clips(period, force=True)
                    if (res2.get("counts") or {}).get("total", 0) >= cc.get("total", 0):
                        res = res2
            except Exception as e:  # noqa: BLE001
                print("[warn] clips %s 실패: %s" % (period, e), file=sys.stderr)
                res = {"period": period, "fetched_at": now_ms, "items": [], "counts": {"youtube": 0, "chzzk": 0, "total": 0}, "stale": True}
            res["version"] = A.APP_VERSION
            res["static_mode"] = True
            res["generated_at"] = iso_now()
            res.setdefault("fetched_at", now_ms)
            _to_static_images(res, A)
            name = CLIP_FILE[period]
            sizes[name] = _write_json(os.path.join(out_dir, name), res)
            clip_counts[period] = res.get("counts") or {"total": len(res.get("items") or [])}

    # 5) 요약
    x_members = sum(1 for k, v in states.items() if k.startswith("x:m:") and v == "live")
    yt_members = sum(1 for k, v in states.items() if k.startswith("yt:m:") and v == "live")
    live_items = payload.get("live", {}).get("items", [])
    summary = {
        "out": out_dir,
        "generated_at": payload["generated_at"],
        "version": payload["version"],
        "seconds": round(time.time() - t0, 1),
        "sources": states,
        "counts": {
            "members": len(payload.get("members") or []),
            "avatars": len([v for v in (payload.get("avatars") or {}).values() if v]),
            "live_available": bool(payload.get("live", {}).get("available")),
            "live_items": len(live_items),
            "live_onair": sum(1 for i in live_items if i.get("live")),
            "news": len(payload.get("news") or []),
            "x": len(payload.get("x") or []),
            "videos": len(payload.get("videos") or []),
            "events": len(payload.get("events") or []),
            "x_member_sources": x_members,
            "yt_member_sources": yt_members,
            "clips": clip_counts,
        },
        "file_bytes": sizes,
    }
    if args.json:
        print(json.dumps(summary, ensure_ascii=False))
    else:
        print("스텔 타임즈 정적 피드 내보내기 완료 · %s · %.1f초" % (out_dir, summary["seconds"]))
        c = summary["counts"]
        print("  멤버 %d (프로필 %d) · 라이브 %s (%d명 중 방송중 %d) · 공지 %d · X %d · 유튜브 %d · 일정 %d"
              % (c["members"], c["avatars"], "ok" if c["live_available"] else "없음", c["live_items"], c["live_onair"],
                 c["news"], c["x"], c["videos"], c["events"]))
        for p, cc in clip_counts.items():
            print("  clips-%-4s 유튜브 %d · 치지직 %d · 합계 %d" % (p, cc.get("youtube", 0), cc.get("chzzk", 0), cc.get("total", 0)))
        for name, n in sorted(sizes.items()):
            print("  %-16s %7.1f KB" % (name, n / 1024.0))

    if args.json:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
