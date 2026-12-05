"""카테고리 프리셋 — 프롬프트/톤/배경을 카테고리별로 특화한다.

'beauty'는 기존 뷰티 릴스 워크플로우를 그대로 계승한 특화 프리셋이고,
'generic'은 포장 이미지 + USP만으로 어떤 제품이든 쓸 수 있는 범용 프리셋이다.
새 카테고리는 이 dict에 항목을 추가하면 바로 CLI에서 사용할 수 있다.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class CategoryPreset:
    key: str
    label_ko: str
    # 캐릭터 성격/화법 (한국어 대본·음성 가이드용)
    persona_ko: str
    tone_ko: str
    # 이미지/영상 프롬프트 재료 (영문)
    persona_en: str
    studio_en: str
    motifs_en: str
    # 패키징 기본 해시태그
    hashtags: list[str] = field(default_factory=list)


PRESETS: dict[str, CategoryPreset] = {
    "beauty": CategoryPreset(
        key="beauty",
        label_ko="뷰티/스킨케어 (특화)",
        persona_ko="똑 부러지고 친근한 언니. 애정 어린 잔소리로 올바른 사용법을 알려준다.",
        tone_ko="20대 후반~30대 초반 친근한 언니 톤, 밝고 템포감 있게, 효능 단정 표현은 피한다.",
        persona_en=(
            "a confident, slightly sassy older-sister personality with expressive "
            "oversized eyes and a knowing smile, radiating friendly beauty-expert energy"
        ),
        studio_en=(
            "clean pastel K-beauty studio with soft bokeh laboratory background, "
            "premium skincare commercial lighting"
        ),
        motifs_en="subtle moisture glow, tiny skincare droplets floating around",
        hashtags=["#뷰티", "#스킨케어", "#올리브영추천", "#피부관리"],
    ),
    "food": CategoryPreset(
        key="food",
        label_ko="식품/음료",
        persona_ko="먹는 걸 진심으로 좋아하는 친구. 솔직한 리액션으로 맛 포인트를 짚어준다.",
        tone_ko="편안한 친구 톤, 리액션 중심, 과장된 효능·건강 단정 표현은 피한다.",
        persona_en=(
            "a cheerful, food-loving character with a big appetite expression, "
            "warm friendly eyes and an inviting smile"
        ),
        studio_en="bright cozy kitchen studio with warm natural light, appetizing commercial food styling",
        motifs_en="gentle steam, fresh ingredient accents floating around",
        hashtags=["#푸드", "#먹스타그램", "#신상템"],
    ),
    "tech": CategoryPreset(
        key="tech",
        label_ko="테크/가전",
        persona_ko="얼리어답터 친구. 스펙보다 실사용 편의를 쉽게 풀어 설명한다.",
        tone_ko="차분하지만 확신 있는 톤, 스펙 나열 대신 생활 속 장면으로 설명한다.",
        persona_en=(
            "a smart, slightly geeky but approachable character with bright curious eyes "
            "and a confident presenter attitude"
        ),
        studio_en="minimal modern studio with clean gradient background, sleek tech commercial lighting",
        motifs_en="subtle holographic UI accents, soft light trails",
        hashtags=["#테크", "#가전추천", "#신제품"],
    ),
    "generic": CategoryPreset(
        key="generic",
        label_ko="일반 제품 (범용)",
        persona_ko="친근하고 신뢰감 있는 추천인. 핵심 장점을 짧고 명확하게 전달한다.",
        tone_ko="친근하고 담백한 톤, 15초 안에 USP 중심으로 전달, 과장 표현은 피한다.",
        persona_en=(
            "a friendly, trustworthy mascot character with expressive eyes "
            "and a confident welcoming pose"
        ),
        studio_en="clean minimal studio with soft neutral background, premium commercial lighting",
        motifs_en="subtle sparkle highlights",
        hashtags=["#추천템", "#신상"],
    ),
}


def get_preset(key: str) -> CategoryPreset:
    if key not in PRESETS:
        raise KeyError(
            f"알 수 없는 카테고리 '{key}'. 사용 가능: {', '.join(PRESETS)}"
        )
    return PRESETS[key]
