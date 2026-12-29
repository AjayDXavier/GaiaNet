"""Operator-local CLI; does not fetch, publish, or export licensed data."""
import argparse
import csv
import json
from pathlib import Path
from pydantic import ValidationError

from .reference_data import ReferenceError, ReferenceStore
from .reference_models import ReferenceManifest
from .settings import Settings


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=["iucn", "protected-planet"])
    parser.add_argument("file", type=Path)
    parser.add_argument("--release", required=True)
    parser.add_argument("--citation", required=True)
    parser.add_argument("--permission-reference", required=True, help="Local record of your source authorization, not a secret")
    parser.add_argument("--authorized-storage", action="store_true",
                        help="Attest you have permission for internal storage and use")
    parser.add_argument("--legacy-site-type", choices=["PA", "OECM"])
    args = parser.parse_args(argv)
    try:
        manifest = ReferenceManifest(provider=args.provider, release=args.release, citation=args.citation,
                                     permission_reference=args.permission_reference, legacy_site_type=args.legacy_site_type)
        store = ReferenceStore(Settings.from_env().data_dir / "references.sqlite3")
        batch = store.import_file(args.file, manifest, authorized_storage=args.authorized_storage)
    except (ReferenceError, ValidationError, OSError, UnicodeError, json.JSONDecodeError, csv.Error) as exc:
        # Validation messages can include user-supplied provenance; never expose dataset records.
        parser.error("Reference import rejected. Check file, schema, release and storage permission."
                     if isinstance(exc, ValidationError) else str(exc))
    print(json.dumps(batch, indent=2))


if __name__ == "__main__":
    main()
