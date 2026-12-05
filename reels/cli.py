"""릴스 파이프라인 CLI.

사용 예
  # 올리브영 제품 (뷰티 특화): URL 하나로 수집 + 등록
  python -m reels collect --url "https://www.oliveyoung.co.kr/store/goods/getGoodsDetail.do?goodsNo=A000000171427"

  # 일반 제품: 포장 이미지 + USP만으로 등록
  python -m reels init my-tumbler --name "스텐 텀블러 500ml" --image ./tumbler.png \\
      --usp ./usp.md --category generic --packaging "matte black stainless tumbler with bamboo lid"

  # 이후 공통 파이프라인
  python -m reels usp <product_id> --file usp.md   # USP 입력/갱신
  python -m reels prompts <product_id>             # 프롬프트 3종 생성
  python -m reels character <product_id>           # Gemini 캐릭터 이미지 생성
  python -m reels video <product_id>               # Kling 인트로 영상 자동 생성
  python -m reels status <product_id>              # 진행 상태 확인
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from reels.categories import PRESETS
from reels.paths import list_products
from reels.product import Product, parse_usp_file, register_manual


def cmd_list(_args: argparse.Namespace) -> int:
    products = list_products()
    if not products:
        print("등록된 제품이 없습니다. 'init' 또는 'collect'로 등록하세요.")
        return 0
    for product_id in products:
        product = Product.load(product_id)
        print(f"- {product_id}: {product.name} [{product.category}] ({product.source_type})")
    return 0


def cmd_init(args: argparse.Namespace) -> int:
    usp_items = parse_usp_file(Path(args.usp).expanduser()) if args.usp else []
    product = register_manual(
        args.product_id,
        args.name,
        Path(args.image).expanduser(),
        usp_items,
        category=args.category,
        brand=args.brand or "",
        packaging_description=args.packaging or "",
        target_audience=args.audience or "",
        price_display=args.price or "",
    )
    print(f"제품 등록 완료: {product.product_id} — {product.name} [{product.category}]")
    print(f"매니페스트: {product.workspace.manifest}")
    print("다음 단계: python -m reels prompts", product.product_id)
    return 0


def cmd_collect(args: argparse.Namespace) -> int:
    from reels.collectors import oliveyoung
    oliveyoung.collect(args.url, headless=args.headless, review_limit=args.review_limit)
    return 0


def cmd_usp(args: argparse.Namespace) -> int:
    product = Product.load(args.product_id)
    if args.file:
        product.usp = parse_usp_file(Path(args.file).expanduser())
    elif args.items:
        product.usp = args.items
    else:
        print("--file 또는 --items 로 USP를 입력하세요.")
        return 1
    product.save()
    print(f"USP {len(product.usp)}건 저장:")
    for item in product.usp:
        print(f"  - {item}")
    return 0


def cmd_prompts(args: argparse.Namespace) -> int:
    from reels import prompts
    product = Product.load(args.product_id)
    if not product.usp:
        print("경고: USP가 비어 있습니다. 'usp' 명령으로 먼저 채우면 프롬프트 품질이 좋아집니다.")
    written = prompts.generate_all(product)
    print("프롬프트 생성 완료:")
    for path in written:
        print(f"  - {path}")
    return 0


def cmd_character(args: argparse.Namespace) -> int:
    from reels.generators import character_image
    product = Product.load(args.product_id)
    dest = character_image.generate(product)
    print(f"캐릭터 이미지 생성 완료: {dest}")
    return 0


def cmd_video(args: argparse.Namespace) -> int:
    from reels.generators.kling_video import KlingConfig, run

    product = Product.load(args.product_id)
    ws = product.workspace

    if args.prompt_file:
        prompt = Path(args.prompt_file).expanduser().read_text(encoding="utf-8").strip()
    elif ws.kling_intro_prompt.exists():
        prompt = ws.kling_intro_prompt.read_text(encoding="utf-8").strip()
    else:
        print("Kling 프롬프트가 없습니다. 먼저 'prompts' 명령을 실행하세요.")
        return 1

    if args.image:
        image_path = Path(args.image).expanduser()
    elif ws.character_image.exists():
        image_path = ws.character_image
    else:
        packaging = ws.packaging_image()
        if not packaging:
            print("업로드할 이미지가 없습니다. 'character' 명령으로 캐릭터 이미지를 먼저 만드세요.")
            return 1
        print(f"캐릭터 이미지가 없어 포장 이미지를 사용합니다: {packaging}")
        image_path = packaging

    cfg = KlingConfig(
        prompt=prompt,
        image_path=image_path,
        output_dir=ws.kling_dir,
        aspect_ratio=args.aspect_ratio,
        duration=args.duration,
        timeout_minutes=args.timeout_minutes,
        headless=args.headless,
        interactive=not args.no_interactive,
        download_only=args.download_only,
        click_generate=not args.no_generate,
    )
    return asyncio.run(run(cfg))


def cmd_ui(args: argparse.Namespace) -> int:
    from reels.webapp.server import run_server
    run_server(host=args.host, port=args.port, open_browser=not args.no_browser)
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    product = Product.load(args.product_id)
    ws = product.workspace

    def mark(condition: bool) -> str:
        return "✅" if condition else "⬜"

    print(f"# {product.name} ({product.product_id}) [{product.category}]")
    print(f"{mark(True)} 제품 등록 ({product.source_type})")
    print(f"{mark(ws.packaging_image() is not None)} 포장/누끼 이미지 (assets/)")
    print(f"{mark(bool(product.usp))} USP ({len(product.usp)}건)")
    print(f"{mark((ws.outputs_dir / 'review_result.json').exists())} 리뷰 수집 (올리브영 전용)")
    print(f"{mark(ws.character_prompt.exists())} 캐릭터 프롬프트")
    print(f"{mark(ws.character_image.exists())} 캐릭터 이미지")
    print(f"{mark(ws.kling_intro_prompt.exists())} Kling 인트로 프롬프트")
    print(f"{mark(any(ws.kling_dir.glob('*.mp4')))} Kling 인트로 영상")
    print(f"{mark((ws.flow_prompts_dir / 'flow_prompt_v1.json').exists())} Flow 본편 프롬프트 골격")
    print(f"{mark((ws.outputs_dir / 'script.md').exists())} 대본 (script.md — LLM/수동 작성)")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="reels",
        description="제품 릴스 제작 자동화 파이프라인 (뷰티 특화 + 일반 제품 지원)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("list", help="등록된 제품 목록")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("init", help="수동 제품 등록 (포장 이미지 + USP)")
    p.add_argument("product_id", help="제품 식별자 (폴더명, 예: my-tumbler)")
    p.add_argument("--name", required=True, help="제품명")
    p.add_argument("--image", required=True, help="포장/누끼 이미지 경로")
    p.add_argument("--usp", help="USP 텍스트/마크다운 파일 (불릿 또는 줄 단위)")
    p.add_argument("--category", default="generic", choices=sorted(PRESETS),
                   help="카테고리 프리셋")
    p.add_argument("--brand", help="브랜드명")
    p.add_argument("--packaging", help="포장 외형 영문 설명 (프롬프트 품질 향상)")
    p.add_argument("--audience", help="타깃 시청자")
    p.add_argument("--price", help="표시 가격")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("collect", help="올리브영 URL 수집 등록 (뷰티 특화)")
    p.add_argument("--url", required=True, help="올리브영 제품 상세 URL")
    p.add_argument("--headless", action="store_true", help="헤드리스 브라우저 사용")
    p.add_argument("--review-limit", type=int, default=10, help="수집 리뷰 개수")
    p.set_defaults(func=cmd_collect)

    p = sub.add_parser("usp", help="USP 입력/갱신")
    p.add_argument("product_id")
    p.add_argument("--file", help="USP 파일 경로")
    p.add_argument("--items", nargs="+", help="USP 항목을 직접 나열")
    p.set_defaults(func=cmd_usp)

    p = sub.add_parser("prompts", help="캐릭터/인트로/본편 프롬프트 생성")
    p.add_argument("product_id")
    p.set_defaults(func=cmd_prompts)

    p = sub.add_parser("character", help="Gemini로 캐릭터 이미지 생성")
    p.add_argument("product_id")
    p.set_defaults(func=cmd_character)

    p = sub.add_parser("video", help="Kling 인트로 영상 자동 생성")
    p.add_argument("product_id")
    p.add_argument("--prompt-file", help="프롬프트 파일 경로 (기본: workspace의 kling_intro_prompt.txt)")
    p.add_argument("--image", help="업로드 이미지 경로 (기본: 캐릭터 이미지)")
    p.add_argument("--aspect-ratio", default="9:16", choices=["9:16", "16:9", "1:1"])
    p.add_argument("--duration", default="5s")
    p.add_argument("--timeout-minutes", type=int, default=25)
    p.add_argument("--headless", action="store_true")
    p.add_argument("--no-interactive", action="store_true", help="로그인/오류 시 입력 대기 없이 실패 처리")
    p.add_argument("--no-generate", action="store_true", help="Generate 자동 클릭 생략 (설정까지만)")
    p.add_argument("--download-only", action="store_true", help="이미 생성된 영상 다운로드만 재시도")
    p.set_defaults(func=cmd_video)

    p = sub.add_parser("status", help="제품 진행 상태 확인")
    p.add_argument("product_id")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("ui", help="웹 대시보드 실행 (브라우저 UI)")
    p.add_argument("--host", default="127.0.0.1", help="바인딩 주소 (기본: 로컬 전용)")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-browser", action="store_true", help="브라우저 자동 열기 생략")
    p.set_defaults(func=cmd_ui)

    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        sys.exit(args.func(args))
    except (FileNotFoundError, ValueError, KeyError, RuntimeError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        sys.exit(1)
