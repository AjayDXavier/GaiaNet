"""Operator-only imported job discovery and capability/readiness summary."""
from . import __version__
from .evidence import provenance


def workspace(store, references, settings, limit, offset):
    with store.connect() as db:
        total=db.execute("SELECT COUNT(*) FROM jobs WHERE state='imported'").fetchone()[0]
        rows=db.execute("""SELECT * FROM jobs WHERE state='imported'
            ORDER BY created_at DESC,id LIMIT ? OFFSET ?""",(limit,offset)).fetchall()
        jobs=[{**provenance(j),"imported":j["imported"],"imported_at":j["updated_at"]}
              for j in (store.public(r) for r in rows)]
    with references.connect() as db:
        counts={r["provider"]:r["n"] for r in db.execute(
            "SELECT provider,COUNT(*) AS n FROM reference_batches GROUP BY provider")}
    return {"version":__version__,"jobs":jobs,"total_imported_jobs":total,"offset":offset,"limit":limit,
            "next_offset":offset+len(jobs) if offset+len(jobs)<total else None,
            "capabilities":{"climate_live_enabled":settings.climate_live_enabled,
                            "gemini_live_enabled":settings.gemini_live_enabled,
                            "gemini_configured":bool(settings.gemini_key and settings.gemini_model),
                            "ingestion_live_enabled":settings.live_enabled,
                            "reference_live_enabled":settings.reference_live_enabled,
                            "iucn_token_configured":bool(settings.iucn_token),
                            "protected_planet_token_configured":bool(settings.protected_planet_token),
                            "iucn_local_snapshots":counts.get("iucn",0),
                            "protected_planet_local_snapshots":counts.get("protected-planet",0)},
            "interpretation":"Configuration and local snapshot counts only; not a verification of source permission, credentials, coverage or upstream availability."}
