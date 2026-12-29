"""Export one completed ingestion job to BigQuery-compatible newline-delimited JSON."""
import argparse
import json
from pathlib import Path

from .settings import Settings
from .store import Store


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job_id")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    store = Store(Settings.from_env().data_dir / "gaianet.sqlite3")
    job = store.get(args.job_id)
    if job is None or job["state"] != "imported":
        parser.error("job must exist and be imported")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with args.output.open("x", encoding="utf-8") as stream:
        for row in store.export_rows(args.job_id):
            stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
            count += 1
    print(f"Exported {count} occurrence records to {args.output}")


if __name__ == "__main__":
    main()
