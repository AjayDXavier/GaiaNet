"""Original IUCN ingestion entrypoint, restricted to permitted local snapshots."""
import os
from pathlib import Path
import sys

backend = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(backend))


def main(argv=None):
    os.environ.setdefault("GAIANET_DATA_DIR", str(backend / "data"))
    from gaianet.reference_import import main as import_reference
    return import_reference(["iucn", *(sys.argv[1:] if argv is None else argv)])


if __name__ == "__main__":
    main()
