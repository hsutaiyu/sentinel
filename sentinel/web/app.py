"""FastAPI app: installable PWA dashboard for watchlists, logs, and Kite login.

This is the client surface for v1. Alerts themselves go out over Telegram; the
dashboard is for managing the shared watchlist and reviewing the log feed.

Auth is intentionally minimal for a small private group: a shared secret
(``SENTINEL_DASHBOARD_SECRET``) passed as ``?key=`` or an ``X-Sentinel-Key``
header. Harden this before exposing it publicly.
"""

from __future__ import annotations

from pathlib import Path

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Form, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlmodel import desc, select

from ..config import settings
from ..storage import AlertLog, WatchlistItem, get_session, init_db

_HERE = Path(__file__).parent
templates = Jinja2Templates(directory=str(_HERE / "templates"))

@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(title="Sentinel", version="0.1.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(_HERE / "static")), name="static")

# Lazily-built Kite session (only if configured).
_kite_session = None


def _kite():
    global _kite_session
    if _kite_session is None:
        if not settings.kite_configured:
            raise HTTPException(503, "Kite is not configured (set SENTINEL_KITE_API_* )")
        from ..kite import KiteSession

        _kite_session = KiteSession(settings.kite_api_key, settings.kite_api_secret)
    return _kite_session


def require_key(
    key: str | None = Query(default=None),
    x_sentinel_key: str | None = Header(default=None),
) -> None:
    supplied = key or x_sentinel_key
    if supplied != settings.dashboard_secret:
        raise HTTPException(401, "invalid or missing dashboard key")


# --- PWA required files served from root scope ---
@app.get("/manifest.webmanifest", include_in_schema=False)
def manifest():
    return RedirectResponse(url="/static/manifest.webmanifest")


@app.get("/service-worker.js", include_in_schema=False)
def service_worker():
    # Served at root so its scope covers the whole app.
    return RedirectResponse(url="/static/service-worker.js")


# --- Dashboard ---
@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    uses_kite = settings.provider.lower() == "kite"
    kite_authed = _kite_session is not None and _kite_session.is_authenticated
    return templates.TemplateResponse(
        request,
        "index.html",
        {"uses_kite": uses_kite, "kite_authed": kite_authed, "provider": settings.provider},
    )


# --- Watchlist API ---
@app.get("/api/watchlist")
def list_watchlist(_: None = Depends(require_key)):
    with get_session() as s:
        items = s.exec(select(WatchlistItem).order_by(WatchlistItem.symbol)).all()
        return [{"id": i.id, "symbol": i.symbol, "added_by": i.added_by} for i in items]


@app.post("/api/watchlist")
def add_watchlist(
    symbol: str = Form(...),
    added_by: str = Form(default=""),
    _: None = Depends(require_key),
):
    symbol = symbol.strip().upper()
    if ":" not in symbol:
        raise HTTPException(400, "symbol must be 'EXCHANGE:TRADINGSYMBOL'")
    with get_session() as s:
        existing = s.exec(select(WatchlistItem).where(WatchlistItem.symbol == symbol)).first()
        if existing:
            return {"id": existing.id, "symbol": existing.symbol}
        item = WatchlistItem(symbol=symbol, added_by=added_by)
        s.add(item)
        s.commit()
        s.refresh(item)
        return {"id": item.id, "symbol": item.symbol}


@app.delete("/api/watchlist/{item_id}")
def remove_watchlist(item_id: int, _: None = Depends(require_key)):
    with get_session() as s:
        item = s.get(WatchlistItem, item_id)
        if item:
            s.delete(item)
            s.commit()
    return {"ok": True}


# --- Logs API ---
@app.get("/api/logs")
def list_logs(limit: int = 100, _: None = Depends(require_key)):
    with get_session() as s:
        rows = s.exec(select(AlertLog).order_by(desc(AlertLog.created_at)).limit(limit)).all()
        return [
            {
                "rule": r.rule_name,
                "symbol": r.symbol,
                "message": r.message,
                "at": r.created_at.isoformat(),
            }
            for r in rows
        ]


# --- Kite daily login ---
@app.get("/kite/login")
def kite_login():
    return RedirectResponse(url=_kite().login_url())


@app.get("/kite/callback")
def kite_callback(request_token: str = Query(...), status: str | None = None):
    _kite().exchange_token(request_token)
    return RedirectResponse(url="/")
