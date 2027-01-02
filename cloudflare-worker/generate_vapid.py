#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""스텔 타임즈 — Web Push VAPID(P-256) 키쌍 생성 도우미.

Cloudflare Worker 에 넣을 VAPID 공개키·비공개키를 이 컴퓨터에서 1초 만에 만든다.
만든 키는 화면에만 출력하며 파일로 저장하지 않는다.
**비공개키(VAPID_PRIVATE_KEY)는 절대 GitHub(공개 저장소)에 커밋하지 말 것!**
Cloudflare 대시보드의 Worker → Settings → Variables and Secrets 에서 Secret 으로 넣는다.

사용법:
  python generate_vapid.py
  python generate_vapid.py --json
  python generate_vapid.py --subject mailto:내메일@example.com

필요 패키지: cryptography(권장) — 없으면 openssl 명령줄로 대신 만든다.
"""
import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile


def b64u(data: bytes) -> str:
    """URL-safe Base64 (패딩 없음) — VAPID · Web Push 표준 표기."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _generate_with_cryptography():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    d = key.private_numbers().private_value.to_bytes(32, "big")
    pub = key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    return d, pub


def _hex_bytes(block: str) -> bytes:
    """openssl -text 출력의 'ab:cd:ef:...' 줄들을 이어 붙여 바이트로."""
    hexstr = re.sub(r"[^0-9a-fA-F]", "", block)
    return bytes.fromhex(hexstr)


def _generate_with_openssl():
    """cryptography 가 없을 때 openssl CLI 로 P-256 키를 만든다."""
    exe = shutil.which("openssl")
    if not exe:
        raise RuntimeError("cryptography 패키지도, openssl 명령도 없어 키를 만들 수 없어요.")
    with tempfile.TemporaryDirectory(prefix="stell-vapid-") as td:
        pem = os.path.join(td, "key.pem")
        subprocess.run(
            [exe, "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", pem],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        )
        txt = subprocess.run(
            [exe, "ec", "-in", pem, "-text", "-noout"],
            check=True, capture_output=True, text=True,
        ).stdout
    m_priv = re.search(r"priv:\s*((?:[0-9a-fA-F]{2}:?\s*)+)", txt)
    m_pub = re.search(r"pub:\s*((?:[0-9a-fA-F]{2}:?\s*)+)", txt)
    if not m_priv or not m_pub:
        raise RuntimeError("openssl 출력에서 키를 읽지 못했어요.")
    d = _hex_bytes(m_priv.group(1))
    pub = _hex_bytes(m_pub.group(1))
    if len(d) > 32:
        d = d[-32:]
    if len(pub) > 65 and pub[0] == 0:
        pub = pub[-65:]
    if len(d) != 32 or len(pub) != 65 or pub[0] != 0x04:
        raise RuntimeError("openssl 키 길이가 예상과 달라요 (%d, %d)" % (len(d), len(pub)))
    return d, pub


def generate_keypair():
    """(private_bytes 32, public_bytes 65) P-256 VAPID 키쌍을 돌려준다."""
    try:
        d, pub = _generate_with_cryptography()
    except ImportError:
        d, pub = _generate_with_openssl()
    if len(d) != 32 or len(pub) != 65 or pub[0] != 0x04:
        raise RuntimeError("생성된 키 길이가 올바르지 않아요.")
    return d, pub


def make_vapid(subject=None):
    d, pub = generate_keypair()
    return {
        "VAPID_PUBLIC_KEY": b64u(pub),
        "VAPID_PRIVATE_KEY": b64u(d),
        "VAPID_SUBJECT": subject or "mailto:your-email@example.com",
    }


def main():
    ap = argparse.ArgumentParser(description="스텔 타임즈 Cloudflare Worker 용 VAPID(P-256) 키쌍 생성")
    ap.add_argument("--subject", default="", help="VAPID_SUBJECT (mailto:내메일@example.com 또는 https://주소)")
    ap.add_argument("--json", action="store_true", help="JSON 형식으로 출력")
    args = ap.parse_args()

    out = make_vapid(args.subject.strip() or None)
    if args.json:
        print(json.dumps(out, ensure_ascii=False))
        return 0

    print("스텔 타임즈 VAPID 키쌍 (P-256, URL-safe Base64) — 화면에만 출력됩니다. 파일로 저장/커밋하지 마세요!\n")
    print("VAPID_PUBLIC_KEY  = %s" % out["VAPID_PUBLIC_KEY"])
    print("VAPID_PRIVATE_KEY = %s" % out["VAPID_PRIVATE_KEY"])
    print("VAPID_SUBJECT     = %s" % out["VAPID_SUBJECT"])
    print("")
    print("Cloudflare 대시보드 → Worker → Settings → Variables and Secrets 에서")
    print("  · VAPID_PUBLIC_KEY  : Text(또는 Secret) 로 추가")
    print("  · VAPID_PRIVATE_KEY : Secret(Type: Secret) 으로 추가 — 절대 공개 저장소에 커밋 금지!")
    print("  · VAPID_SUBJECT     : 본인 메일 주소(mailto:...) 또는 사이트 주소(https://...) 로 바꿔 넣으세요")
    print("wrangler 로 올릴 때는:")
    print("  wrangler secret put VAPID_PRIVATE_KEY")
    print("  wrangler secret put VAPID_SUBJECT")
    print("  (VAPID_PUBLIC_KEY 는 [vars] 에 넣어도 됩니다)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
