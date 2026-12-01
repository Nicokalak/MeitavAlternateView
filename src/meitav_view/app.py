import argparse
import importlib.metadata
import logging
import os
import sys
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.openapi.docs import get_redoc_html, get_swagger_ui_html
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from starlette.responses import Response
from starlette.types import Scope

from meitav_view.model.stock import Stock
from meitav_view.model.watchlist import WatchlistItem
from meitav_view.utils.auth_utils import require_authentication
from meitav_view.viewer import MeitavViewer

logger: logging.Logger = logging.getLogger("uvicorn")
viewer: MeitavViewer = MeitavViewer()

STATIC_DIR = Path(__file__).resolve().parent / "static"

IMMUTABLE_CACHE_CONTROL = "public, max-age=31536000, immutable"
REVALIDATE_CACHE_CONTROL = "no-cache"
PORTFOLIO_SNAPSHOT_HEADER = "X-Portfolio-Snapshot"


class FingerprintedStaticFiles(StaticFiles):
    """Static files whose names carry a content hash and can be cached indefinitely."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        if response.status_code == status.HTTP_200_OK:
            response.headers["Cache-Control"] = IMMUTABLE_CACHE_CONTROL
        return response


def get_version() -> str:
    """Safely retrieves the distribution version."""
    try:
        return importlib.metadata.version("meitav-view")
    except importlib.metadata.PackageNotFoundError:
        return "0.0.0.dev0"


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    try:
        viewer.enrich_portfolio()
    except Exception:
        logger.exception("Failed initial portfolio enrichment during startup")
    yield


app = FastAPI(
    title="Meitav View",
    version=get_version(),
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


app.mount("/assets", FingerprintedStaticFiles(directory=STATIC_DIR / "assets", check_dir=False), name="assets")
app.mount("/favicon", StaticFiles(directory=STATIC_DIR / "favicon", check_dir=False), name="favicon")


@app.get("/openapi.json", include_in_schema=False)
def openapi_schema(_auth: str | None = Depends(require_authentication)) -> dict[str, Any]:
    return app.openapi()


@app.get("/docs", include_in_schema=False)
def swagger_ui(request: Request, _auth: str | None = Depends(require_authentication)) -> HTMLResponse:
    return get_swagger_ui_html(
        openapi_url=f"{request.scope.get('root_path', '')}/openapi.json", title=f"{app.title} - Docs"
    )


@app.get("/redoc", include_in_schema=False)
def redoc_ui(request: Request, _auth: str | None = Depends(require_authentication)) -> HTMLResponse:
    return get_redoc_html(
        openapi_url=f"{request.scope.get('root_path', '')}/openapi.json", title=f"{app.title} - ReDoc"
    )


@app.get("/trends")
def get_trends(_auth: str | None = Depends(require_authentication)) -> dict[str, Any]:
    return viewer.get_trends()


@app.get("/marketState")
def get_market_state(
    snapshot: int | None = None,
    _auth: str | None = Depends(require_authentication),
) -> dict[str, Any]:
    try:
        return viewer.get_market_state(snapshot)
    except RuntimeError as err:
        logger.exception("Error getting market state.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Internal Server Error",
        ) from err


@app.get("/portfolio")
def get_enriched_portfolio(
    request: Request,
    response: Response,
    _auth: str | None = Depends(require_authentication),
) -> list[Stock]:
    logger.info(
        "request for portfolio from: %s %s",
        request.headers.get("x-real-ip"),
        request.headers.get("user-agent"),
    )
    logger.debug(
        "Request - Method: %s, Path: %s, Query Parameters: %s, Headers: %s",
        request.method,
        request.url.path,
        request.query_params,
        request.headers,
    )

    try:
        snapshot = viewer.refresh_portfolio()
    except ConnectionError as err:
        logger.exception("Connection error while getting enriched portfolio")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Connection error",
        ) from err
    response.headers[PORTFOLIO_SNAPSHOT_HEADER] = str(snapshot.id)
    return snapshot.stocks


@app.get("/ticker/{name}")
def ticker_data(name: str, _auth: str | None = Depends(require_authentication)) -> dict[str, Any]:
    return {
        "stock": viewer.find_stock(name),
        "market-state-4calc": viewer.get_current_market_state_key(),
    }


@app.get("/", response_class=FileResponse)
def root() -> FileResponse:
    index_file = STATIC_DIR / "index.html"
    if not index_file.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"File '{index_file.name}' not found",
        )
    return FileResponse(index_file, headers={"Cache-Control": REVALIDATE_CACHE_CONTROL})


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/version")
def version(_auth: str | None = Depends(require_authentication)) -> dict[str, str]:
    return {"version": get_version()}


@app.get("/watchList")
def get_watchlist(_auth: str | None = Depends(require_authentication)) -> list[WatchlistItem]:
    return viewer.get_watchlist_items()


@app.post("/watchList")
def update_watchlist(
    new_watchlist: list[WatchlistItem | str],
    _auth: str | None = Depends(require_authentication),
) -> dict[str, str]:
    items = [WatchlistItem.from_entry(item) for item in new_watchlist]
    valid_items = [item for item in items if item.symbol]
    viewer.save_watchlist(valid_items)
    return {"message": "Watchlist updated successfully"}


def setup_logging(level_name: str) -> None:
    """Configures system-wide structured logging."""
    level = getattr(logging, level_name.upper(), logging.INFO)
    logging.basicConfig(
        stream=sys.stdout,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        level=level,
    )


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Production server entry point for the meitav-view application.")

    parser.add_argument(
        "-v",
        "--version",
        action="version",
        version=f"%(prog)s {get_version()}",
        help="Show the application version and exit.",
    )

    parser.add_argument(
        "-b",
        "--bind",
        type=str,
        default=os.getenv("APP_HOST", "127.0.0.1"),
        help="Host to bind the server to (default: 127.0.0.1 or $APP_HOST).",
    )

    parser.add_argument(
        "-p",
        "--port",
        type=int,
        default=int(os.getenv("APP_PORT", "8080")),
        help="Port to bind the server to (default: 8080 or $APP_PORT).",
    )

    parser.add_argument(
        "-w",
        "--workers",
        type=int,
        default=int(os.getenv("APP_WORKERS", "1")),
        help="Number of worker processes (default: 1 or $APP_WORKERS).",
    )

    parser.add_argument(
        "--root-path",
        type=str,
        default=os.getenv("URL_PREFIX", ""),
        help="Root path for the application (default: empty or $URL_PREFIX).",
    )

    parser.add_argument(
        "--log-level",
        type=str,
        default=os.getenv("APP_LOG_LEVEL", "INFO"),
        choices=["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
        help="Set execution logging severity (default: INFO or $APP_LOG_LEVEL).",
    )

    return parser


def main() -> None:
    parser = _build_arg_parser()
    args = parser.parse_args()

    setup_logging(args.log_level)

    logger.info("Starting meitav-view app version %s", get_version())
    uvicorn.run(
        "meitav_view.app:app",
        host=args.bind,
        port=args.port,
        proxy_headers=True,
        forwarded_allow_ips="*",
        log_level=args.log_level.lower(),
        root_path=args.root_path,
        workers=args.workers,
    )


if __name__ == "__main__":
    main()
