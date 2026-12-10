"""Public static assets and SPA refreshes; unknown API paths never serve HTML."""

from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import FileResponse


def install_spa(app, directory):
    root = Path(directory).resolve()
    if not (root / "index.html").is_file():
        raise RuntimeError("Compiled frontend is missing.")

    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str):
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404, "API endpoint not found.")
        candidate = (root / path).resolve()
        if not candidate.is_relative_to(root) or any(
            part.startswith(".") for part in Path(path).parts
        ):
            raise HTTPException(404, "Not found.")
        if candidate.is_file():
            return FileResponse(candidate)
        if path.startswith("assets/") or Path(path).suffix:
            raise HTTPException(404, "Asset not found.")
        return FileResponse(root / "index.html", headers={"Cache-Control": "no-store"})
