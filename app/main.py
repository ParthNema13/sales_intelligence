"""FastAPI application entry point.

Serves the JSON API under /api and the static frontend (plain HTML/CSS/JS) from
the same origin, which keeps cookie auth simple and avoids CORS entirely.
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pymongo.errors import PyMongoError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.auth import routes as auth_routes
from app.auth.service import AUTH_COOKIE, decode_access_token
from app.config import BASE_DIR, get_settings
from app.company import routes as company_routes
from app.customers import routes as customer_routes
from app.dashboard import routes as dashboard_routes
from app.research import repository as research_repository
from app.research import routes as research_routes
from app.outreach import routes as outreach_routes
from app.database import close_mongo, connect_to_mongo, get_db
import logging
logging.basicConfig(level=logging.INFO)
FRONTEND_DIR = BASE_DIR / "frontend"
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    await connect_to_mongo()
    await research_repository.fail_stale_reports(get_db())
    (BASE_DIR / settings.upload_dir).mkdir(exist_ok=True)
    yield
    await close_mongo()


app = FastAPI(
    title=settings.app_name,
    lifespan=lifespan,
    docs_url=None if settings.is_production else "/api/docs",
    redoc_url=None,
    openapi_url=None if settings.is_production else "/api/openapi.json",
)

app.include_router(auth_routes.router)
app.include_router(dashboard_routes.router)
app.include_router(company_routes.router)
app.include_router(customer_routes.router)
app.include_router(research_routes.router)
app.include_router(outreach_routes.router)


@app.get("/api/health", tags=["system"])
async def health():
    await get_db().command("ping")
    return {"status": "ok"}


# ---------- consistent error format: {"error": {"status", "message", "details?"}} ----------
@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    error = {"status": exc.status_code, "message": "Request failed"}
    if isinstance(exc.detail, str):
        error["message"] = exc.detail
    elif isinstance(exc.detail, dict):  # structured: {"code", "message", ...extras}
        error.update(exc.detail)
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": error},
        headers=getattr(exc, "headers", None),
    )


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    details = [
        {"field": ".".join(str(p) for p in e["loc"][1:]), "message": e["msg"]}
        for e in exc.errors()
    ]
    first = details[0] if details else None
    message = (
        f"{first['field']}: {first['message']}" if first and first["field"] else "Invalid request"
    )
    return JSONResponse(
        status_code=422,
        content={"error": {"status": 422, "message": message, "details": details}},
    )


@app.exception_handler(PyMongoError)
async def database_error(request: Request, exc: PyMongoError):
    return JSONResponse(
        status_code=503,
        content={"error": {"status": 503, "message": "Database unavailable. Try again shortly."}},
    )


# ---------- security headers ----------
CSP = (
    "default-src 'self'; "
    "script-src 'self' https://unpkg.com; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src https://fonts.gstatic.com; "
    "img-src 'self' data:; connect-src 'self'; "
    "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("Content-Security-Policy", CSP)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


# ---------- frontend pages ----------
def _has_valid_session(request: Request) -> bool:
    token = request.cookies.get(AUTH_COOKIE)
    return bool(token and decode_access_token(token))


def _register_page(path: str, filename: str, protected: bool) -> None:
    async def page(request: Request):
        # Server-side guard avoids a flash of protected UI. This is a convenience:
        # the API itself independently enforces auth on every request.
        authed = _has_valid_session(request)
        if protected and not authed:
            return RedirectResponse("/login", status_code=303)
        if not protected and authed:
            return RedirectResponse("/dashboard", status_code=303)
        return FileResponse(FRONTEND_DIR / filename)

    app.add_api_route(path, page, methods=["GET"], include_in_schema=False)


for _path, _file, _protected in [
    ("/login", "login.html", False),
    ("/register", "register.html", False),
    ("/dashboard", "dashboard.html", True),
    ("/company", "company.html", True),
    ("/customers", "customers.html", True),
    ("/customers/{customer_id}", "customer-detail.html", True),
    ("/research", "research.html", True),
    ("/outreach", "outreach.html", True),
    ("/settings", "settings.html", True),
]:
    _register_page(_path, _file, _protected)


@app.get("/", include_in_schema=False)
async def root():
    return RedirectResponse("/dashboard", status_code=303)


app.mount("/css", StaticFiles(directory=FRONTEND_DIR / "css"), name="css")
app.mount("/js", StaticFiles(directory=FRONTEND_DIR / "js"), name="js")
