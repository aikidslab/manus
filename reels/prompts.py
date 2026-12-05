"""제품 매니페스트 + 카테고리 프리셋 → 프롬프트 파일 생성.

생성 파일
- outputs/character_prompt.txt       : 캐릭터 이미지 생성 프롬프트 (Gemini/ChatGPT)
- video/kling/kling_intro_prompt.txt : Kling 5초 인트로 프롬프트
- video/flow_prompts/flow_prompt_v1.json : Flow 본편 5컷 골격 (대사는 사용자/LLM이 채움)
"""

from __future__ import annotations

import json
from pathlib import Path

from reels.categories import get_preset
from reels.product import Product

NO_TEXT_RULES = (
    "No text, no typography, no readable letters, no speech bubbles, no watermark."
)


def _packaging_clause(product: Product) -> str:
    if product.packaging_description:
        return (
            f"The character's body is the actual product packaging: "
            f"{product.packaging_description}. Keep the exact colors, shape and "
            f"label layout of the uploaded packaging photo."
        )
    return (
        "The character's body is the actual product packaging from the uploaded "
        "reference photo. Keep the exact colors, shape and label layout."
    )


def build_character_prompt(product: Product) -> str:
    preset = get_preset(product.category)
    return f"""Look at the uploaded product packaging photo carefully. This is "{product.name}".

Create a high-end 3D Pixar-inspired anthropomorphic mascot character based on this exact packaging, in a vertical 9:16 portrait composition.

{_packaging_clause(product)}

Character direction: {preset.persona_en}. Add short chunky arms and legs in tones matching the packaging.

The character must be a full-body shot occupying only about 60 to 70 percent of the image height, leaving generous empty space at the top and bottom for subtitle placement.

Scene: {preset.studio_en}. Details: {preset.motifs_en}. Centered composition, hyper-realistic 3D cinematic rendering, 8k resolution, ultra-detailed textures.

{NO_TEXT_RULES}"""


def build_kling_intro_prompt(product: Product) -> str:
    preset = get_preset(product.category)
    return (
        f"A cute personified mascot character of \"{product.name}\" — the exact uploaded "
        f"character design — confidently pops into {preset.studio_en}, walks toward the "
        f"camera with {preset.persona_en}, raises one tiny hand as if about to share a tip, "
        f"then strikes a confident pose. Keep the exact uploaded character design and "
        f"packaging details. {preset.motifs_en}. Smooth cinematic motion, vertical 9:16. "
        f"{NO_TEXT_RULES}"
    )


CUT_STRUCTURE = [
    ("hook", "0-1초", "시선을 붙잡는 등장/한 마디"),
    ("problem", "1-4초", "시청자의 불편/실수 상황 공감"),
    ("solution", "4-8초", "제품 사용 장면과 해결"),
    ("key_point", "8-12초", "핵심 USP 강조"),
    ("ending", "12-15초", "시그니처 마무리 + 제품 히어로샷"),
]


def build_flow_prompt_skeleton(product: Product) -> dict:
    preset = get_preset(product.category)
    character = (
        f"the anthropomorphic \"{product.name}\" mascot character "
        f"(exact uploaded character design, packaging-based body)"
    )
    usp_summary = "; ".join(product.usp[:4]) if product.usp else "core selling points"

    cut_prompts_en = {
        "hook": (
            f"{character} suddenly pops into the center of a vertical 9:16 "
            f"{preset.studio_en}, close-up, expressive greeting gesture."
        ),
        "problem": (
            f"A relatable everyday moment showing the problem this product solves. "
            f"{character} reacts with a playful concerned expression. Same studio style."
        ),
        "solution": (
            f"{character} demonstrates the product in use, highlighting: {usp_summary}. "
            f"{preset.motifs_en}. Clean instructive mood."
        ),
        "key_point": (
            f"Key selling points appear as simple visual cards around {character}: "
            f"{usp_summary}. Energetic product commercial style."
        ),
        "ending": (
            f"Hero ending shot. {character} gestures toward the viewer and winks, "
            f"product shown clearly with empty space for Korean overlay text. "
            f"Slow zoom out, confident friendly mood."
        ),
    }

    cuts = []
    for index, (label, time_range, guide_ko) in enumerate(CUT_STRUCTURE, start=1):
        cuts.append({
            "cut": index,
            "label": label,
            "time": time_range,
            "prompt_en": cut_prompts_en[label],
            "dialogue": "",
            "dialogue_guide_ko": f"{guide_ko} — 톤: {preset.tone_ko}",
            "camera": "",
        })

    return {
        "version": "v1",
        "product": product.name,
        "category": product.category,
        "persona_ko": get_preset(product.category).persona_ko,
        "usp": product.usp,
        "total_cuts": len(cuts),
        "note": "dialogue는 대본(script.md) 확정 후 채워 넣는다. prompt_en은 필요 시 수정 가능.",
        "cuts": cuts,
    }


def generate_all(product: Product) -> list[Path]:
    """프롬프트 3종을 workspace에 저장하고 생성된 경로 목록을 반환한다."""
    ws = product.workspace.ensure()
    written: list[Path] = []

    ws.character_prompt.write_text(build_character_prompt(product) + "\n", encoding="utf-8")
    written.append(ws.character_prompt)

    ws.kling_intro_prompt.write_text(build_kling_intro_prompt(product) + "\n", encoding="utf-8")
    written.append(ws.kling_intro_prompt)

    flow_path = ws.flow_prompts_dir / "flow_prompt_v1.json"
    flow_path.write_text(
        json.dumps(build_flow_prompt_skeleton(product), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    written.append(flow_path)

    return written
