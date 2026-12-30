# -*- coding: utf-8 -*-
"""스텔 타임즈 앱 아이콘 생성기 (개발용, Pillow + numpy 필요).

밤하늘 남색→보라 그라데이션 위에 네온 하늘색·연보라 별, 초승달, 유성 빛줄기를 그린다.
글자 없음. 결과: icons/icon-512.png, icon-192.png, apple-touch-icon.png, favicon.png,
maskable-512.png, maskable-192.png, app.ico (윈도우 실행 파일·창 아이콘)
"""
import math
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

S = 1024


def _blur(arr_mask, radius):
    img = Image.fromarray((np.clip(arr_mask, 0, 1) * 255).astype(np.uint8), "L")
    return np.asarray(img.filter(ImageFilter.GaussianBlur(radius)), dtype=np.float32) / 255.0


def _poly_mask(pts, ss=2):
    m = Image.new("L", (S * ss, S * ss), 0)
    d = ImageDraw.Draw(m)
    d.polygon([(x * ss, y * ss) for x, y in pts], fill=255)
    return np.asarray(m.resize((S, S), Image.LANCZOS), dtype=np.float32) / 255.0


def _sparkle(cx, cy, r, waist=0.17, rot=0.0):
    pts = []
    for i in range(8):
        ang = rot + i * math.pi / 4
        rr = r if i % 2 == 0 else r * waist
        pts.append((cx + rr * math.sin(ang), cy - rr * math.cos(ang)))
    return _poly_mask(pts)


def _ellipse_mask(pts_fn):
    m = Image.new("L", (S * 2, S * 2), 0)
    d = ImageDraw.Draw(m)
    pts_fn(d, 2)
    return np.asarray(m.resize((S, S), Image.LANCZOS), dtype=np.float32) / 255.0


def build(scale=1.0, seed=20261230):
    """scale: 가운데(content) 크기 배율. maskable 은 0.78 정도로 줄여 안전영역에 넣는다."""
    yy, xx = np.mgrid[0:S, 0:S].astype(np.float32) / (S - 1)
    cx0 = cy0 = 0.5

    def X(v):  # 중심 기준으로 scale 적용한 픽셀 좌표
        return (cx0 + (v - cx0) * scale) * S

    def U(v):  # 길이 배율(픽셀)
        return v * scale * S

    # ── 1) 배경: 밤하늘 남색 → 보라
    t = np.clip(yy * 0.92 + (1 - xx) * 0.08, 0, 1)
    top = np.array([7, 8, 24], dtype=np.float32)
    bot = np.array([33, 18, 78], dtype=np.float32)
    canvas = top[None, None, :] * (1 - t[..., None]) + bot[None, None, :] * t[..., None]

    def glow(cx, cy, rx, ry, weight):
        d = ((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2
        return np.exp(-d * 2.1) * weight

    adds = [
        ((52, 82, 210), glow(0.18, 0.16, 0.60, 0.55, 0.42)),   # 짙은 코발트
        ((109, 76, 255), glow(0.70, 0.30, 0.62, 0.58, 0.62)),  # 보라 오로라
        ((56, 189, 248), glow(0.24, 0.80, 0.50, 0.46, 0.36)),  # 시안 오로라
        ((255, 77, 125), glow(0.88, 0.86, 0.38, 0.36, 0.17)),  # 핑크 오로라(아주 은은)
        ((120, 80, 255), glow(0.52, 0.55, 0.34, 0.34, 0.20)),  # 달 뒤 보랏빛
    ]
    for col, w in adds:
        canvas += w[..., None] * np.array(col, dtype=np.float32)

    # 은은한 안개 구름 결 (아주 약한 노이즈)
    rng = np.random.default_rng(seed)
    noise = rng.random((S // 16, S // 16)).astype(np.float32)
    nimg = Image.fromarray((noise * 255).astype(np.uint8), "L").resize((S, S), Image.BICUBIC)
    nz = (np.asarray(nimg, dtype=np.float32) / 255.0 - 0.5) * 10.0
    canvas += nz[..., None] * np.array([0.6, 0.5, 1.0], dtype=np.float32)

    # ── 2) 별가루 (배경에 바로)
    stars = []
    for _ in range(120):
        sx, sy = rng.random(), rng.random()
        # 너무자리(가장자리) 피하고 위쪽 밤하늘이 조금 더 밝게
        sx = 0.04 + sx * 0.92
        sy = 0.03 + sy * 0.80
        sa = 0.18 + rng.random() * 0.62
        sr = 0.0022 + rng.random() * 0.0045
        sc = [(190, 235, 255), (214, 202, 255), (255, 255, 255), (150, 225, 255)][int(rng.integers(0, 4))]
        stars.append((X(sx), X(sy), U(sr), sa, sc))

    dust = np.zeros((S, S), dtype=np.float32)
    dust_col = np.zeros((S, S, 3), dtype=np.float32)
    for sx, sy, sr, sa, sc in stars:
        r = sr
        x0, x1 = max(0, int(sx - r * 3)), min(S, int(sx + r * 3) + 1)
        y0, y1 = max(0, int(sy - r * 3)), min(S, int(sy + r * 3) + 1)
        if x1 <= x0 or y1 <= y0:
            continue
        gy, gx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
        d2 = ((gx - sx) ** 2 + (gy - sy) ** 2) / (r * r)
        a = np.exp(-d2 * 1.4) * sa
        dust[y0:y1, x0:x1] = np.maximum(dust[y0:y1, x0:x1], a)
        dust_col[y0:y1, x0:x1] = np.array(sc, dtype=np.float32)
    canvas = canvas * (1 - dust[..., None]) + dust_col * dust[..., None]

    # ── 3) 궤도 링 (달 뒤 은은한 타원)
    def ring(d, ss):
        box = [X(0.56 - 0.42) * ss, X(0.53 - 0.145) * ss, X(0.56 + 0.42) * ss, X(0.53 + 0.145) * ss]
        d.ellipse(box, outline=255, width=max(2, int(U(0.0032) * ss)))
    ring_mask = _ellipse_mask(ring)
    ring_img = Image.fromarray((ring_mask * 255).astype(np.uint8), "L").rotate(-17, resample=Image.BICUBIC, center=(X(0.56), X(0.53)))
    ring_mask = np.asarray(ring_img, dtype=np.float32) / 255.0
    ring_glow = _blur(ring_mask, 14) * 0.55
    canvas = canvas * (1 - ring_glow[..., None] * 0.7) + np.array([120, 190, 255], dtype=np.float32) * ring_glow[..., None] * 0.7
    canvas = canvas * (1 - ring_mask[..., None] * 0.38) + np.array([150, 205, 255], dtype=np.float32) * ring_mask[..., None] * 0.38

    # ── 4) 초승달
    mcx, mcy, mR = X(0.605), X(0.475), U(0.208)
    offx, offy, r2 = U(0.088), -U(0.058), mR * 0.87

    def moon(d, ss):
        d.ellipse([(mcx - mR) * ss, (mcy - mR) * ss, (mcx + mR) * ss, (mcy + mR) * ss], fill=255)
        d.ellipse([(mcx + offx - r2) * ss, (mcy + offy - r2) * ss, (mcx + offx + r2) * ss, (mcy + offy + r2) * ss], fill=0)
    moon_mask = _ellipse_mask(moon)

    # 달 빛무리
    for rad, wt, col in [(90, 0.55, (124, 92, 255)), (36, 0.60, (96, 200, 255)), (12, 0.50, (190, 235, 255))]:
        g = _blur(moon_mask, rad) * wt
        canvas = canvas * (1 - g[..., None] * 0.85) + np.array(col, dtype=np.float32) * g[..., None] * 0.85
    # 달 본체: 연보라 → 하늘빛 그라데이션 + 밝은 테두리
    gmask = np.clip(np.asarray(Image.fromarray((moon_mask * 255).astype(np.uint8), "L").filter(ImageFilter.GaussianBlur(3.5)), dtype=np.float32) / 255.0 * 1.12, 0, 1)
    mix = np.clip((xx - 0.45) * 1.6 + (0.62 - yy) * 1.6, 0, 1)
    mcol = np.array([238, 230, 255], dtype=np.float32)[None, None, :] * (1 - mix[..., None]) + np.array([168, 226, 255], dtype=np.float32)[None, None, :] * mix[..., None]
    canvas = canvas * (1 - gmask[..., None]) + mcol * gmask[..., None]

    # ── 5) 유성 (오른쪽 위 → 초승달 위쪽으로 떨어지는 빛줄기)
    tx, ty = X(0.965), X(0.055)
    hx, hy = X(0.675), X(0.275)
    dx, dy = hx - tx, hy - ty
    L2 = dx * dx + dy * dy
    nx, ny = -dy / math.sqrt(L2), dx / math.sqrt(L2)
    w0, w1 = U(0.0015), U(0.0075)
    met_pts = [(tx, ty), (hx + nx * w1, hy + ny * w1), (hx - nx * w1, hy - ny * w1)]
    met_mask = _poly_mask(met_pts)
    proj = np.clip(((xx * S - tx) * dx + (yy * S - ty) * dy) / L2, 0, 1)
    met_alpha = met_mask * (proj ** 2.0)
    # 꼬리 빛무리
    for rad, wt, col in [(26, 0.50, (56, 170, 255)), (6, 0.55, (200, 240, 255))]:
        g = _blur(met_alpha, rad) * wt
        canvas = canvas * (1 - g[..., None] * 0.9) + np.array(col, dtype=np.float32) * g[..., None] * 0.9
    canvas = canvas * (1 - np.clip(met_alpha * 1.15, 0, 1)[..., None]) + np.array([232, 246, 255], dtype=np.float32) * np.clip(met_alpha * 1.15, 0, 1)[..., None]

    # ── 6) 반짝이는 별들 (4갈래)
    def put_sparkle(cx, cy, r, col, core=(255, 255, 255), rot=0.0, glow_w=0.55, waist=0.17):
        m = _sparkle(cx, cy, r, waist=waist, rot=rot)
        for rad, wt in [(max(6.0, r * 0.55), glow_w), (max(2.5, r * 0.16), glow_w * 0.9)]:
            g = _blur(m, rad) * wt
            canvas[:] = canvas * (1 - g[..., None] * 0.9) + np.array(col, dtype=np.float32) * g[..., None] * 0.9
        canvas[:] = canvas * (1 - m[..., None] * 0.96) + np.array(col, dtype=np.float32) * m[..., None] * 0.96
        corem = _blur(m, max(2.0, r * 0.22)) * 0.55
        canvas[:] = canvas * (1 - corem[..., None]) + np.array(core, dtype=np.float32) * corem[..., None]

    # 큰 별 (왼쪽 위)
    put_sparkle(X(0.275), X(0.335), U(0.112), (150, 232, 255), glow_w=0.62)
    # 유성 머리
    put_sparkle(hx, hy, U(0.050), (215, 244, 255), glow_w=0.60, waist=0.20)
    # 작은 별들
    put_sparkle(X(0.765), X(0.700), U(0.062), (208, 190, 255), glow_w=0.55)
    put_sparkle(X(0.345), X(0.720), U(0.044), (150, 228, 255), glow_w=0.50)
    put_sparkle(X(0.180), X(0.585), U(0.030), (214, 198, 255), glow_w=0.45)
    put_sparkle(X(0.515), X(0.870), U(0.034), (160, 232, 255), glow_w=0.45)
    put_sparkle(X(0.845), X(0.470), U(0.030), (222, 210, 255), glow_w=0.45)
    put_sparkle(X(0.500), X(0.115), U(0.026), (235, 240, 255), glow_w=0.45)
    put_sparkle(X(0.140), X(0.870), U(0.024), (214, 198, 255), glow_w=0.40)

    # 아주 작은 반짝임 점들
    for (sx, sy, sr, sa) in [(0.42, 0.22, 0.010, 0.9), (0.68, 0.80, 0.009, 0.85), (0.90, 0.60, 0.008, 0.8),
                             (0.10, 0.40, 0.008, 0.75), (0.58, 0.68, 0.007, 0.8), (0.36, 0.56, 0.007, 0.7)]:
        m = _sparkle(X(sx), X(sy), U(sr), waist=0.22)
        g = _blur(m, 8) * 0.5
        col = np.array([180, 230, 255], dtype=np.float32)
        canvas = canvas * (1 - g[..., None]) + col * g[..., None]
        canvas = canvas * (1 - m[..., None]) + np.array([240, 248, 255], dtype=np.float32) * m[..., None]

    # ── 7) 비네트
    rr = ((xx - 0.5) ** 2 + (yy - 0.5) ** 2) * 2.0
    vig = 1.0 - 0.30 * np.clip(rr, 0, 1) ** 1.2
    canvas *= vig[..., None]

    canvas = np.clip(canvas, 0, 255)
    return Image.fromarray(canvas.astype(np.uint8), "RGB")


def rounded(img, radius_ratio=0.225):
    w, h = img.size
    ss = 2
    m = Image.new("L", (w * ss, h * ss), 0)
    d = ImageDraw.Draw(m)
    d.rounded_rectangle([0, 0, w * ss - 1, h * ss - 1], radius=int(w * ss * radius_ratio), fill=255)
    m = m.resize((w, h), Image.LANCZOS)
    out = img.convert("RGBA")
    out.putalpha(m)
    # 안쪽 유리 테두리 (아주 얇은 빛)
    border = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    bd = ImageDraw.Draw(border)
    inset = int(w * 0.012)
    bd.rounded_rectangle([inset, inset, w - inset - 1, h - inset - 1], radius=int(w * radius_ratio - inset), outline=(255, 255, 255, 34), width=max(2, int(w * 0.007)))
    out = Image.alpha_composite(out, border)
    return out


def main(out_dir):
    os.makedirs(out_dir, exist_ok=True)
    full = build(scale=1.0)            # 정사각(가득 찬) 원화
    rnd = rounded(full)                # 둥근 모서리 버전
    mask_src = build(scale=0.78)       # maskable: 내용을 안전영역 안으로

    rnd.resize((512, 512), Image.LANCZOS).save(os.path.join(out_dir, "icon-512.png"))
    rnd.resize((192, 192), Image.LANCZOS).save(os.path.join(out_dir, "icon-192.png"))
    rnd.resize((64, 64), Image.LANCZOS).save(os.path.join(out_dir, "favicon.png"))
    full.resize((180, 180), Image.LANCZOS).save(os.path.join(out_dir, "apple-touch-icon.png"))
    mask_src.resize((512, 512), Image.LANCZOS).save(os.path.join(out_dir, "maskable-512.png"))
    mask_src.resize((192, 192), Image.LANCZOS).save(os.path.join(out_dir, "maskable-192.png"))
    write_ico(rnd, out_dir)
    print("icons written to", out_dir)


def write_ico(src, out_dir):
    """윈도우 아이콘(.ico): 16·32·48·64·128·256px 멀티사이즈."""
    sizes = [(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    main = src.resize(sizes[-1], Image.LANCZOS)
    others = [src.resize(s, Image.LANCZOS) for s in sizes[:-1]]
    main.save(os.path.join(out_dir, "app.ico"), format="ICO", sizes=sizes, append_images=others)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "icons")
