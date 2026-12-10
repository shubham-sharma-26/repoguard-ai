"""One worker, platform PORT, bounded concurrency, no trust in forwarded headers."""

import logging

import uvicorn

from app.cloud import port_from_environment
from app.core.config import get_settings


def main():
    try:
        cfg = get_settings()
        from app.saas.auth import validate_config

        if cfg.deployment_profile != "render_free":
            raise RuntimeError("This entry point requires the Render Free profile.")
        port = port_from_environment()
        validate_config(cfg)
    except Exception:
        logging.getLogger("repoguard").error(
            "Cloud configuration rejected; check the sanitized environment template."
        )
        raise SystemExit(1) from None
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=port,
        workers=1,
        limit_concurrency=8,
        timeout_keep_alive=5,
        timeout_graceful_shutdown=110,
        proxy_headers=False,
        access_log=False,
    )


if __name__ == "__main__":
    main()
