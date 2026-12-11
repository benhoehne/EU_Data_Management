"""FastAPI app for the local data explorer.

Security model: loopback only, read-only SQLite connection, strict Host-header check
(blocks DNS-rebinding from web pages), no mutating endpoints, no CORS, no auth because
nothing leaves the machine. Every filter parameter is validated by ``services.explore``.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlalchemy import func, select

from ..adapters.excel_query import export_query_xlsx
from ..config import AppConfig
from ..domain.entities import ALL_ENTITY_TYPES, EntityType
from ..persistence import database
from ..persistence.models import ChangeEvent
from ..services import explore

STATIC = Path(__file__).with_name("static")
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
NO_STORE = {"Cache-Control": "no-store"}
MONEY = explore.Column("x", "x", "money")


def _entity(name: str) -> EntityType:
    try:
        return EntityType(name)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Unknown dataset") from exc


def create_app(config: AppConfig) -> FastAPI:
    app = FastAPI(title="portal-sync explorer", docs_url=None, redoc_url=None, openapi_url=None)
    engine = database.make_readonly_engine(config.database_path())
    factory = database.make_session_factory(engine)
    port = config.ui.port
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}", "127.0.0.1", "localhost"}
    organisation = config.portal.organisation_id

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if request.headers.get("host", "").lower() not in allowed_hosts:
            return JSONResponse({"detail": "Invalid host"}, status_code=400)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self'; script-src 'self'; frame-ancestors 'none'"
        )
        return response

    def context(session, entity: EntityType) -> explore.Context:
        try:
            return explore.make_context(session, entity, organisation, config.ui.timezone)
        except explore.FilterError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    def parse(entity: EntityType, request: Request) -> explore.Query:
        try:
            return explore.parse_query(
                entity, list(request.query_params.multi_items()), config.ui.default_page_size
            )
        except explore.FilterError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html", headers=NO_STORE)

    @app.get("/static/{name}")
    def static_file(name: str) -> FileResponse:
        target = (STATIC / name).resolve()
        if target.parent != STATIC.resolve() or not target.is_file():
            raise HTTPException(status_code=404)
        return FileResponse(target, headers=NO_STORE)

    @app.get("/api/meta")
    def meta() -> JSONResponse:
        datasets = {}
        with factory() as session:
            for entity in ALL_ENTITY_TYPES:
                ctx = context(session, entity)
                model = ctx.model
                count = session.scalar(
                    select(func.count()).select_from(model).where(
                        model.organisation_key == organisation
                    )
                )
                datasets[entity.value] = {
                    "count": count,
                    "latestImport": explore._iso_to_local(ctx.latest_finished_at, ctx.tz),
                    "defaultSort": explore.default_sort(entity),
                    "columns": [
                        {
                            "key": c.key, "label": c.label, "kind": c.kind,
                            "filter": c.filter, "default": c.default,
                        }
                        for c in explore.columns_for(entity)
                    ],
                }
        return JSONResponse(
            {"timezone": config.ui.timezone, "pageSize": config.ui.default_page_size,
             "datasets": datasets},
            headers=NO_STORE,
        )

    @app.get("/api/{dataset}/rows")
    def rows(dataset: str, request: Request) -> JSONResponse:
        entity = _entity(dataset)
        query = parse(entity, request)
        with factory() as session:
            ctx = context(session, entity)
            try:
                page = explore.run_query(session, query, ctx)
            except explore.FilterError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        return JSONResponse(
            {"total": page.total, "page": page.page, "pageSize": page.page_size,
             "columns": page.columns, "rows": page.rows,
             "sort": query.sort, "dir": query.direction},
            headers=NO_STORE,
        )

    @app.get("/api/{dataset}/facets")
    def facets(dataset: str, request: Request) -> JSONResponse:
        entity = _entity(dataset)
        query = parse(entity, request)
        with factory() as session:
            ctx = context(session, entity)
            try:
                data = explore.facets(session, query, ctx)
            except explore.FilterError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        return JSONResponse(data, headers=NO_STORE)

    @app.get("/api/{dataset}/export.xlsx")
    def export(dataset: str, request: Request) -> Response:
        entity = _entity(dataset)
        query = parse(entity, request)
        with factory() as session:
            ctx = context(session, entity)
            try:
                content, count = export_query_xlsx(session, query, ctx)
            except explore.FilterError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        stamp = datetime.now(UTC).astimezone(ctx.tz).strftime("%Y%m%d-%H%M")
        filename = f"{entity.value}-{stamp}-{count}rows.xlsx"
        return Response(
            content,
            media_type=XLSX,
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
                **NO_STORE,
            },
        )

    @app.get("/api/{dataset}/record/{record_id}")
    def record(dataset: str, record_id: str) -> JSONResponse:
        entity = _entity(dataset)
        model = explore.MODELS[entity]
        partner, fk = explore.PARTNERS[entity]
        with factory() as session:
            row = session.get(model, record_id)
            # Merged records are hidden everywhere, like in the Explorer (contract schema.md).
            if row is None or row.organisation_key != organisation or row.merged_into is not None:
                raise HTTPException(status_code=404, detail="Record not found")
            ctx = context(session, entity)
            fields = {}
            for column in explore.columns_for(entity):
                value = session.scalar(select(explore.raw_expr(column, ctx)).where(model.id == record_id))
                fields[column.key] = {
                    "label": column.label, "kind": column.kind,
                    "value": explore.display_value(column, value, ctx.tz),
                }
            partners = [
                {
                    "name": p.name, "pic": p.source_key, "role": p.role,
                    "status": p.partner_status, "country": p.country,
                    "totalCost": explore.display_value(MONEY, p.total_cost, ctx.tz),
                    "requestedEc": explore.display_value(MONEY, p.requested_ec_contribution, ctx.tz),
                    "own": p.source_key == organisation,
                }
                for p in session.scalars(
                    select(partner).where(getattr(partner, fk) == record_id)
                    .order_by(partner.role, partner.name)
                )
            ]
            history = [
                {
                    "version": e.new_version, "type": e.change_type,
                    "at": explore._iso_to_local(e.occurred_at, ctx.tz),
                    "fields": json.loads(e.changed_fields_json) if e.changed_fields_json else [],
                }
                for e in session.scalars(
                    select(ChangeEvent)
                    .where(
                        ChangeEvent.entity_type == entity.value,
                        ChangeEvent.entity_id == record_id,
                    )
                    .order_by(ChangeEvent.new_version.desc())
                )
            ]
        return JSONResponse(
            {"fields": fields, "partners": partners, "history": history}, headers=NO_STORE
        )

    return app
