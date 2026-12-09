"""The admin's screens: the built web/admin app, served beside its API.

Every path that isn't /api, /healthz, /readyz or a built asset gets index.html, so a
deep link like /recipes/<id>/compare opens the right screen. The pages sit
behind the same Access check as the API.

The page's Content-Security-Policy allows only this origin, plus photos from
the public image host; no inline script or style, no framing, no forms.
Built assets have hashed names, so they may be cached for a year, but only
privately: they are behind sign-in.
"""

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

IMAGE_HOST = "https://images.stovekin.app"

PAGE_CSP = "; ".join(
    (
        "default-src 'none'",
        "script-src 'self'",
        "style-src 'self'",
        "font-src 'self'",
        f"img-src 'self' {IMAGE_HOST}",
        "connect-src 'self'",
        "manifest-src 'self'",
        "base-uri 'none'",
        "form-action 'none'",
        "frame-ancestors 'none'",
    )
)

ASSET_CACHE = "private, max-age=31536000, immutable"


def add_pages(app: FastAPI, screens: Path) -> None:
    """Serve the built screens in `screens` (index.html + assets/)."""
    root = screens.resolve()
    index = root / "index.html"
    assets = (root / "assets").resolve()
    if not index.is_file():
        raise RuntimeError(f"no built admin screens in {root}")

    async def asset(name: str) -> FileResponse:
        path = (assets / name).resolve()
        # Only files inside assets/: "..", absolute paths and links are refused.
        if not path.is_relative_to(assets) or not path.is_file():
            raise HTTPException(404, "no such file")
        return FileResponse(path, headers={"Cache-Control": ASSET_CACHE})

    async def page(path: str = "") -> FileResponse:
        first = path.split("/", 1)[0]
        # /api/<unknown> stays a JSON 404, and a missing root file (favicon.ico,
        # robots.txt) is a 404, not the app.
        if first == "api" or "." in first:
            raise HTTPException(404, "not found")
        return FileResponse(
            index,
            headers={"Content-Security-Policy": PAGE_CSP, "Cache-Control": "no-store"},
        )

    app.add_api_route("/assets/{name:path}", asset, methods=["GET", "HEAD"])
    app.add_api_route("/", page, methods=["GET", "HEAD"])
    app.add_api_route("/{path:path}", page, methods=["GET", "HEAD"])
