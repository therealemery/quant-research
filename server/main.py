"""FastAPI application for the local research workbench."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
from threading import Lock

import duckdb

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .data import DEFAULT_DATA_ROOT, DataStore
from .llm import ModelSettings
from .quant_source import QuantSource, source_path
from .pipeline import Pipeline
from .store import BacktestStore

ROOT = Path(__file__).resolve().parents[1]
WEB_DIR = ROOT / "web"
VERSION = "1.5.0"
POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)


class ScopeRequest(BaseModel):
    start: str
    end: str
    codes: list[str] = Field(default_factory=list, max_length=10000)


class RunRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=2000)


class ModelRequest(BaseModel):
    verify: bool = False
    base: str = Field(min_length=1, max_length=512)
    model: str = Field(min_length=1, max_length=160)
    key: str = Field(default="", max_length=4096)


def workspace_id(root: Path) -> str:
    return hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:24]


def create_app(data_root: Path | str | None = None, seed_source: str = "auto") -> FastAPI:
    root = Path(data_root) if data_root is not None else Path(
        os.environ.get("QUANT_WORKBENCH_DATA_ROOT", str(DEFAULT_DATA_ROOT))
    )
    legacy = DataStore(root)
    clean = source_path()
    use_master = seed_source == "quant-data" or (seed_source == "auto" and (
        clean.parent.exists() or clean.parent.is_symlink() or "QUANT_DATA_ROOT" in os.environ
        or (root / "quant-scope.json").exists()))
    if use_master:
        data = QuantSource(root, clean)
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not data.selection.exists():
            data.persist()
    else:
        legacy.ensure_seeded(seed_source)
        data = legacy
    scope_lock = Lock()
    store = BacktestStore(root / "backtests.sqlite3")
    settings = ModelSettings()
    pipeline = Pipeline(data, store, settings)

    app = FastAPI(
        title="Quant Research Workbench",
        version=VERSION,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )
    app.state.data = data
    app.state.store = store
    app.state.model_settings = settings
    app.state.pipeline = pipeline

    @app.middleware("http")
    async def security_headers(request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        if not request.url.path.startswith("/api/"):
            response.headers.setdefault("Content-Security-Policy", POLICY)
        return response

    @app.get("/api/health")
    def health():
        return {"status": "ok", "version": VERSION}

    @app.get("/api/instance")
    def instance():
        return {"workspace": workspace_id(root), "version": VERSION}

    @app.get("/api/overview")
    def overview():
        return {
            "conversation_routing": True,
            "data": app.state.data.overview(),
            "model": settings.view(),
            "runs": store.count_runs(),
            "backtests": store.count_backtests(),
        }

    @app.post("/api/scope")
    def change_scope(request: ScopeRequest):
        if not use_master:
            raise HTTPException(400, "当前服务未启用 quant-data 主库")
        with scope_lock:
            try:
                updated = QuantSource(root, clean, request.model_dump())
                updated.persist()
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            except (duckdb.Error, OSError) as exc:
                raise HTTPException(400, "主库读取或研究范围保存失败，请检查行情文件。") from exc
            # Existing jobs retain their original in-memory tables and strategy context.
            app.state.pipeline = Pipeline(updated, store, settings)
            app.state.data = updated
            return {"data": updated.overview()}

    @app.get("/api/factors")
    def factors(horizon: int = Query(5, ge=1, le=20)):
        try:
            return {"horizon": horizon, "factors": app.state.data.evaluate_factors(horizon)}
        except ValueError as error:
            raise HTTPException(400, str(error)) from error

    @app.get("/api/runs")
    def list_runs(limit: int = Query(50, ge=1, le=200)):
        return {"runs": store.list_runs(limit)}

    @app.post("/api/runs", status_code=202)
    def create_run(request: RunRequest):
        try:
            run = app.state.pipeline.start(request.prompt)
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        return {"run": run}

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: str):
        try:
            return {"run": store.get_run(run_id)}
        except KeyError as error:
            raise HTTPException(404, "研究运行不存在") from error

    @app.get("/api/backtests")
    def list_backtests(limit: int = Query(50, ge=1, le=200)):
        return {"backtests": store.list_backtests(limit)}

    @app.get("/api/backtests/{backtest_id}")
    def get_backtest(backtest_id: str):
        try:
            return {"backtest": store.get_backtest(backtest_id)}
        except KeyError as error:
            raise HTTPException(404, "回测记录不存在") from error

    @app.get("/api/backtests/{backtest_id}/review")
    def review(backtest_id: str, code: str = Query(..., min_length=1, max_length=32)):
        try:
            backtest = store.get_backtest(backtest_id)
        except KeyError as error:
            raise HTTPException(404, "回测记录不存在") from error
        metrics = backtest["metrics"]
        if metrics.get("source") == "quant-data":
            if not use_master:
                raise HTTPException(409, "此回测需连接 quant-data 复盘。")
            try:
                known, bars = app.state.data.review(code, metrics)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
        else:
            if not legacy._files_ready() or metrics.get("source") not in (None, legacy.manifest().get("source")):
                raise HTTPException(409, "此记录原始数据不在当前工作区。")
            known = legacy.codes()
            if code not in known:
                raise HTTPException(400, "标的不在原始数据中")
            bars = legacy.bars_for_code(code, metrics["start"], metrics["end"])
        trades = [trade for trade in backtest["trades"] if trade["code"] == code]
        return {
            "code": code,
            "codes": known,
            "bars": bars,
            "trades": trades,
            "strategy": backtest["strategy"],
            "start": metrics["start"],
            "end": metrics["end"],
        }

    @app.get("/api/model")
    def get_model():
        return {"model": settings.view()}

    @app.post("/api/model")
    def configure_model(request: ModelRequest):
        try:
            view = settings.configure(request.base, request.model, request.key, verify=request.verify)
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        return {"model": view}

    @app.delete("/api/model")
    def clear_model():
        return {"model": settings.clear()}

    @app.post("/api/model/test")
    def test_model():
        try:
            return settings.test()
        except ValueError as error:
            raise HTTPException(400, str(error)) from error

    index = WEB_DIR / "index.html"
    if index.is_file():
        assets = WEB_DIR / "assets"
        if assets.is_dir():
            app.mount("/assets", StaticFiles(directory=assets), name="assets")

        @app.get("/", include_in_schema=False)
        def index_page():
            return FileResponse(index, headers={"Cache-Control": "no-cache"})

        @app.get("/{full_path:path}", include_in_schema=False)
        def spa(full_path: str):
            if full_path.startswith("api"):
                raise HTTPException(404, "接口不存在")
            candidate = (WEB_DIR / full_path).resolve()
            try:
                inside = candidate.is_relative_to(WEB_DIR.resolve())
            except ValueError:
                inside = False
            if full_path and inside and candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(index, headers={"Cache-Control": "no-cache"})
    else:
        @app.get("/", include_in_schema=False)
        def missing_frontend():
            return JSONResponse({
                "message": "前端尚未构建",
                "hint": "cd frontend && npm install && npm run build",
            }, status_code=503)

    return app
