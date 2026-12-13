"""FastAPI application for BlackBox flight recorder."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .compare import compare_traces
from .config import get_settings
from .db import (
    delete_all_traces,
    delete_trace,
    get_trace_detail,
    init_db,
    list_traces,
    update_trace_tags,
)
from .diagnose import diagnose_trace
from .ingest import ingest_payload
from .models import (
    CompareResponse,
    DiagnoseRequest,
    Diagnosis,
    IngestPayload,
    IngestResponse,
    StatsResponse,
    TagsUpdateRequest,
    TraceDetail,
    TraceListResponse,
    TraceSummary,
)
from .stats import compute_stats

MAX_INGEST_BYTES = 10 * 1024 * 1024  # 10 MB

_REPO_ROOT = Path(__file__).resolve().parents[2]
_WEB_DIST = _REPO_ROOT / "web" / "dist"


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    init_db()
    yield


app = FastAPI(title="BlackBox Flight Recorder", version=__version__, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def require_api_key(x_api_key: str | None = Header(default=None)) -> None:
    expected = get_settings().api_key
    if expected and x_api_key != expected:
        raise HTTPException(status_code=401, detail="Invalid or missing x-api-key")


@app.get("/api/health")
def health() -> dict[str, object]:
    settings = get_settings()
    return {
        "ok": True,
        "version": __version__,
        "diagnosis_mode": "claude" if settings.anthropic_api_key else "heuristic",
    }


@app.post("/api/ingest", response_model=IngestResponse, dependencies=[Depends(require_api_key)])
async def post_ingest(request: Request) -> IngestResponse:
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > MAX_INGEST_BYTES:
                raise HTTPException(status_code=413, detail="Ingest payload exceeds 10 MB limit")
        except ValueError:
            pass

    raw_body = await request.body()
    if len(raw_body) > MAX_INGEST_BYTES:
        raise HTTPException(status_code=413, detail="Ingest payload exceeds 10 MB limit")

    try:
        payload = IngestPayload.model_validate_json(raw_body)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Invalid ingest payload: {exc}") from exc

    return ingest_payload(payload)


@app.get("/api/traces", response_model=TraceListResponse)
def get_traces(
    q: str | None = Query(default=None),
    status: str | None = Query(default=None),
    flagged: bool | None = Query(default=None),
    flag: str | None = Query(default=None),
    tag: str | None = Query(default=None),
    sort: str = Query(default="recent"),
    limit: int = Query(default=25, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> TraceListResponse:
    traces, total = list_traces(
        q=q,
        status=status,
        flagged=flagged,
        flag=flag,
        tag=tag,
        sort=sort,
        limit=limit,
        offset=offset,
    )
    return TraceListResponse(traces=traces, total=total)


@app.get("/api/traces/{trace_id}", response_model=TraceDetail)
def get_trace(trace_id: str) -> TraceDetail:
    trace = get_trace_detail(trace_id)
    if trace is None:
        raise HTTPException(status_code=404, detail=f"Trace '{trace_id}' not found")
    return trace


@app.delete("/api/traces/{trace_id}")
def remove_trace(trace_id: str) -> dict[str, object]:
    deleted = delete_trace(trace_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Trace '{trace_id}' not found")
    return {"ok": True, "deleted": trace_id}


@app.delete("/api/traces")
def clear_traces() -> dict[str, object]:
    count = delete_all_traces()
    return {"ok": True, "deleted_count": count}


@app.post("/api/traces/{trace_id}/diagnose", response_model=Diagnosis)
def post_diagnose(trace_id: str, body: DiagnoseRequest | None = None) -> Diagnosis:
    trace = get_trace_detail(trace_id)
    if trace is None:
        raise HTTPException(status_code=404, detail=f"Trace '{trace_id}' not found")
    force = bool(body.force) if body is not None else False
    return diagnose_trace(trace, force=force)


@app.post("/api/traces/{trace_id}/tags", response_model=TraceSummary)
def post_tags(trace_id: str, body: TagsUpdateRequest) -> TraceSummary:
    updated = update_trace_tags(trace_id, body.tags)
    if updated is None:
        raise HTTPException(status_code=404, detail=f"Trace '{trace_id}' not found")
    return updated


@app.get("/api/compare", response_model=CompareResponse)
def get_compare(a: str = Query(...), b: str = Query(...)) -> CompareResponse:
    trace_a = get_trace_detail(a)
    if trace_a is None:
        raise HTTPException(status_code=404, detail=f"Trace A ('{a}') not found")
    trace_b = get_trace_detail(b)
    if trace_b is None:
        raise HTTPException(status_code=404, detail=f"Trace B ('{b}') not found")
    return compare_traces(trace_a, trace_b)


@app.get("/api/stats", response_model=StatsResponse)
def get_stats() -> StatsResponse:
    return compute_stats()


# Serve built frontend if available; otherwise return helpful instructions at /
if (_WEB_DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=str(_WEB_DIST / "assets")), name="assets")


@app.get("/{full_path:path}", include_in_schema=False)
def serve_spa(full_path: str) -> object:
    if full_path.startswith("api/"):
        raise HTTPException(status_code=404, detail="API endpoint not found")
    if _WEB_DIST.exists():
        candidate = (_WEB_DIST / full_path).resolve()
        if full_path and candidate.is_file() and str(candidate).startswith(str(_WEB_DIST.resolve())):
            return FileResponse(str(candidate))
        index_file = _WEB_DIST / "index.html"
        if index_file.exists():
            return FileResponse(str(index_file))
    return JSONResponse(
        {
            "message": "BlackBox API is running. Frontend not built yet — run `make web-build` (or `cd web && npm run build`) and reload.",
            "api_docs": "/docs",
        }
    )
