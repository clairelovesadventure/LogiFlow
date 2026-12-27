"""Local HTTP boundary for single synthetic T1 submissions."""

import re
from contextlib import asynccontextmanager
from datetime import date, datetime
from typing import Literal

from fastapi import FastAPI, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from database import database_engine
from persistence import submit_t1
from queries import get_artifact, get_order, get_submission
from t1 import MAX_MESSAGE_BYTES, Change, Issue


class Receipt(BaseModel):
    id: int
    status: Literal["created", "duplicate", "conflict", "parse_error", "validation_error"]


class SubmissionDetail(BaseModel):
    id: int
    status: Literal["pending", "created", "duplicate", "conflict", "parse_error", "validation_error", "failed"]
    created_at: datetime
    completed_at: datetime | None
    issues: list[Issue]
    changes: list[Change]
    artifact_id: int
    sha256: str
    logical_message_id: int | None
    source: str | None
    message_type: str | None
    message_id: str | None
    order_id: int | None


class Line(BaseModel):
    line_number: str
    part_number: str


class OrderDetail(BaseModel):
    id: int
    created_at: datetime
    source: str
    order_number: str
    supplier_code: str
    plant_code: str
    dispatch_date: date
    lines: list[Line]
    submission_id: int
    artifact_id: int
    logical_message_id: int
    message_id: str
    message_type: str


class Error(BaseModel):
    code: str


class RequestError(Exception):
    def __init__(self, status: int, code: str):
        self.status = status
        self.code = code


def resource_id(value: str) -> int:
    if not re.fullmatch(r"[1-9][0-9]{0,18}", value) or int(value) >= 2**63:
        raise RequestError(404, "not_found")
    return int(value)


def found[T](value: T | None) -> T:
    if value is None:
        raise RequestError(404, "not_found")
    return value


async def raw_message(request: Request) -> bytes:
    media = request.headers.getlist("content-type")
    if len(media) != 1 or media[0].partition(";")[0].strip().lower() != "application/json":
        raise RequestError(415, "unsupported_media_type")
    if any(v.strip().lower() != "identity" for v in request.headers.getlist("content-encoding")):
        raise RequestError(415, "unsupported_content_encoding")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_MESSAGE_BYTES:
            raise RequestError(413, "message_too_large")
        body.extend(chunk)
    return bytes(body)


def create_app(engine: Engine | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db = engine if engine is not None else database_engine()
        app.state.db = db
        try:
            yield
        finally:
            if engine is None:
                await run_in_threadpool(db.dispose)

    app = FastAPI(title="LogiFlow T1", lifespan=lifespan)

    @app.exception_handler(RequestError)
    async def request_error(request: Request, exc: RequestError):
        return JSONResponse(Error(code=exc.code).model_dump(), status_code=exc.status)

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request: Request, exc: SQLAlchemyError):
        return JSONResponse(Error(code="database_unavailable").model_dump(), status_code=503)

    errors = {503: {"model": Error}}
    reads = errors | {404: {"model": Error}}

    @app.post(
        "/api/v1/submissions/t1", status_code=201,
        responses=errors | {
            201: {"headers": {"Location": {"schema": {"type": "string"}}}},
            413: {"model": Error},
            415: {"model": Error},
        },
        openapi_extra={"requestBody": {
            "description": "Raw T1 JSON, up to 256 KiB",
            "content": {"application/json": {"schema": {}}},
        }},
    )
    async def submit(request: Request, response: Response) -> Receipt:
        raw = await raw_message(request)
        result = await run_in_threadpool(submit_t1, app.state.db, raw)
        response.headers["Location"] = f"/api/v1/submissions/{result.id}"
        return Receipt(id=result.id, status=result.status)

    @app.get("/api/v1/submissions/{id}", responses=reads)
    def submission(id: str) -> SubmissionDetail:
        return SubmissionDetail.model_validate(found(get_submission(app.state.db, resource_id(id))))

    @app.get("/api/v1/transport-orders/{id}", responses=reads)
    def order(id: str) -> OrderDetail:
        return OrderDetail.model_validate(found(get_order(app.state.db, resource_id(id))))

    @app.get("/api/v1/artifacts/{id}", response_class=Response, responses=reads | {
        200: {"content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}}
    })
    def artifact(id: str) -> Response:
        raw = found(get_artifact(app.state.db, resource_id(id)))
        return Response(raw, media_type="application/octet-stream")

    return app
