"""Gemini API로 제품 포장 이미지 → 의인화 캐릭터 이미지 생성.

API 키는 .env의 GEMINI_API_KEY에서만 읽는다 (코드 하드코딩 금지).
"""

from __future__ import annotations

import mimetypes
from pathlib import Path

from reels.config import gemini_api_key
from reels.product import Product
from reels.prompts import build_character_prompt

GEMINI_IMAGE_MODEL = "gemini-2.5-flash-image"


def generate(product: Product, *, prompt_override: str | None = None) -> Path:
    """캐릭터 이미지를 생성해 character/character_main.png 로 저장한다."""
    from google import genai
    from google.genai import types

    ws = product.workspace.ensure()
    packaging = ws.packaging_image()
    if not packaging:
        raise FileNotFoundError(
            f"포장 이미지가 없습니다: {ws.assets_dir}/packaging.(jpg|png) 를 준비하세요."
        )

    if prompt_override:
        prompt = prompt_override
    elif ws.character_prompt.exists():
        prompt = ws.character_prompt.read_text(encoding="utf-8").strip()
    else:
        prompt = build_character_prompt(product)

    mime_type = mimetypes.guess_type(packaging.name)[0] or "image/jpeg"
    image_part = types.Part.from_bytes(data=packaging.read_bytes(), mime_type=mime_type)

    client = genai.Client(api_key=gemini_api_key())
    print(f"Gemini 이미지 생성 요청: model={GEMINI_IMAGE_MODEL}, ref={packaging.name}")
    response = client.models.generate_content(
        model=GEMINI_IMAGE_MODEL,
        contents=[prompt, image_part],
        config=types.GenerateContentConfig(response_modalities=["IMAGE", "TEXT"]),
    )

    saved: list[Path] = []
    candidates = response.candidates or []
    parts = candidates[0].content.parts if candidates else []
    for index, part in enumerate(parts):
        if getattr(part, "inline_data", None):
            ext = "png" if "png" in (part.inline_data.mime_type or "") else "jpg"
            if not saved:
                dest = ws.character_dir / f"character_main.{ext}"
            else:
                dest = ws.character_dir / f"character_alt_{index}.{ext}"
            dest.write_bytes(part.inline_data.data)
            saved.append(dest)
            print(f"이미지 저장: {dest}")
        elif getattr(part, "text", None):
            print(f"모델 텍스트 응답: {part.text[:200]}")

    if not saved:
        raise RuntimeError("이미지가 생성되지 않았습니다. 프롬프트 또는 할당량을 확인하세요.")
    return saved[0]
