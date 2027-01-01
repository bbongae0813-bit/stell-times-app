# -*- coding: utf-8 -*-
"""스텔 타임즈 v1.2.2 PC 가로 스크롤(휠·드래그·‹ › 화살표·얇은 스크롤바) 정적 점검 테스트.

  python3 -m unittest discover -s tests -v

검증 항목
  1) overflow-x:auto/scroll 인 모든 가로 스크롤 영역(.rail · .chiprow)이 HS_SEL 에 들어 있다
  2) 마우스 휠(deltaY) → 가로 스크롤 + 끝에 닿으면 preventDefault 를 풀어 페이지 세로 스크롤로 넘김
  3) 마우스 왼쪽 버튼 드래그(6px 이상) + click 캡처 단계 차단 + grab/grabbing 커서
  4) PC(@media hover:hover + pointer:fine) 전용 ‹ › 화살표 버튼 + smooth 스크롤 + 끝에서 disabled
  5) PC 전용 얇은(6px) 스크롤바 + v1.1.1 원칙(새 CSS 에 backdrop-filter/blur 없음) 유지
  6) 모바일 웹앱(mobile-site)이 최신 index.html 로 재빌드되어 같은 기능을 갖는다
  7) 버전·캐시(v1.2.2 / stell-times-shell-v6 / stell-times-mobile-v4) 및 기존 보안·다크고정·12시간제 유지
"""
import os
import re
import shutil
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

INDEX_PATH = os.path.join(REPO_ROOT, "index.html")
MOBILE_INDEX_PATH = os.path.join(REPO_ROOT, "mobile-site", "index.html")


def _read(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def _style(html):
    m = re.search(r"<style>(.*?)</style>", html, re.S)
    assert m, "style block not found"
    return m.group(1)


def _scripts(html):
    return re.findall(r"<script(?:\s[^>]*)?>(.*?)</script>", html, re.S)


class PcHorizontalScrollTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = _read(INDEX_PATH)
        cls.mobile = _read(MOBILE_INDEX_PATH)

    # ── 1) 전수 조사: 가로 스크롤 영역을 하나도 빠짐없이 연결 ───────────────
    def _horizontal_selectors(self, html):
        sels = set()
        for m in re.finditer(r"([^{}]+)\{([^{}]*overflow-x\s*:\s*(?:auto|scroll)[^{}]*)\}", _style(html)):
            sel = re.sub(r"/\*.*?\*/", "", m.group(1), flags=re.S).strip()
            for part in sel.split(","):
                sels.add(part.strip())
        return sels

    def test_every_horizontal_container_is_covered(self):
        for name, html in (("index.html", self.index), ("mobile-site/index.html", self.mobile)):
            sels = self._horizontal_selectors(html)
            self.assertEqual(sels, {".rail", ".chiprow"}, name)
            m = re.search(r"var HS_SEL = '([^']+)';", html)
            self.assertIsNotNone(m, name)
            hs = [s.strip() for s in m.group(1).split(",")]
            for s in sels:
                self.assertIn(s, hs, "%s: %s 가 HS_SEL 에 없다" % (name, s))

    def test_enhance_is_called_after_every_render(self):
        for name, html in (("index.html", self.index), ("mobile-site/index.html", self.mobile)):
            self.assertIn("v.innerHTML = html;\n  syncCountdown();\n  hsEnhance(v);", html, name)

    # ── 2) 마우스 휠 → 가로 스크롤 ──────────────────────────────────────────
    def test_wheel_scrolls_horizontally_and_yields_at_edges(self):
        for name, html in (("index.html", self.index), ("mobile-site/index.html", self.mobile)):
            m = re.search(r"function hsBindWheel\(el\)\{(.*?)\nfunction hsBindDrag\(el\)\{", html, re.S)
            self.assertIsNotNone(m, name)
            body = m.group(1)
            self.assertIn("addEventListener('wheel'", body)
            self.assertIn("deltaY", body)
            self.assertIn("passive: false", body)
            # 끝에 닿았으면 preventDefault 없이 return → 페이지 세로 스크롤로 자연스럽게 넘어간다
            self.assertIn("var room = delta > 0 ? (max - el.scrollLeft) : el.scrollLeft;", body)
            self.assertIn("if (room <= 0.5) return;", body)
            self.assertLess(body.index("if (room <= 0.5) return;"), body.index("e.preventDefault();"))
            self.assertIn("el.scrollLeft = el.scrollLeft + delta;", body)
            # 가로 휠(트랙패드 가로 스와이프)과 핀치 줌은 건드리지 않는다
            self.assertIn("if (!dy) return;", body)
            self.assertIn("Math.abs(dx) > Math.abs(dy)", body)
            self.assertIn("e.ctrlKey || e.metaKey", body)

    # ── 3) 마우스 드래그 → 가로 스크롤 ──────────────────────────────────────
    def test_drag_scroll_only_blocks_click_after_6px(self):
        for name, html in (("index.html", self.index), ("mobile-site/index.html", self.mobile)):
            self.assertIn("var HS_THRESHOLD = 6;", html, name)
            m = re.search(r"function hsBindDrag\(el\)\{(.*?)\nfunction hsEnhanceEl\(el\)\{", html, re.S)
            self.assertIsNotNone(m, name)
            body = m.group(1)
            self.assertIn("addEventListener('pointerdown'", body)
            self.assertIn("addEventListener('pointermove', onMove", body)
            self.assertIn("addEventListener('pointerup', onEnd, true)", body)
            self.assertIn("addEventListener('pointercancel', onEnd, true)", body)
            # 마우스 왼쪽 버튼만, 터치·펜 스와이프는 기본 동작 유지
            self.assertIn("if (e.pointerType && e.pointerType !== 'mouse') return;", body)
            self.assertIn("if (e.button !== 0) return;", body)
            # 6px 이상 움직였을 때만 드래그 시작
            self.assertIn("if (Math.abs(dx) < HS_THRESHOLD) return;", body)
            self.assertIn("el.scrollLeft = drag.left - dx;", body)
            # 드래그 직후 click 한 번을 캡처 단계에서 차단
            self.assertIn("el.addEventListener('click', function(e){", body)
            self.assertIn("}, true);", body)
            self.assertIn("el.__hsClickBlock", body)
            self.assertIn("e.preventDefault();\n      e.stopPropagation();", body)
            # 링크·이미지 기본 드래그가 가로 드래그를 가로채지 않게
            self.assertIn("addEventListener('dragstart'", body)

    def test_grab_and_grabbing_cursors(self):
        for name, html in (("index.html", self.index), ("mobile-site/index.html", self.mobile)):
            style = _style(html)
            self.assertIn(".hs-scrollable{cursor:grab}", style, name)
            self.assertIn("cursor:grabbing !important", style, name)
            self.assertIn(".hs-scrollable.is-dragging", style, name)

    # ── 4) ‹ › 화살표 버튼 ──────────────────────────────────────────────────
    def test_arrow_buttons_pc_only_smooth_and_disabled_at_ends(self):
        for name, html in (("index.html", self.index), ("mobile-site/index.html", self.mobile)):
            style = _style(html)
            self.assertIn("@media (hover:hover) and (pointer:fine)", style, name)
            self.assertIn(".hs-wrap.hs-on .hs-btn{display:inline-flex}", style, name)
            self.assertIn(".hs-btn[disabled]{opacity:0;pointer-events:none}", style, name)
            self.assertIn(".hs-prev{left:-10px}", style, name)
            self.assertIn(".hs-next{right:-10px}", style, name)
            # 버튼 생성: ‹ › SVG + aria-label + disabled
            self.assertIn("M14.5 6l-6 6 6 6", html, name)
            self.assertIn("M9.5 6l6 6-6 6", html, name)
            self.assertIn("'왼쪽으로 넘기기'", html, name)
            self.assertIn("'오른쪽으로 넘기기'", html, name)
            # 부드러운 한 칸/반 화면 이동
            self.assertIn("el.scrollTo({ left: target, top: el.scrollTop, behavior: smooth ? 'smooth' : 'auto' })", html, name)
            self.assertIn("function hsStepWidth(el){", html, name)
            # 끝에 닿은 쪽은 disabled → opacity 0
            self.assertIn("if (prev) prev.disabled = !scrollable || atStart;", html, name)
            self.assertIn("if (next) next.disabled = !scrollable || atEnd;", html, name)
            self.assertIn("wrap.classList.toggle('hs-on', scrollable);", html, name)

    # ── 5) 얇은 스크롤바 + v1.1.1 최적화 원칙 ───────────────────────────────
    def test_thin_scrollbar_pc_only(self):
        for name, html in (("index.html", self.index), ("mobile-site/index.html", self.mobile)):
            style = _style(html)
            self.assertIn(".rail,.chiprow{scrollbar-width:thin;scrollbar-color:var(--hairline-2) transparent}", style, name)
            self.assertIn(".rail::-webkit-scrollbar,.chiprow::-webkit-scrollbar{display:block;height:6px}", style, name)
            self.assertIn("::-webkit-scrollbar-thumb{background:var(--hairline-2);border-radius:999px}", style, name)

    def test_v112_css_has_no_blur_or_backdrop_filter(self):
        for name, html in (("index.html", self.index), ("mobile-site/index.html", self.mobile)):
            style = _style(html)
            self.assertNotIn("backdrop-filter:", style, name)
            m = re.search(r"/\* ── v1\.2\.2: PC 마우스 가로 넘기기(.*?)</style>", html, re.S)
            self.assertIsNotNone(m, name)
            block = m.group(1).split("*/", 1)[-1]                       # 앞 주석 꼬리 제거
            block = re.sub(r"/\*.*?\*/", "", block, flags=re.S)       # 주석 제외한 실제 CSS
            self.assertNotIn("backdrop-filter", block)
            self.assertNotIn("blur(", block)
            # transition 은 opacity·transform 만
            transitions = re.findall(r"transition:([^;}\n]+)", block)
            self.assertTrue(transitions, name)
            for t in transitions:
                for prop in t.split(","):
                    prop = prop.strip().split(" ")[0]
                    self.assertIn(prop, ("opacity", "transform", "none"), "%s: %s" % (name, t))

    # ── 6) 모바일 웹앱 재빌드 확인 ──────────────────────────────────────────
    def test_mobile_site_is_rebuilt_from_latest_index(self):
        import scripts.build_mobile_site as bms
        tmp = tempfile.mkdtemp(prefix="stell-mobile-rebuild-")
        try:
            bms.build(tmp)
            built = _read(os.path.join(tmp, "index.html"))
            self.assertEqual(built, self.mobile,
                             "mobile-site/index.html 이 index.html 과 어긋난다 — scripts/build_mobile_site.py 를 다시 실행하라")
            for f in ("sw.js", "manifest.json"):
                self.assertEqual(_read(os.path.join(tmp, f)), _read(os.path.join(REPO_ROOT, "mobile-site", f)), f)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    # ── 7) 버전·캐시·기존 기능 유지 ─────────────────────────────────────────
    def test_version_and_cache_bumped_to_122(self):
        self.assertIn('APP_VERSION = "1.2.2"', _read(os.path.join(REPO_ROOT, "app.py")))
        wxs = _read(os.path.join(REPO_ROOT, "installer", "StellTimes.wxs"))
        self.assertIn('Version="1.2.2"', wxs)
        self.assertNotIn('Version="1.2.1"', wxs)
        self.assertIn("const CACHE = 'stell-times-shell-v6';", _read(os.path.join(REPO_ROOT, "sw.js")))
        self.assertIn("const CACHE = 'stell-times-mobile-v4';", _read(os.path.join(REPO_ROOT, "mobile", "sw.js")))
        self.assertIn("const CACHE = 'stell-times-mobile-v4';", _read(os.path.join(REPO_ROOT, "mobile-site", "sw.js")))
        self.assertIn('<span class="foot-ver">v1.2.2</span>', self.index)

    def test_mobile_dark_lock_and_chzzk_channelid_and_12h_preserved(self):
        # 모바일: 시스템 테마와 무관하게 다크 고정
        self.assertIn('<meta name="color-scheme" content="dark">', self.mobile)
        self.assertIn("color-scheme:dark;", _style(self.mobile))
        self.assertNotIn("prefers-color-scheme: dark", _style(self.mobile))
        # 치지직 링크는 32자리 channelId (liveId 숫자 금지)
        for name, html in (("index.html", self.index), ("mobile-site/index.html", self.mobile)):
            self.assertIn("'https://chzzk.naver.com/live/' + m.chzzk", html, name)
            self.assertIn("'https://chzzk.naver.com/live/' + m.chzzk", html, name)
            # 12시간제 표기 유지
            self.assertIn("function fmtClock(ts){ var p = kp(ts); return ampm(p.h) + ' ' + h12(p.h) + '시'", html, name)

    # ── 8) 문법 검사 (esprima) ───────────────────────────────────────────────
    def test_esprima_parses_all_inline_scripts(self):
        try:
            import esprima
        except ImportError:
            self.skipTest("esprima 미설치 — 문법 검사 건너뜀")
        for name, html in (("index.html", self.index), ("mobile-site/index.html", self.mobile)):
            scripts = _scripts(html)
            self.assertGreaterEqual(len(scripts), 2, name)
            for i, js in enumerate(scripts):
                try:
                    esprima.parseScript(js)
                except Exception as e:  # noqa: BLE001
                    self.fail("%s script[%d] 문법 오류: %s" % (name, i, e))


if __name__ == "__main__":
    unittest.main(verbosity=2)
