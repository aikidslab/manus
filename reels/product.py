"""제품 매니페스트(product.json) 모델.

두 가지 등록 경로를 지원한다.
- 올리브영 수집: URL에서 goodsNo를 추출해 정보/이미지/리뷰를 자동 수집 (뷰티 특화)
- 수동 등록: 포장 이미지 + USP 텍스트만으로 어떤 제품이든 등록 (일반 제품)
"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone, timedelta
from pathlib import Path

from reels.paths import Workspace

KST = timezone(timedelta(hours=9))

OLIVEYOUNG_GOODS_NO_PATTERN = re.compile(r"goodsNo=(A\d+)")


def extract_goods_no(url: str) -> str:
    match = OLIVEYOUNG_GOODS_NO_PATTERN.search(url)
    if not match:
        raise ValueError(f"올리브영 URL에서 goodsNo를 찾지 못했습니다: {url}")
    return match.group(1)


def now_kst() -> str:
    return datetime.now(KST).isoformat(timespec="seconds")


@dataclass
class Product:
    product_id: str
    name: str
    category: str = "generic"           # reels/categories.py 의 프리셋 키
    brand: str = ""
    source_type: str = "manual"         # "manual" | "oliveyoung"
    source_url: str = ""
    price_display: str = ""
    packaging_description: str = ""     # 포장 외형 설명 (프롬프트 재료)
    usp: list[str] = field(default_factory=list)
    target_audience: str = ""
    created_at: str = field(default_factory=now_kst)
    updated_at: str = field(default_factory=now_kst)

    @property
    def workspace(self) -> Workspace:
        return Workspace(self.product_id)

    def save(self) -> Path:
        ws = self.workspace.ensure()
        self.updated_at = now_kst()
        ws.manifest.write_text(
            json.dumps(asdict(self), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return ws.manifest

    @classmethod
    def load(cls, product_id: str) -> "Product":
        ws = Workspace(product_id)
        if not ws.manifest.exists():
            raise FileNotFoundError(
                f"제품 '{product_id}'가 등록되어 있지 않습니다. "
                f"'python -m reels init' 또는 'collect'로 먼저 등록하세요."
            )
        data = json.loads(ws.manifest.read_text(encoding="utf-8"))
        known = {f.name for f in cls.__dataclass_fields__.values()}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in data.items() if k in known})


def parse_usp_file(path: Path) -> list[str]:
    """USP 파일을 항목 리스트로 파싱한다. 불릿(-, *, 숫자.) 또는 줄 단위."""
    return parse_usp_text(path.read_text(encoding="utf-8"))


def parse_usp_text(text: str) -> list[str]:
    """USP 텍스트를 항목 리스트로 파싱한다. 불릿(-, *, 숫자.) 또는 줄 단위."""
    items: list[str] = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        line = re.sub(r"^[-*•]\s*", "", line)
        line = re.sub(r"^\d+[.)]\s*", "", line)
        if line:
            items.append(line)
    return items


def register_manual(
    product_id: str,
    name: str,
    image_path: Path,
    usp_items: list[str],
    *,
    category: str = "generic",
    brand: str = "",
    packaging_description: str = "",
    target_audience: str = "",
    price_display: str = "",
) -> Product:
    """포장 이미지 + USP만으로 제품을 등록한다."""
    if not image_path.exists():
        raise FileNotFoundError(f"포장 이미지를 찾을 수 없습니다: {image_path}")
    if not usp_items:
        raise ValueError("USP가 비어 있습니다. 최소 1개 이상의 셀링포인트가 필요합니다.")

    product = Product(
        product_id=product_id,
        name=name,
        category=category,
        brand=brand,
        source_type="manual",
        packaging_description=packaging_description,
        usp=usp_items,
        target_audience=target_audience,
        price_display=price_display,
    )
    ws = product.workspace.ensure()
    suffix = image_path.suffix.lower() or ".jpg"
    shutil.copy2(image_path, ws.assets_dir / f"packaging{suffix}")
    product.save()
    return product
