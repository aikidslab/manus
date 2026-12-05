"""제품별 작업 폴더(workspace) 규격.

products/{product_id}/
├── product.json              # 제품 매니페스트 (이름, 카테고리, USP, 포장 설명)
├── assets/
│   └── packaging.(jpg|png)   # 포장/누끼 이미지 (수동 등록 또는 수집)
├── outputs/
│   ├── product_info.json     # 수집 메타 (올리브영 수집 시)
│   ├── review_result.json    # 리뷰 수집 결과
│   ├── reviews.md            # 리뷰 리포트
│   ├── detail_text.txt       # 상세페이지 raw 텍스트 (USP 분석 입력)
│   ├── character_prompt.txt  # 캐릭터 이미지 프롬프트
│   └── script.md             # 대본 (LLM/수동 작성)
├── character/
│   └── character_main.png    # 생성된 캐릭터 이미지
└── video/
    ├── kling/                # Kling 인트로 (프롬프트, 스크린샷, mp4)
    └── flow_prompts/         # Flow 본편 컷별 JSON
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from reels.config import PROJECT_ROOT

PRODUCTS_ROOT = PROJECT_ROOT / "products"


@dataclass(frozen=True)
class Workspace:
    product_id: str

    @property
    def root(self) -> Path:
        return PRODUCTS_ROOT / self.product_id

    @property
    def manifest(self) -> Path:
        return self.root / "product.json"

    @property
    def assets_dir(self) -> Path:
        return self.root / "assets"

    @property
    def outputs_dir(self) -> Path:
        return self.root / "outputs"

    @property
    def character_dir(self) -> Path:
        return self.root / "character"

    @property
    def kling_dir(self) -> Path:
        return self.root / "video" / "kling"

    @property
    def flow_prompts_dir(self) -> Path:
        return self.root / "video" / "flow_prompts"

    @property
    def character_image(self) -> Path:
        return self.character_dir / "character_main.png"

    @property
    def character_prompt(self) -> Path:
        return self.outputs_dir / "character_prompt.txt"

    @property
    def kling_intro_prompt(self) -> Path:
        return self.kling_dir / "kling_intro_prompt.txt"

    def packaging_image(self) -> Path | None:
        """등록된 포장 이미지를 찾는다."""
        if not self.assets_dir.exists():
            return None
        for name in ("packaging.png", "packaging.jpg", "packaging.jpeg",
                     "packaging.webp", "hero_clean.jpg", "hero_clean.png"):
            candidate = self.assets_dir / name
            if candidate.exists():
                return candidate
        return None

    def ensure(self) -> "Workspace":
        for directory in (self.assets_dir, self.outputs_dir, self.character_dir,
                          self.kling_dir, self.flow_prompts_dir):
            directory.mkdir(parents=True, exist_ok=True)
        return self

    def exists(self) -> bool:
        return self.manifest.exists()


def list_products() -> list[str]:
    if not PRODUCTS_ROOT.exists():
        return []
    return sorted(
        p.name for p in PRODUCTS_ROOT.iterdir()
        if p.is_dir() and (p / "product.json").exists()
    )
