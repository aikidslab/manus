"""Kling AI 인트로 영상 생성 자동화 (브라우저 기반).

kling_video_gen.py(legacy)를 재구성한 모듈. 주요 변경점:
- 제품 하드코딩 제거: 프롬프트는 workspace 파일 또는 인자로 주입
- 종료 로직 정리: 어떤 경로로 끝나든 컨텍스트를 반드시 정리 (인스턴스 누수 방지)
- 플랫폼별 전체선택 키 (macOS: Meta+A, 그 외: Control+A)
- ~/Downloads 폴백은 클릭 이전 스냅샷과 비교해 '새로 생긴' mp4만 인정
- download_only 모드: 이미 생성된 영상의 다운로드만 재시도 (구 kling_download_v3 대체)

주의: Kling UI는 수시로 바뀐다. selector 후보를 다중화했고, 실패 시 스크린샷을
남겨 수동 이어가기가 가능하게 한다. 장기적으로는 Kling 공식 API 전환을 권장.
"""

from __future__ import annotations

import asyncio
import platform
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from playwright.async_api import async_playwright, Page, BrowserContext, Locator

from reels.config import default_kling_profile_dir

KLING_VIDEO_URL = "https://kling.ai/app/video/new?ac=1"
IMAGE_ACCEPT_PATTERN = re.compile(r"(image|jpg|jpeg|png|webp|gif)", re.IGNORECASE)
SELECT_ALL_KEY = "Meta+A" if platform.system() == "Darwin" else "Control+A"


class KlingAutomationError(RuntimeError):
    """Kling 자동화 단계의 복구 가능한 실패."""


@dataclass
class KlingConfig:
    prompt: str
    image_path: Path
    output_dir: Path
    url: str = KLING_VIDEO_URL
    profile_dir: Path = field(default_factory=default_kling_profile_dir)
    aspect_ratio: str = "9:16"
    duration: str = "5s"
    timeout_minutes: int = 25
    poll_seconds: int = 30
    viewport: dict = field(default_factory=lambda: {"width": 1280, "height": 900})
    channel: str = "chrome"
    headless: bool = False
    interactive: bool = True
    click_generate: bool = True
    wait_complete: bool = True
    download: bool = True
    keep_open_on_error: bool = True
    initial_wait_seconds: float = 5.0
    default_timeout_ms: int = 15000
    navigation_timeout_ms: int = 60000
    download_only: bool = False
    # 수동 개입 대기 방식 커스터마이즈 (웹 UI 등). async callable(message) -> None.
    # None이면 콘솔 Enter 입력을 기다린다.
    wait_hook: Optional[object] = None


async def wait_user(message: str, *, enabled: bool = True, hook=None) -> None:
    if hook is not None:
        await hook(message)
        return
    if not enabled:
        raise KlingAutomationError(message)
    print(message)
    await asyncio.get_event_loop().run_in_executor(None, input)


async def safe_screenshot(page: Page, output_dir: Path, name: str) -> Optional[Path]:
    try:
        path = output_dir / name
        await page.screenshot(path=str(path), full_page=True)
        print(f"스크린샷 저장: {path}")
        return path
    except Exception as exc:
        print(f"스크린샷 저장 실패: {exc}")
        return None


async def first_visible_locator(page: Page, selectors: Iterable[str], timeout_ms: int = 2500) -> Optional[Locator]:
    for selector in selectors:
        locator = page.locator(selector).first
        try:
            await locator.wait_for(state="visible", timeout=timeout_ms)
            return locator
        except Exception:
            continue
    return None


async def click_text_candidate(page: Page, candidates: Iterable[str], *, exact: bool = False, timeout_ms: int = 1500) -> bool:
    for text in candidates:
        locators = [
            page.get_by_role("button", name=re.compile(re.escape(text), re.IGNORECASE)),
            page.get_by_text(text, exact=exact),
        ]
        for locator in locators:
            try:
                await locator.first.wait_for(state="visible", timeout=timeout_ms)
                await locator.first.click(timeout=timeout_ms)
                print(f"클릭 완료: {text}")
                return True
            except Exception:
                continue
    return False


async def detect_login_required(page: Page) -> bool:
    try:
        text = await page.evaluate("() => document.body.innerText.slice(0, 1500)")
    except Exception:
        return False
    markers = ["Log in", "Sign in", "Sign up", "로그인", "Continue with Google"]
    return any(marker.lower() in text.lower() for marker in markers)


async def fill_prompt(page: Page, prompt: str) -> None:
    print("프롬프트 입력 필드 탐색 중")
    selectors = ["[contenteditable='true']", "[role='textbox']", "textarea"]
    prompt_area = await first_visible_locator(page, selectors, timeout_ms=5000)
    if not prompt_area:
        raise KlingAutomationError("프롬프트 입력 필드를 찾지 못했습니다.")

    await prompt_area.click()
    await page.keyboard.press(SELECT_ALL_KEY)
    await page.keyboard.press("Backspace")
    await asyncio.sleep(0.3)
    try:
        await prompt_area.fill(prompt)
    except Exception:
        await page.keyboard.type(prompt, delay=2)
    print("프롬프트 입력 완료")


async def upload_image(page: Page, image_path: Path) -> None:
    print("캐릭터 이미지 업로드 input 탐색 중")
    file_inputs = await page.query_selector_all("input[type='file']")
    if not file_inputs:
        raise KlingAutomationError("file input을 찾지 못했습니다.")

    selected = None
    for idx, file_input in enumerate(file_inputs):
        accept = await file_input.get_attribute("accept") or ""
        if not accept or IMAGE_ACCEPT_PATTERN.search(accept):
            selected = file_input
            break
    if selected is None:
        selected = file_inputs[0]

    await selected.set_input_files(str(image_path))
    await asyncio.sleep(3)
    print(f"이미지 업로드 완료: {image_path}")


async def set_aspect_ratio(page: Page, aspect_ratio: str) -> bool:
    print(f"비율 설정 시도: {aspect_ratio}")
    ratio_candidates = [aspect_ratio, aspect_ratio.replace(":", " : ")]
    if await click_text_candidate(page, ratio_candidates, exact=True, timeout_ms=1800):
        return True

    await click_text_candidate(page, ["Aspect Ratio", "Ratio", "비율", "16:9", "9:16"], timeout_ms=1200)
    await asyncio.sleep(0.5)
    if await click_text_candidate(page, ratio_candidates, exact=True, timeout_ms=2500):
        return True

    print("비율 설정 자동화 실패 — 기본값으로 진행합니다. 스크린샷에서 확인하세요.")
    return False


async def set_duration_if_visible(page: Page, duration: str) -> bool:
    candidates = [duration, duration.replace("s", " s")]
    ok = await click_text_candidate(page, candidates, exact=True, timeout_ms=1200)
    if not ok:
        print(f"영상 길이({duration}) 자동 설정 건너뜀 — Kling 기본값 사용.")
    return ok


async def click_generate(page: Page) -> None:
    print("Generate 버튼 탐색 중")
    button_candidates = [
        "button:has-text('Generate')",
        "button:has-text('Create')",
        "button:has-text('생성')",
        "[role='button']:has-text('Generate')",
        "[role='button']:has-text('Create')",
    ]
    for selector in button_candidates:
        locator = page.locator(selector).last
        try:
            await locator.wait_for(state="visible", timeout=3000)
            disabled = await locator.get_attribute("disabled")
            aria_disabled = await locator.get_attribute("aria-disabled")
            if disabled is not None or aria_disabled == "true":
                continue
            await locator.scroll_into_view_if_needed(timeout=2000)
            await locator.click(timeout=5000)
            print("Generate 버튼 클릭 완료")
            return
        except Exception:
            continue

    # 폴백: 마지막 활성 버튼 후보 클릭
    buttons = page.locator("button, [role='button']")
    count = await buttons.count()
    for index in range(count - 1, -1, -1):
        button = buttons.nth(index)
        try:
            text = (await button.inner_text(timeout=800)).strip()
            box = await button.bounding_box(timeout=800)
            if not box or box["width"] < 40 or box["height"] < 24:
                continue
            if await button.get_attribute("disabled") is not None:
                continue
            if text and any(skip in text.lower() for skip in ["login", "sign", "upgrade"]):
                continue
            await button.scroll_into_view_if_needed(timeout=1000)
            await button.click(timeout=3000)
            print(f"Generate 후보 버튼 클릭: text='{text}'")
            return
        except Exception:
            continue

    raise KlingAutomationError("Generate 버튼을 찾거나 클릭하지 못했습니다.")


async def wait_generation_complete(page: Page, cfg: KlingConfig) -> bool:
    print(f"생성 완료 감지 시작: 최대 {cfg.timeout_minutes}분, {cfg.poll_seconds}초 간격")
    started_at = time.monotonic()
    timeout_seconds = cfg.timeout_minutes * 60
    last_screenshot_at = 0.0

    completion_selectors = [
        "video",
        "button:has-text('Download')",
        "[role='button']:has-text('Download')",
        "button:has-text('다운로드')",
        "text=Extract Frame",
        "text=Lip Sync",
    ]
    progress_markers = ["generating", "in queue", "processing", "생성 중", "대기", "처리"]

    while time.monotonic() - started_at < timeout_seconds:
        elapsed = int(time.monotonic() - started_at)
        for selector in completion_selectors:
            try:
                locator = page.locator(selector).first
                if await locator.count() > 0 and await locator.is_visible(timeout=500):
                    print(f"생성 완료 후보 감지: {selector}, 경과 {elapsed}초")
                    await safe_screenshot(page, cfg.output_dir, "kling_generation_complete.png")
                    return True
            except Exception:
                continue

        try:
            body_text = (await page.evaluate("() => document.body.innerText.slice(0, 3000)")).lower()
            state = "진행 중" if any(m in body_text for m in progress_markers) else "확인 중"
            print(f"생성 {state}: 경과 {elapsed}초")
        except Exception:
            print(f"상태 확인 실패: 경과 {elapsed}초")

        if elapsed - last_screenshot_at >= 300:
            await safe_screenshot(page, cfg.output_dir, f"kling_progress_{elapsed}s.png")
            last_screenshot_at = float(elapsed)

        await asyncio.sleep(cfg.poll_seconds)

    print("생성 완료 감지 타임아웃")
    await safe_screenshot(page, cfg.output_dir, "kling_generation_timeout.png")
    return False


def _snapshot_downloads() -> set[Path]:
    downloads = Path.home() / "Downloads"
    if not downloads.exists():
        return set()
    return set(downloads.glob("*.mp4"))


async def try_download_result(page: Page, cfg: KlingConfig) -> Optional[Path]:
    """Videos 탭 활성화 후 #icon-download 버튼 → MP4 옵션 클릭으로 결과를 저장한다."""
    print("결과 다운로드 시도")
    output_dir = cfg.output_dir
    downloaded: list[Path] = []
    download_event = asyncio.Event()
    downloads_before = _snapshot_downloads()

    def unique_target(filename: str) -> Path:
        safe = Path(filename).name or "kling_result.mp4"
        target = output_dir / safe
        index = 1
        while target.exists():
            target = output_dir / f"{Path(safe).stem}_{index}{Path(safe).suffix or '.mp4'}"
            index += 1
        return target

    async def save_download(download) -> None:
        try:
            target = unique_target(download.suggested_filename or "kling_result.mp4")
            await download.save_as(str(target))
            downloaded.append(target)
            print(f"다운로드 저장 완료: {target}")
        except Exception as exc:
            print(f"다운로드 저장 실패: {exc}")
        finally:
            download_event.set()

    def handle_download(download) -> None:
        asyncio.create_task(save_download(download))

    page.on("download", handle_download)
    try:
        # Videos 탭 활성화
        for selector in ("button:has-text('Videos')", "[role='tab']:has-text('Videos')", "text=Videos"):
            try:
                locator = page.locator(selector).first
                await locator.wait_for(state="visible", timeout=2500)
                await locator.click(timeout=3000)
                print(f"Videos 탭 클릭: {selector}")
                break
            except Exception:
                continue

        await asyncio.sleep(1)
        for _ in range(2):
            await page.keyboard.press("Escape")
            await asyncio.sleep(0.5)

        await safe_screenshot(page, output_dir, "kling_before_download_click.png")

        clicked = await page.evaluate("""() => {
            const uses = document.querySelectorAll('use[*|href="#icon-download"], use[href="#icon-download"]');
            for (const use of uses) {
                let el = use.parentElement;
                for (let i = 0; i < 5; i++) {
                    if (!el) break;
                    if (el.tagName === 'BUTTON' || el.getAttribute('role') === 'button' ||
                        el.classList.contains('el-dropdown') || el.onclick ||
                        (el.tagName === 'DIV' && String(el.className).includes('icon'))) {
                        el.click();
                        return {success: true, tag: el.tagName};
                    }
                    el = el.parentElement;
                }
            }
            return {success: false, msg: 'no icon-download clickable parent found'};
        }""")
        print(f"다운로드 아이콘 클릭 결과: {clicked}")
        await asyncio.sleep(2)

        # 드롭다운이 열렸다면 MP4 옵션 클릭
        try:
            mp4_clicked = await page.evaluate("""() => {
                const dropdowns = document.querySelectorAll('.download-dropdown');
                for (const dd of dropdowns) {
                    const style = window.getComputedStyle(dd);
                    if (style.display !== 'none' && style.visibility !== 'hidden') {
                        const items = dd.querySelectorAll('.download-option-item-wrapper, .el-dropdown-menu__item');
                        for (const item of items) {
                            if (item.textContent.includes('MP4')) { item.click(); return {success: true}; }
                        }
                    }
                }
                const visibleMP4 = Array.from(document.querySelectorAll('*')).find(el =>
                    el.textContent?.trim() === 'MP4' && el.offsetParent !== null);
                if (visibleMP4) { visibleMP4.click(); return {success: true, direct: true}; }
                return {success: false};
            }""")
            print(f"MP4 옵션 클릭 결과: {mp4_clicked}")
        except Exception as exc:
            print(f"MP4 옵션 클릭 실패: {exc}")

        try:
            await asyncio.wait_for(download_event.wait(), timeout=30)
        except asyncio.TimeoutError:
            print("Playwright 다운로드 이벤트 30초 내 미감지.")

        if downloaded:
            return downloaded[0]

        # 폴백: 클릭 이후 ~/Downloads에 '새로 생긴' mp4만 인정
        new_files = _snapshot_downloads() - downloads_before
        if new_files:
            latest = max(new_files, key=lambda p: p.stat().st_mtime)
            target = unique_target(latest.name)
            shutil.copy2(latest, target)
            print(f"브라우저 다운로드 폴백 복사: {latest} -> {target}")
            return target

        print("자동 다운로드 실패 — Kling UI에서 수동 다운로드가 필요합니다.")
        await safe_screenshot(page, output_dir, "kling_download_failed.png")
        return None
    finally:
        try:
            page.remove_listener("download", handle_download)
        except Exception:
            pass


async def _prepare_page(cfg: KlingConfig) -> tuple[object, BrowserContext, Page]:
    cfg.profile_dir.mkdir(parents=True, exist_ok=True)
    playwright = await async_playwright().start()
    context = await playwright.chromium.launch_persistent_context(
        user_data_dir=str(cfg.profile_dir),
        headless=cfg.headless,
        channel=cfg.channel,
        viewport=cfg.viewport,
        accept_downloads=True,
        args=[
            "--disable-blink-features=AutomationControlled",
            "--no-default-browser-check",
            "--disable-notifications",
        ],
    )
    page = context.pages[0] if context.pages else await context.new_page()
    page.set_default_timeout(cfg.default_timeout_ms)
    page.set_default_navigation_timeout(cfg.navigation_timeout_ms)
    return playwright, context, page


async def run(cfg: KlingConfig) -> int:
    """Kling 자동화 실행. 반환: 0 성공, 2 타임아웃, 1 오류."""
    cfg.output_dir.mkdir(parents=True, exist_ok=True)
    if not cfg.download_only:
        if not cfg.prompt.strip():
            raise ValueError("프롬프트가 비어 있습니다. kling_intro_prompt.txt를 먼저 생성하세요.")
        if not cfg.image_path.exists():
            raise FileNotFoundError(f"업로드 이미지가 없습니다: {cfg.image_path}")

    playwright = context = page = None
    exit_code = 1
    try:
        print(f"Kling 자동화 시작 (프로필: {cfg.profile_dir})")
        playwright, context, page = await _prepare_page(cfg)
        await page.goto(cfg.url, wait_until="domcontentloaded", timeout=cfg.navigation_timeout_ms)
        await asyncio.sleep(cfg.initial_wait_seconds)

        if await detect_login_required(page):
            await safe_screenshot(page, cfg.output_dir, "kling_login_required.png")
            await wait_user("로그인이 필요합니다. 브라우저에서 로그인 후 계속 진행하세요.",
                            enabled=cfg.interactive, hook=cfg.wait_hook)
            await page.goto(cfg.url, wait_until="domcontentloaded", timeout=cfg.navigation_timeout_ms)
            await asyncio.sleep(cfg.initial_wait_seconds)

        if cfg.download_only:
            result = await try_download_result(page, cfg)
            exit_code = 0 if result else 2
            return exit_code

        await fill_prompt(page, cfg.prompt)
        await upload_image(page, cfg.image_path)
        if cfg.aspect_ratio:
            await set_aspect_ratio(page, cfg.aspect_ratio)
        if cfg.duration:
            await set_duration_if_visible(page, cfg.duration)
        await safe_screenshot(page, cfg.output_dir, "kling_video_ready.png")

        if not cfg.click_generate:
            await wait_user("Generate 자동 클릭이 꺼져 있습니다. 확인 후 계속 진행하면 종료합니다.",
                            enabled=cfg.interactive, hook=cfg.wait_hook)
            exit_code = 0
            return exit_code

        await click_generate(page)
        await safe_screenshot(page, cfg.output_dir, "kling_after_generate_click.png")

        if not cfg.wait_complete:
            exit_code = 0
            return exit_code

        completed = await wait_generation_complete(page, cfg)
        if completed and cfg.download:
            await try_download_result(page, cfg)
        exit_code = 0 if completed else 2
        if not completed:
            print("제한 시간 내 완료를 확인하지 못했습니다. 스크린샷/브라우저 상태를 확인하세요.")
        return exit_code

    except KeyboardInterrupt:
        print("사용자 중단")
        exit_code = 130
        return exit_code
    except Exception as exc:
        print(f"오류 발생: {exc}")
        if page:
            await safe_screenshot(page, cfg.output_dir, "kling_video_error.png")
        if cfg.keep_open_on_error and page and (cfg.interactive or cfg.wait_hook):
            try:
                await wait_user("오류가 발생했습니다. 브라우저 확인 후 계속 진행하면 종료합니다.",
                                hook=cfg.wait_hook)
            except Exception:
                pass
        exit_code = 1
        return exit_code
    finally:
        # 어떤 경로로 끝나든 리소스는 반드시 정리한다.
        if context:
            try:
                await context.close()
            except Exception:
                pass
        if playwright:
            try:
                await playwright.stop()
            except Exception:
                pass
