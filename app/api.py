"""FastAPI UI and local data operations. No remote inference or external pages."""
from __future__ import annotations
from contextlib import asynccontextmanager
from pathlib import PurePosixPath
import asyncio
import contextlib
import json
import re
import sqlite3
import tempfile

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, StrictBool
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from .inputs import MAX_COUNT, MAX_FILE, MAX_FILES, MAX_INDEX, clean_path
from .service import Busy, Desk, csv_export
from .store import NotFound
from .vision import ROOT, WEIGHTS, MissingModel


class StrictBody(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Schedule(StrictBody):
    enabled: StrictBool
    start: str | None = None
    end: str | None = None


class Review(StrictBody):
    status: str
    note: str = ""


class Recalc(StrictBody):
    dwell: float


class Repeat(Recalc):
    request_id: str


def error(message, code=400):
    return JSONResponse({"error": message, "saved": False}, status_code=code)


def create_app(directory, weights=WEIGHTS, clock=None):
    desk = Desk(directory, weights, clock)
    tempfile.tempdir = str(desk.staging)

    async def expire():
        while True:
            await asyncio.sleep(.40)
            await run_in_threadpool(desk.gate.snapshot)

    async def prepare():
        try:
            await run_in_threadpool(desk.warmup)
        except MissingModel:
            pass

    @asynccontextmanager
    async def lifespan(_app):
        scheduler = asyncio.create_task(expire())
        loading = asyncio.create_task(prepare())
        try:
            yield
        finally:
            scheduler.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await scheduler
            await loading
            if desk.gate.snapshot()["enabled"]:
                desk.gate.set(False)

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.desk = desk

    @app.middleware("http")
    async def protect(request: Request, call_next):
        host = request.headers.get("host", "")
        origin = request.headers.get("origin")
        if not re.fullmatch(r"(127\.0\.0\.1|localhost)(:\d{1,5})?", host):
            return error("仅允许本机访问", 403)
        if (origin and origin != "http://" + host) or request.headers.get("sec-fetch-site") == "cross-site":
            return error("拒绝跨站请求", 403)
        if request.method not in ("GET", "HEAD"):
            if request.headers.get("x-desk-08") != "local":
                return error("缺少本机工作台请求标识", 403)
            try:
                length = int(request.headers.get("content-length", "-1"))
            except ValueError:
                length = -1
            limit = MAX_FILES + 1024 * 1024 if request.url.path == "/api/analyze" else 10000
            if length < 0 or length > limit:
                return error("请求长度未知或超出限制", 413)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Content-Security-Policy"] = ("default-src 'none'; style-src 'self' 'unsafe-inline'; script-src 'self'; "
                                                      "img-src 'self' blob: data:; connect-src 'self'; font-src 'self'; "
                                                      "frame-ancestors 'none'; form-action 'none'; base-uri 'none'")
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_body(_, __):
        return error("请求字段无效，请检查输入", 422)

    @app.exception_handler(ValueError)
    async def rejected(_, exc):
        return error(str(exc), 422)

    @app.exception_handler(NotFound)
    async def not_found(_, exc):
        return error(str(exc), 404)

    @app.exception_handler(Busy)
    async def lock_busy(_, exc):
        return error(str(exc), 409)

    @app.exception_handler(MissingModel)
    async def no_model(_, exc):
        return error(str(exc), 503)

    @app.exception_handler(sqlite3.Error)
    @app.exception_handler(OSError)
    async def write_failed(_, __):
        return error("本机读写失败，变更未保存。请检查可用磁盘、文件和目录权限。", 507)

    @app.exception_handler(Exception)
    async def failure(_, __):
        return error("本次操作未完成。请核对模型、图像及本机内存后重试。", 500)

    @app.get("/")
    def home():
        return FileResponse(ROOT / "web/index.html")

    @app.get("/api/state")
    def state():
        return desk.state()

    @app.get("/api/gate-log")
    def gate_log():
        return desk.store.gate_log()

    @app.post("/api/schedule")
    def schedule(data: Schedule):
        value = desk.gate.set(data.enabled, data.start, data.end)
        return error(value["audit_error"], 507) if value["audit_error"] else value

    @app.post("/api/reload")
    def reload_models():
        if not desk.work.acquire(blocking=False):
            raise Busy("分析进行中，请稍后重新检查模型")
        try:
            desk.warmup()
            return desk.net.info()
        finally:
            desk.work.release()

    @app.post("/api/analyze")
    async def analyze(request: Request):
        admission = desk.gate.snapshot()
        async with request.form(max_files=MAX_COUNT + 1, max_fields=10, max_part_size=MAX_INDEX) as form:
            allowed = {"files", "index", "paths", "request_id", "source_kind", "dwell", "force", "site_id", "site_name"}
            if set(form.keys()) - allowed or any(k != "files" and len(form.getlist(k)) > 1 for k in form):
                raise ValueError("不支持额外标签、真值或重复字段")
            fields = {k: v for k, v in form.items() if k not in {"index", "files"}}
            if any(not isinstance(v, str) for v in fields.values()):
                raise ValueError("提交参数类型不正确")
            request_id = fields.get("request_id", "")
            try:
                dwell = float(fields.get("dwell", "5"))
            except ValueError:
                raise ValueError("停留阈值应为数值")
            forced = fields.get("force", "false").lower() in {"1", "true"}
            site_id, site_name = fields.get("site_id", "S08"), fields.get("site_name", "本机测试点")
            files = form.getlist("files")
            if not 1 <= len(files) <= MAX_COUNT or any(not isinstance(f, UploadFile) for f in files):
                raise ValueError("请选择单张图片或带 CSV 的图片目录")
            filenames = [clean_path(f.filename) for f in files]
            try:
                paths = json.loads(fields["paths"]) if "paths" in fields else filenames
            except Exception as exc:
                raise ValueError("图片相对路径清单格式错误") from exc
            if not isinstance(paths, list) or len(paths) != len(files):
                raise ValueError("图片与路径数量不一致")
            for name, raw_name in zip(paths, filenames):
                if PurePosixPath(clean_path(name)).name.casefold() != PurePosixPath(raw_name).name.casefold():
                    raise ValueError("文件名与相对路径不一致")
            idx = form.get("index")
            if idx is not None and (not isinstance(idx, UploadFile) or not (idx.filename or "").lower().endswith(".csv")):
                raise ValueError("时间索引必须为 .csv 文件")
            index = await idx.read(MAX_INDEX+1) if idx else None
            if idx and not index:
                raise ValueError("CSV 为空")
            source = fields.get("source_kind", "")
            def read(i):
                return files[i].file.read(MAX_FILE + 1)
            return await run_in_threadpool(desk.execute, request_id, paths, read, index, source, dwell,
                                            forced, site_id, site_name, admitted=admission)

    @app.get("/api/history")
    def history(status: str = "", q: str = "", kind: str = ""):
        return {"rows": desk.store.history(status, q[:120], kind), "pending": desk.store.pending()}

    @app.get("/api/runs/{bid}")
    def run(bid: str):
        return desk.store.detail(bid)

    @app.post("/api/runs/{bid}/repeat")
    def repeat(bid: str, data: Repeat):
        return desk.execute(data.request_id, [], None, None, "", data.dwell, True, repeat=bid)

    @app.post("/api/runs/{bid}/recalculate")
    def recalculate(bid: str, data: Recalc):
        return desk.recalculate(bid, data.dwell)

    @app.get("/api/runs/{bid}/image/{idx}")
    def image(bid: str, idx: int):
        return Response(content=desk.store.image(bid, idx), media_type="image/png")

    @app.delete("/api/runs/{bid}/images")
    def clear_images(bid: str):
        return {"cleared": desk.store.clear_images(bid)}

    @app.get("/api/runs/{bid}/export/{format}")
    def export(bid: str, format: str):
        if format not in {"csv", "json"}:
            raise ValueError("请选择 CSV 或 JSON 格式")
        result = desk.store.detail(bid)
        headers = {"Content-Disposition": 'attachment; filename="' + result["id"] + '.' + format + '"'}
        if format == "csv":
            return Response(content=csv_export(result), media_type="text/csv", headers=headers)
        return JSONResponse(result, headers=headers)

    @app.post("/api/events/{eid}/review")
    def review(eid: str, data: Review):
        return desk.store.detail(desk.store.review(eid, data.status, data.note))

    app.mount("/assets", StaticFiles(directory=ROOT / "web"), name="assets")
    return app
