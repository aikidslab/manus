"""올리브영 제품 수집기 (뷰티 특화 경로).

URL 하나로 다음을 수집해 제품 workspace에 저장한다.
- product_info.json : 제품명, 브랜드, 가격, 대표 이미지 (메타태그 + DOM 교차 확인)
- assets/packaging.jpg : 대표 누끼 이미지 다운로드
- outputs/detail_text.txt : 상세페이지 raw 텍스트 (USP 분석은 LLM/사용자 단계)
- outputs/review_result.json, reviews.md : 리뷰 파싱 결과

원칙: 파싱하지 못한 값은 비워 두거나 null로 남긴다. 하드코딩된 통계/인사이트를
결과물에 쓰지 않는다 (수집 실패는 quality 필드로 정직하게 기록).
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path

from playwright.sync_api import sync_playwright, Page, BrowserContext

from reels.cdp import extract_all_text
from reels.product import Product, extract_goods_no, now_kst

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
)

SKIN_KEYWORDS = ["건성", "지성", "복합성", "중성", "수분부족지성"]
TONE_KEYWORDS = ["봄웜톤", "여름쿨톤", "가을웜톤", "겨울쿨톤", "웜톤", "쿨톤"]
CONCERN_KEYWORDS = ["잡티", "모공", "주름", "미백", "트러블", "각질", "민감", "탄력", "다크서클", "보습", "진정"]
USAGE_KEYWORDS = ["한달이상사용", "일주일사용", "하루사용", "3개월이상사용"]


@dataclass
class Review:
    nickname: str = ""
    rank: str = ""
    skin_type: str = ""
    tone: str = ""
    concern: str = ""
    date: str = ""
    usage: str = ""
    option: str = ""
    body: str = ""


@dataclass
class ReviewResult:
    goods_no: str
    collected_at: str = field(default_factory=now_kst)
    quality: str = "failed"          # ok | partial | failed
    rating: float | None = None     # 페이지에서 파싱 성공 시에만 채움
    review_count: int | None = None
    reviews: list[dict] = field(default_factory=list)
    raw_text_chars: int = 0
    note: str = ""


def parse_reviews(raw_text: str, limit: int = 10) -> list[Review]:
    """CDP 전체 텍스트에서 리뷰를 파싱한다. 'TOP n' 랭크 마커 기반 휴리스틱."""
    lines = [line.strip() for line in raw_text.split("\n") if line.strip()]
    reviews: list[Review] = []
    current: Review | None = None

    i = 0
    while i < len(lines):
        if i + 1 < len(lines) and re.match(r"TOP \d+", lines[i + 1]):
            if current and current.body:
                reviews.append(current)
            current = Review(nickname=lines[i], rank=lines[i + 1])
            i += 2

            # 피부타입/톤/고민 뱃지
            while i < len(lines):
                line = lines[i]
                if line in SKIN_KEYWORDS:
                    current.skin_type = line
                elif line in TONE_KEYWORDS:
                    current.tone = line
                elif line in CONCERN_KEYWORDS:
                    current.concern = line
                else:
                    break
                i += 1

            # 작성일
            while i < len(lines):
                if re.match(r"\d{4}\.\d{2}\.\d{2}", lines[i]):
                    current.date = lines[i]
                    i += 1
                    break
                i += 1

            if i < len(lines) and any(kw in lines[i] for kw in USAGE_KEYWORDS):
                current.usage = lines[i]
                i += 1
            if i < len(lines) and lines[i].startswith("[옵션]"):
                current.option = lines[i]
                i += 1

            # 본문
            body_lines: list[str] = []
            while i < len(lines):
                line = lines[i]
                if line in ("... 더 보기", "신고하기"):
                    break
                if line.startswith("해당 리뷰는 성분과"):
                    break
                if re.match(r"^\d+$", line) and int(line) < 1000:
                    break
                if i + 1 < len(lines) and re.match(r"TOP \d+", lines[i + 1]):
                    break
                body_lines.append(line)
                i += 1
            current.body = "\n".join(body_lines)
            continue
        i += 1

    if current and current.body:
        reviews.append(current)
    return reviews[:limit]


def parse_rating_stats(raw_text: str) -> tuple[float | None, int | None]:
    """평점과 총 리뷰 수를 페이지 텍스트에서 best-effort로 파싱한다."""
    rating = None
    review_count = None
    match = re.search(r"(\d\.\d)\s*[\s\S]{0,60}?총\s*리뷰\s*[^\d]{0,10}([\d,]+)", raw_text)
    if match:
        try:
            rating = float(match.group(1))
            review_count = int(match.group(2).replace(",", ""))
        except ValueError:
            pass
    else:
        count_match = re.search(r"리뷰\s*\(?\s*([\d,]{3,})\s*\)?", raw_text)
        if count_match:
            try:
                review_count = int(count_match.group(1).replace(",", ""))
            except ValueError:
                pass
    return rating, review_count


def _close_popups(page: Page) -> None:
    for selector in ("button:has-text('닫기')", ".btn_close", ".close"):
        try:
            loc = page.locator(selector)
            if loc.count() > 0 and loc.first.is_visible():
                loc.first.click(timeout=2000)
                page.wait_for_timeout(500)
        except Exception:
            pass


def _collect_product_info(page: Page, goods_no: str, url: str) -> dict:
    def meta(prop: str) -> str:
        try:
            value = page.eval_on_selector(
                f"meta[property='{prop}']", "el => el.content"
            )
            return (value or "").strip()
        except Exception:
            return ""

    name = meta("og:title") or page.title()
    hero_image_url = meta("og:image")

    brand = ""
    try:
        body_text = page.evaluate("() => document.body.innerText.slice(0, 4000)")
        # 페이지 상단에서 가격 후보 추출
        price_match = re.search(r"([\d,]{4,})\s*원", body_text)
        price_display = f"{price_match.group(1)}원" if price_match else ""
    except Exception:
        price_display = ""

    for selector in (".prd_brand a", ".brand_name", "a[data-attr*='브랜드']"):
        try:
            candidate = page.locator(selector).first.inner_text(timeout=1500).strip()
            if candidate:
                brand = candidate
                break
        except Exception:
            continue

    return {
        "goods_no": goods_no,
        "source_url": url,
        "product_name": name,
        "brand": brand,
        "price_display": price_display,
        "hero_image_url": hero_image_url,
        "collected_at_kst": now_kst(),
    }


def _download_hero_image(context: BrowserContext, url: str, dest: Path) -> bool:
    if not url:
        return False
    try:
        response = context.request.get(url, timeout=20000)
        if response.ok:
            dest.write_bytes(response.body())
            return True
    except Exception:
        pass
    return False


def _open_review_tab(page: Page) -> bool:
    page.evaluate("window.scrollTo(0, 400)")
    page.wait_for_timeout(800)
    for text in ("리뷰&셔터", "리뷰"):
        try:
            page.locator(f"text={text}").first.click(timeout=3000)
            return True
        except Exception:
            continue
    return False


def _expand_detail(page: Page) -> bool:
    for text in ("상품설명 더보기", "더보기"):
        try:
            page.locator(f"text={text}").first.click(timeout=3000)
            page.wait_for_timeout(1500)
            return True
        except Exception:
            continue
    return False


def write_review_report(result: ReviewResult, product_name: str, url: str, dest: Path) -> None:
    lines = [
        f"# {product_name} - 올리브영 리뷰 수집 결과",
        "",
        f"**수집일**: {result.collected_at}",
        f"**제품 URL**: {url}",
        f"**수집 리뷰 수**: {len(result.reviews)}개",
        f"**수집 품질**: {result.quality}",
        "",
    ]
    if result.rating is not None or result.review_count is not None:
        lines += ["## 리뷰 통계 (페이지 파싱 값)", ""]
        if result.rating is not None:
            lines.append(f"- 평점: {result.rating} / 5.0")
        if result.review_count is not None:
            lines.append(f"- 총 리뷰 수: {result.review_count:,}건")
        lines.append("")
    else:
        lines += ["> 평점/총 리뷰 수는 페이지에서 파싱하지 못해 생략했습니다.", ""]

    lines += ["## 수집된 리뷰", ""]
    for index, review in enumerate(result.reviews, 1):
        lines += [f"### 리뷰 {index}", "", "| 항목 | 내용 |", "|---|---|"]
        lines.append(f"| 작성자 | {review['nickname']} ({review['rank']}) |")
        for label, key in (("피부타입", "skin_type"), ("퍼스널컬러", "tone"),
                           ("피부고민", "concern"), ("작성일", "date"),
                           ("사용기간", "usage"), ("구매옵션", "option")):
            if review.get(key):
                lines.append(f"| {label} | {review[key]} |")
        lines += ["", "**리뷰 본문:**", "", review["body"], "", "---", ""]

    dest.write_text("\n".join(lines) + "\n", encoding="utf-8")


def collect(url: str, *, headless: bool = False, review_limit: int = 10) -> Product:
    """올리브영 URL에서 제품 정보/이미지/상세 텍스트/리뷰를 수집해 등록한다."""
    goods_no = extract_goods_no(url)
    product = Product(
        product_id=goods_no,
        name="",
        category="beauty",
        source_type="oliveyoung",
        source_url=url,
    )
    ws = product.workspace.ensure()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless, slow_mo=150)
        context = browser.new_context(
            viewport={"width": 1280, "height": 900},
            user_agent=USER_AGENT,
        )
        page = context.new_page()

        print(f"올리브영 접속: {url}")
        page.goto(url, wait_until="domcontentloaded", timeout=45000)
        try:
            page.wait_for_load_state("networkidle", timeout=15000)
        except Exception:
            pass
        _close_popups(page)

        # 1) 제품 기본 정보 + 대표 이미지
        info = _collect_product_info(page, goods_no, url)
        product.name = re.sub(r"\s*\|.*$", "", info["product_name"]).strip()
        product.brand = info["brand"]
        product.price_display = info["price_display"]
        (ws.outputs_dir / "product_info.json").write_text(
            json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        hero_dest = ws.assets_dir / "packaging.jpg"
        if _download_hero_image(context, info["hero_image_url"], hero_dest):
            print(f"대표 이미지 저장: {hero_dest}")
        else:
            print("대표 이미지 다운로드 실패 — assets/ 에 수동으로 넣어주세요.")

        # 2) 상세 텍스트 (USP 분석 입력용)
        expanded = _expand_detail(page)
        detail_text = extract_all_text(context, page)
        (ws.outputs_dir / "detail_text.txt").write_text(detail_text, encoding="utf-8")
        print(f"상세 텍스트 저장: {len(detail_text):,}자 (더보기 클릭 {'성공' if expanded else '실패'})")

        # 3) 리뷰
        result = ReviewResult(goods_no=goods_no)
        if _open_review_tab(page):
            try:
                page.wait_for_selector("text=/TOP \\d+/", timeout=15000)
            except Exception:
                page.wait_for_timeout(5000)
            for _ in range(5):
                page.evaluate("window.scrollBy(0, 1000)")
                page.wait_for_timeout(1200)

            raw_text = extract_all_text(context, page)
            result.raw_text_chars = len(raw_text)
            result.rating, result.review_count = parse_rating_stats(raw_text)
            parsed = parse_reviews(raw_text, limit=review_limit)
            result.reviews = [asdict(r) for r in parsed]

            if len(parsed) >= 5:
                result.quality = "ok"
            elif parsed:
                result.quality = "partial"
                result.note = "파싱된 리뷰가 5개 미만입니다. UI 변경 여부를 확인하세요."
            else:
                result.quality = "failed"
                result.note = "리뷰 파싱 0건. raw 텍스트를 review_raw.txt로 저장했습니다."
                (ws.outputs_dir / "review_raw.txt").write_text(raw_text, encoding="utf-8")
        else:
            result.note = "리뷰 탭 클릭 실패."

        (ws.outputs_dir / "review_result.json").write_text(
            json.dumps(asdict(result), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        write_review_report(result, product.name, url, ws.outputs_dir / "reviews.md")
        print(f"리뷰 수집: {len(result.reviews)}건 (품질: {result.quality})")

        page.screenshot(path=str(ws.outputs_dir / "collect_final.png"))
        browser.close()

    product.save()
    print(f"제품 등록 완료: {product.product_id} — {product.name}")
    print("다음 단계: detail_text.txt 기반으로 USP를 정리해 product.json의 usp에 채우거나,")
    print(f"  python -m reels usp {product.product_id} --file <usp.md> 로 입력하세요.")
    return product
