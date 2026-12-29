"""GaiaNet's original ingestion entrypoint, now backed by the unified FastAPI service.

The original Flask implementation and author history remain in the existing Git history.
Local execution shares the backend's database directory by default.
"""
import os
from pathlib import Path
import sys

backend = Path(__file__).resolve().parents[1] / "backend"
if backend.is_dir():
    sys.path.insert(0, str(backend))


def create_app(**kwargs):
    if backend.is_dir():
        os.environ.setdefault("GAIANET_DATA_DIR", str(backend / "data"))
    from gaianet.api import create_app as factory
    return factory(**kwargs)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(create_app(), host="127.0.0.1", port=int(os.getenv("PORT", "8000")))
