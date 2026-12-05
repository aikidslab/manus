"""릴스 스튜디오 로컬 웹 서버.

실행: python -m reels ui
보안: 127.0.0.1 바인딩 (로컬 전용). 파일 접근은 workspace 내 화이트리스트로 제한.
"""

from __future__ import annotations

import asyncio
import json
import threading
import webbrowser
from pathlib import Path

from flask import Flask, jsonify, request, send_file, abort

from reels.categories import PRESETS
from reels.config import MANAGED_ENV_KEYS, read_env_values, write_env_values
from reels.paths import Workspace, list_products
from reels.product import Product, parse_usp_text, register_manual
from reels.webapp.jobs import JobManager

STATIC_DIR = Path(__file__).parent / "static"

app = Flask(__name__)
jobs = JobManager()


# ---------- 헬퍼 ----------

def product_status(product: Product) -> dict:
    ws = product.workspace
    return {
        "packaging": ws.packaging_image() is not None,
        "usp_count": len(product.usp),
        "reviews": (ws.outputs_dir / "review_result.json").exists(),
        "prompts": ws.character_prompt.exists() and ws.kling_intro_prompt.exists(),
        "character": ws.character_image.exists(),
        "video": any(ws.kling_dir.glob("*.mp4")),
        "flow": (ws.flow_prompts_dir / "flow_prompt_v1.json").exists(),
        "script": (ws.outputs_dir / "script.md").exists(),
    }


def product_summary(product: Product) -> dict:
    data = {
        "product_id": product.product_id,
        "name": product.name,
        "brand": product.brand,
        "category": product.category,
        "source_type": product.source_type,
        "source_url": product.source_url,
        "price_display": product.price_display,
        "packaging_description": product.packaging_description,
        "usp": product.usp,
        "status": product_status(product),
        "busy": jobs.has_active_for(product.product_id),
    }
    ws = product.workspace
    review_file = ws.outputs_dir / "review_result.json"
    if review_file.exists():
        try:
            review = json.loads(review_file.read_text(encoding="utf-8"))
            data["review_summary"] = {
                "quality": review.get("quality"),
                "count": len(review.get("reviews", [])),
                "rating": review.get("rating"),
                "review_count": review.get("review_count"),
            }
        except Exception:
            pass
    return data


TEXT_FILES = {
    "character_prompt": lambda ws: ws.character_prompt,
    "kling_prompt": lambda ws: ws.kling_intro_prompt,
    "flow": lambda ws: ws.flow_prompts_dir / "flow_prompt_v1.json",
    "script": lambda ws: ws.outputs_dir / "script.md",
    "detail_text": lambda ws: ws.outputs_dir / "detail_text.txt",
    "reviews": lambda ws: ws.outputs_dir / "reviews.md",
}


def _load_product_or_404(product_id: str) -> Product:
    try:
        return Product.load(product_id)
    except FileNotFoundError:
        abort(404, description=f"제품을 찾을 수 없습니다: {product_id}")


# ---------- 페이지 ----------

@app.get("/")
def index():
    return send_file(STATIC_DIR / "index.html")


# ---------- 설정 API (키는 이 컴퓨터의 .env에만 저장, 응답은 항상 마스킹) ----------

SECRET_KEYS = {"GEMINI_API_KEY", "KLING_ACCESS_KEY", "KLING_SECRET_KEY"}


def _mask(value: str) -> str:
    if len(value) <= 8:
        return "•" * len(value)
    return "•" * 8 + value[-4:]


def _settings_payload() -> dict:
    values = read_env_values()
    payload = {}
    for key in MANAGED_ENV_KEYS:
        value = values.get(key, "")
        payload[key] = {
            "set": bool(value),
            "preview": (_mask(value) if key in SECRET_KEYS else value) if value else "",
        }
    return payload


@app.get("/api/settings")
def api_settings_get():
    return jsonify(_settings_payload())


@app.put("/api/settings")
def api_settings_put():
    payload = request.json or {}
    updates = {}
    for key, value in payload.items():
        if key not in MANAGED_ENV_KEYS:
            abort(400, description=f"알 수 없는 설정 키: {key}")
        if not isinstance(value, str):
            abort(400, description=f"{key} 값은 문자열이어야 합니다.")
        updates[key] = value
    write_env_values(updates)
    return jsonify(_settings_payload())


# ---------- 제품 API ----------

@app.get("/api/meta")
def api_meta():
    return jsonify({
        "categories": [
            {"key": preset.key, "label": preset.label_ko}
            for preset in PRESETS.values()
        ],
    })


@app.get("/api/products")
def api_products():
    return jsonify([product_summary(Product.load(pid)) for pid in list_products()])


@app.get("/api/products/<product_id>")
def api_product(product_id: str):
    return jsonify(product_summary(_load_product_or_404(product_id)))


@app.post("/api/products/init")
def api_init():
    form = request.form
    product_id = (form.get("product_id") or "").strip()
    name = (form.get("name") or "").strip()
    if not product_id or not name:
        abort(400, description="product_id와 name은 필수입니다.")
    if Workspace(product_id).exists():
        abort(409, description=f"이미 존재하는 제품 ID입니다: {product_id}")
    image = request.files.get("image")
    if not image or not image.filename:
        abort(400, description="포장 이미지 파일이 필요합니다.")

    suffix = Path(image.filename).suffix.lower() or ".jpg"
    if suffix not in (".jpg", ".jpeg", ".png", ".webp"):
        abort(400, description=f"지원하지 않는 이미지 형식: {suffix}")

    ws = Workspace(product_id).ensure()
    dest = ws.assets_dir / f"packaging{suffix}"
    image.save(dest)

    product = register_manual(
        product_id,
        name,
        dest,
        parse_usp_text(form.get("usp_text") or "") or ["(USP 미입력)"],
        category=form.get("category") or "generic",
        brand=form.get("brand") or "",
        packaging_description=form.get("packaging") or "",
        target_audience=form.get("audience") or "",
        price_display=form.get("price") or "",
    )
    if product.usp == ["(USP 미입력)"]:
        product.usp = []
        product.save()
    return jsonify(product_summary(product))


@app.post("/api/products/collect")
def api_collect():
    url = (request.json or {}).get("url", "").strip()
    if "oliveyoung" not in url or "goodsNo=" not in url:
        abort(400, description="올리브영 상품 상세 URL(goodsNo 포함)을 입력하세요.")

    def run(job):
        from reels.collectors import oliveyoung
        oliveyoung.collect(url)

    job = jobs.submit("collect", f"올리브영 수집: {url[:60]}", run)
    return jsonify(job.to_dict())


@app.put("/api/products/<product_id>/usp")
def api_usp(product_id: str):
    product = _load_product_or_404(product_id)
    payload = request.json or {}
    if "text" in payload:
        product.usp = parse_usp_text(payload["text"])
    elif "items" in payload:
        product.usp = [item.strip() for item in payload["items"] if item.strip()]
    else:
        abort(400, description="text 또는 items가 필요합니다.")
    product.save()
    return jsonify(product_summary(product))


@app.post("/api/products/<product_id>/prompts")
def api_prompts(product_id: str):
    from reels import prompts
    product = _load_product_or_404(product_id)
    written = prompts.generate_all(product)
    return jsonify({"written": [str(p) for p in written],
                    "product": product_summary(product)})


@app.post("/api/products/<product_id>/character")
def api_character(product_id: str):
    product = _load_product_or_404(product_id)
    if jobs.has_active_for(product_id):
        abort(409, description="이 제품의 다른 작업이 진행 중입니다.")

    def run(job):
        from reels.generators import character_image
        character_image.generate(Product.load(product_id))

    job = jobs.submit("character", f"캐릭터 이미지 생성: {product.name}", run,
                      product_id=product_id)
    return jsonify(job.to_dict())


@app.post("/api/products/<product_id>/video")
def api_video(product_id: str):
    product = _load_product_or_404(product_id)
    if jobs.has_active_for(product_id):
        abort(409, description="이 제품의 다른 작업이 진행 중입니다.")
    payload = request.json or {}
    download_only = bool(payload.get("download_only"))

    ws = product.workspace
    if not download_only:
        if not ws.kling_intro_prompt.exists():
            abort(400, description="Kling 프롬프트가 없습니다. 먼저 '프롬프트 생성'을 실행하세요.")
        if not ws.character_image.exists() and not ws.packaging_image():
            abort(400, description="업로드할 이미지가 없습니다. 캐릭터 이미지를 먼저 생성하세요.")

    def run(job):
        from reels.generators.kling_video import KlingConfig, run as kling_run

        async def wait_hook(message: str) -> None:
            job.status = "waiting_user"
            job.waiting_message = message
            print(f"[사용자 확인 필요] {message}")
            while not job.resume_event.is_set():
                await asyncio.sleep(1)
            job.resume_event.clear()
            job.waiting_message = ""
            job.status = "running"

        product_now = Product.load(product_id)
        ws_now = product_now.workspace
        image = ws_now.character_image if ws_now.character_image.exists() else ws_now.packaging_image()
        prompt = (ws_now.kling_intro_prompt.read_text(encoding="utf-8").strip()
                  if ws_now.kling_intro_prompt.exists() else "")
        cfg = KlingConfig(
            prompt=prompt,
            image_path=image or Path("/nonexistent"),
            output_dir=ws_now.kling_dir,
            aspect_ratio=payload.get("aspect_ratio", "9:16"),
            duration=payload.get("duration", "5s"),
            timeout_minutes=int(payload.get("timeout_minutes", 25)),
            download_only=download_only,
            interactive=False,
            keep_open_on_error=False,
            wait_hook=wait_hook,
        )
        code = asyncio.run(kling_run(cfg))
        if code != 0:
            raise RuntimeError(f"Kling 자동화가 코드 {code}로 종료되었습니다. 스크린샷을 확인하세요.")

    title = ("Kling 다운로드 재시도" if download_only else "Kling 인트로 생성") + f": {product.name}"
    job = jobs.submit("video", title, run, product_id=product_id)
    return jsonify(job.to_dict())


# ---------- 파일 API ----------

@app.get("/api/products/<product_id>/text/<key>")
def api_text_get(product_id: str, key: str):
    product = _load_product_or_404(product_id)
    if key not in TEXT_FILES:
        abort(404)
    path = TEXT_FILES[key](product.workspace)
    if not path.exists():
        return jsonify({"exists": False, "content": ""})
    return jsonify({"exists": True, "content": path.read_text(encoding="utf-8")})


@app.put("/api/products/<product_id>/text/<key>")
def api_text_put(product_id: str, key: str):
    product = _load_product_or_404(product_id)
    if key not in TEXT_FILES or key in ("detail_text", "reviews"):
        abort(400, description="이 파일은 편집할 수 없습니다.")
    content = (request.json or {}).get("content", "")
    path = TEXT_FILES[key](product.workspace)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return jsonify({"ok": True})


@app.get("/api/products/<product_id>/image/<kind>")
def api_image(product_id: str, kind: str):
    product = _load_product_or_404(product_id)
    ws = product.workspace
    if kind == "packaging":
        path = ws.packaging_image()
    elif kind == "character":
        path = ws.character_image if ws.character_image.exists() else None
    else:
        abort(404)
    if not path:
        abort(404)
    return send_file(path)


@app.get("/api/products/<product_id>/video-file")
def api_video_file(product_id: str):
    product = _load_product_or_404(product_id)
    videos = sorted(product.workspace.kling_dir.glob("*.mp4"),
                    key=lambda p: p.stat().st_mtime, reverse=True)
    if not videos:
        abort(404)
    return send_file(videos[0])


# ---------- 작업 API ----------

@app.get("/api/jobs")
def api_jobs():
    active = jobs.active()
    return jsonify({
        "active": active.to_dict() if active else None,
        "recent": [job.to_dict(log_tail=0) for job in jobs.recent()],
    })


@app.get("/api/jobs/<job_id>")
def api_job(job_id: str):
    job = jobs.get(job_id)
    if not job:
        abort(404)
    return jsonify(job.to_dict())


@app.post("/api/jobs/<job_id>/resume")
def api_job_resume(job_id: str):
    if not jobs.resume(job_id):
        abort(409, description="대기 상태의 작업이 아닙니다.")
    return jsonify({"ok": True})


@app.errorhandler(400)
@app.errorhandler(404)
@app.errorhandler(409)
def handle_error(err):
    return jsonify({"error": getattr(err, "description", str(err))}), err.code


def run_server(host: str = "127.0.0.1", port: int = 8765, open_browser: bool = True) -> None:
    url = f"http://{host}:{port}"
    print(f"릴스 스튜디오: {url}")
    if open_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    app.run(host=host, port=port, debug=False, threaded=True)
