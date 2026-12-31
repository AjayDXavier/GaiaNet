"""FastAPI interface for observation ingestion and restricted conservation evidence."""
import hmac
from contextlib import asynccontextmanager
from typing import Annotated, Literal
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from starlette.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import __version__
from .evidence import candidate_imports, inventory, iucn_evidence
from .environment import WeatherPairQuery, paired_weather
from .photo import GeminiPhotoClient, PhotoError, MAX_PHOTO_BYTES, identify
from .comparison import ComparisonQuery, compare_jobs, demo_comparison
from .climate import ClimateError, ClimateQuery, PowerClient, climate_context
from .coverage import CoverageError, CoverageQuery, coverage, synthetic_demo
from .gbif import GBIFClient, GBIFError, define_gbif_query_predicate
from .models import GBIFQuery
from .reference_data import ReferenceStore
from .reference_models import SpeciesQuery, SiteQuery, country_code, species_name
from .reference_live import IUCNClient, ProtectedPlanetClient, ReferenceUpstreamError
from .report import build_report, markdown
from .risk import RiskQuery, quality, risk_screen
from .service import IngestionService, JobNotFound, StateConflict
from .settings import Settings
from .store import Store
from .spatial import GridQuery, observation_grid
from .workspace import workspace


def create_app(settings: Settings | None = None, client: GBIFClient | None = None,
               iucn_client: IUCNClient | None = None,
               protected_client: ProtectedPlanetClient | None = None,
               power_client: PowerClient | None = None,
               photo_client: GeminiPhotoClient | None = None) -> FastAPI:
    cfg = settings or Settings.from_env()
    store = Store(cfg.data_dir / "gaianet.sqlite3")
    gbif = client or GBIFClient(cfg.gbif_username, cfg.gbif_password)
    service = IngestionService(cfg, store, gbif)
    references = ReferenceStore(cfg.data_dir / "references.sqlite3")
    iucn = iucn_client or IUCNClient(cfg.iucn_token)
    protected = protected_client or ProtectedPlanetClient(cfg.protected_planet_token)

    power = power_client or PowerClient()
    photo = photo_client or GeminiPhotoClient(cfg.gemini_key, cfg.gemini_model)

    @asynccontextmanager
    async def lifespan(app):
        yield
        gbif.close()
        iucn.close()
        protected.close()
        power.close()

    app = FastAPI(
        title="GaiaNet Biodiversity Intelligence",
        version=__version__,
        description="Darwin Core Archive ingestion and restricted conservation reference data. "
                    "Occurrence records are not population estimates.",
        lifespan=lifespan,
    )

    def operator(authorization: Annotated[str | None, Header()] = None):
        if not cfg.live_enabled:
            raise HTTPException(status_code=503, detail="Live ingestion is disabled")
        if not cfg.operator_token or not cfg.gbif_username or not cfg.gbif_password:
            raise HTTPException(status_code=503, detail="Live ingestion is not configured")
        supplied = authorization or ""
        if not hmac.compare_digest(supplied.encode(), ("Bearer " + cfg.operator_token).encode()):
            raise HTTPException(status_code=401, detail="Operator authorization required",
                                headers={"WWW-Authenticate": "Bearer"})

    def reference_operator(authorization: Annotated[str | None, Header()] = None):
        if not cfg.reference_access_enabled or not cfg.operator_token:
            raise HTTPException(status_code=503, detail="Internal reference access is disabled or not configured")
        if not hmac.compare_digest((authorization or "").encode(), ("Bearer " + cfg.operator_token).encode()):
            raise HTTPException(status_code=401, detail="Operator authorization required",
                                headers={"WWW-Authenticate": "Bearer"})

    def aggregate_operator(authorization: Annotated[str | None, Header()] = None):
        if not cfg.operator_token or not (cfg.reference_access_enabled or cfg.live_enabled):
            raise HTTPException(503, "Local data access is disabled or not configured")
        if not hmac.compare_digest((authorization or "").encode(), ("Bearer " + cfg.operator_token).encode()):
            raise HTTPException(401, "Operator authorization required", headers={"WWW-Authenticate": "Bearer"})

    def require_reference_live():
        if not cfg.reference_live_enabled:
            raise HTTPException(status_code=503, detail="Live reference lookup is disabled")

    @app.middleware("http")
    async def no_reference_cache(request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/v1/"):
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    @app.exception_handler(ReferenceUpstreamError)
    async def reference_upstream_error(request, exc):
        return JSONResponse(status_code=exc.status, content={"detail": str(exc)})

    @app.exception_handler(PhotoError)
    async def photo_error(request, exc):
        return JSONResponse(status_code=exc.status, content={"detail": str(exc)})

    @app.exception_handler(ClimateError)
    async def climate_error(request, exc):
        return JSONResponse(status_code=exc.status, content={"detail": str(exc)})

    @app.exception_handler(CoverageError)
    async def coverage_error(request, exc):
        return JSONResponse(status_code=exc.status, content={"detail": str(exc)})

    @app.exception_handler(JobNotFound)
    async def not_found(request, exc):
        return JSONResponse(status_code=404, content={"detail": "Ingestion job not found"})

    @app.exception_handler(StateConflict)
    async def conflict(request, exc):
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(GBIFError)
    async def upstream_error(request, exc):
        return JSONResponse(status_code=502, content={"detail": str(exc)})

    @app.get("/", include_in_schema=False)
    @app.get("/health")
    def health():
        return {"service": "gaianet-ingestor", "status": "ok", "version": __version__,
                "live_ingestion_enabled": cfg.live_enabled, "storage": "local-sqlite",
                "internal_reference_enabled": cfg.reference_access_enabled,
                "live_reference_lookup_enabled": cfg.reference_live_enabled,
                "climate_live_enabled": cfg.climate_live_enabled}

    @app.post("/v1/ingestion/gbif/preview")
    def preview(query: GBIFQuery):
        return {"query": query.model_dump(mode="json"),
                "download_request": define_gbif_query_predicate(query),
                "mode": "preview; no external request made"}

    @app.post("/ingest/gbif", status_code=202, dependencies=[Depends(operator)], include_in_schema=False)
    @app.post("/v1/ingestion/gbif/jobs", status_code=202, dependencies=[Depends(operator)])
    def submit(query: GBIFQuery):
        return service.submit(query)

    @app.get("/v1/ingestion/jobs", dependencies=[Depends(operator)])
    def jobs(limit: int = Query(50, ge=1, le=100)):
        return store.list(limit)

    @app.get("/v1/ingestion/jobs/{job_id}", dependencies=[Depends(operator)])
    def job(job_id: str):
        return service.get(job_id)

    @app.post("/v1/ingestion/jobs/{job_id}/refresh", dependencies=[Depends(operator)])
    def refresh(job_id: str):
        return service.refresh(job_id)

    @app.post("/v1/ingestion/jobs/{job_id}/import", dependencies=[Depends(operator)])
    def ingest(job_id: str):
        return service.ingest_archive(job_id)

    @app.get("/v1/observations/summary", dependencies=[Depends(aggregate_operator)])
    def summary(limit: int = Query(25, ge=1, le=100)):
        return store.summary(limit)

    @app.get("/v1/reference/batches", dependencies=[Depends(reference_operator)])
    def reference_batches():
        return references.list()

    @app.get("/v1/reference/iucn/assessment", dependencies=[Depends(reference_operator)])
    def reference_assessment(batch_id: str = Query(max_length=64), scientific_name: str = Query(max_length=160)):
        try:
            name = species_name(scientific_name)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        result = references.species(batch_id, name)
        if result is None:
            raise HTTPException(404, "IUCN reference batch not found")
        return result

    @app.get("/v1/reference/protected-areas/summary", dependencies=[Depends(reference_operator)])
    def protected_summary(batch_id: str = Query(max_length=64), country: str = Query(max_length=3)):
        try:
            code = country_code(country)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        result = references.country_summary(batch_id, code)
        if result is None:
            raise HTTPException(404, "Protected Planet reference batch not found")
        return result

    @app.post("/v1/reference/iucn/live-lookup", dependencies=[Depends(reference_operator)])
    def iucn_lookup(query: SpeciesQuery):
        require_reference_live()
        return iucn.lookup(query.scientific_name)

    @app.post("/v1/reference/protected-areas/live-lookup", dependencies=[Depends(reference_operator)])
    def protected_lookup(query: SiteQuery):
        require_reference_live()
        return protected.lookup(query.site_id)

    @app.post("/v1/research/species-candidate", dependencies=[Depends(reference_operator)])
    def research_candidate(query: SpeciesQuery, limit: int = Query(25, ge=1, le=100),
                           offset: int = Query(0, ge=0, le=100000)):
        return candidate_imports(store, query.scientific_name, limit, offset)

    @app.get("/v1/research/jobs/{job_id}/species", dependencies=[Depends(reference_operator)])
    def research_species(job_id: str, limit: int = Query(25, ge=1, le=100),
                         offset: int = Query(0, ge=0, le=1_000_000)):
        return inventory(store, job_id, limit, offset)

    @app.post("/v1/research/jobs/{job_id}/iucn-evidence", dependencies=[Depends(reference_operator)])
    def research_iucn(job_id: str, query: SpeciesQuery):
        require_reference_live()
        return iucn_evidence(store, job_id, query.scientific_name, iucn.lookup)

    @app.get("/v1/research/jobs/{job_id}/grid", dependencies=[Depends(reference_operator)])
    def research_grid(job_id: str, query: Annotated[GridQuery, Query()]):
        return observation_grid(store, job_id, **query.model_dump())

    @app.post("/v1/research/jobs/{job_id}/conservation-coverage", dependencies=[Depends(reference_operator)])
    def research_coverage(job_id: str, query: CoverageQuery):
        return coverage(store,references,job_id,query.batch_id)

    @app.get("/v1/research/conservation/demo", dependencies=[Depends(reference_operator)])
    def research_coverage_demo():
        return synthetic_demo()

    @app.post("/v1/research/jobs/{job_id}/climate-context", dependencies=[Depends(reference_operator)])
    def research_climate(job_id: str, query: ClimateQuery):
        if not cfg.climate_live_enabled:
            raise HTTPException(503, "Climate live queries are disabled; set GAIANET_ENABLE_CLIMATE_LIVE=true")
        return climate_context(store, job_id, query, power)

    @app.get("/v1/research/jobs/{job_id}/quality", dependencies=[Depends(reference_operator)])
    def research_quality(job_id: str):
        return quality(store,job_id)

    @app.post("/v1/research/jobs/{job_id}/red-list-screen", dependencies=[Depends(reference_operator)])
    def research_risk(job_id: str, query: RiskQuery):
        result = risk_screen(store,references,job_id,query.batch_id)
        if result is None:
            raise HTTPException(404, "IUCN reference batch not found")
        return result

    @app.get("/v1/research/jobs/{job_id}/report", dependencies=[Depends(reference_operator)])
    def research_report(job_id: str, format: Literal["json","markdown"] = "json"):
        report = build_report(store,job_id)
        if format == "markdown":
            return Response(markdown(report), media_type="text/markdown",
                headers={"Content-Disposition": 'attachment; filename="gaianet-research-report.md"'})
        return report

    @app.post("/v1/research/compare", dependencies=[Depends(reference_operator)])
    def research_compare(query: ComparisonQuery):
        return compare_jobs(store, query)

    @app.get("/v1/research/compare/demo", dependencies=[Depends(reference_operator)])
    def research_compare_demo():
        return demo_comparison()

    @app.post("/v1/research/compare/weather", dependencies=[Depends(reference_operator)])
    def compare_weather(query: WeatherPairQuery):
        if not cfg.climate_live_enabled:
            raise HTTPException(503, "Climate live queries are disabled")
        return paired_weather(store, query, power)

    @app.post("/v1/research/photo/identify", dependencies=[Depends(reference_operator)])
    async def identify_photo(request: Request):
        if not cfg.gemini_live_enabled or not cfg.gemini_key or not cfg.gemini_model:
            raise HTTPException(503, "Server Gemini identification is not configured or enabled")
        content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
        if content_type not in ("image/jpeg", "image/png"):
            raise HTTPException(415, "Upload a JPEG or PNG image")
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > MAX_PHOTO_BYTES:
                raise HTTPException(413, "Image exceeds 8 MiB")
            raw.extend(chunk)
        return await run_in_threadpool(identify, bytes(raw), content_type, photo, cfg.gemini_model)

    @app.get("/v1/research/workspace", dependencies=[Depends(reference_operator)])
    def research_workspace(limit: int = Query(50,ge=1,le=100), offset: int = Query(0,ge=0,le=100000)):
        return workspace(store,references,cfg,limit,offset)

    # The viewer shell contains no data. All data requests use the guarded
    # research endpoint; credentials stay in the user's browser memory.
    static = Path(__file__).with_name("static")
    app.mount("/research/assets", StaticFiles(directory=static), name="research_assets")

    @app.get("/research", include_in_schema=False)
    @app.get("/research/studio", include_in_schema=False)
    def studio_viewer():
        return FileResponse(static / "studio.html", media_type="text/html", headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; "
                "connect-src 'self'; img-src 'self' blob:; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
        })

    @app.get("/research/atlas", include_in_schema=False)
    @app.get("/research/grid", include_in_schema=False)
    def grid_viewer():
        return FileResponse(static / "grid.html", media_type="text/html", headers={
            "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; "
                                       "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
        })

    return app


