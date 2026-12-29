"""Uvicorn entrypoint: `python -m app.server` or `uvicorn app.server:app`."""
from app.server import app

if __name__ == "__main__":
    import uvicorn

    from app.config import get_config

    cfg = get_config()
    uvicorn.run(app, host=cfg.BACKEND_HOST, port=cfg.BACKEND_PORT)
