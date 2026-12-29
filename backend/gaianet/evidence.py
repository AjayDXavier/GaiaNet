"""Job-scoped candidate reconciliation. No external calls or restricted-data storage."""
from .service import JobNotFound, StateConflict

LIMITATION = (
    "Reported species names/keys are from one GBIF download's selected taxonomy. "
    "Exact names are candidates, not verified cross-taxonomy concept equivalence. "
    "Record counts are not population or abundance estimates."
)


def imported_job(store, job_id):
    job = store.get(job_id)
    if job is None:
        raise JobNotFound()
    if job["state"] != "imported":
        raise StateConflict("Import the completed GBIF download before requesting research analysis")
    return job


def provenance(job):
    return {name: job[name] for name in ("id", "gbif_key", "doi", "archive_sha256", "query")}


def inventory(store, job_id, limit, offset, scientific_name=None):
    job = imported_job(store, job_id)
    key = job["gbif_key"]
    # One candidate per normalized reported name. Missing keys and key/name
    # conflicts remain visible and are not silently resolved. All counts are
    # scoped to the immutable imported job, never summed across downloads.
    with store.connect() as db:
        totals = db.execute("""SELECT COUNT(*) AS records,
            COUNT(reported_species) AS named_records, COUNT(DISTINCT reported_species) AS distinct_names
            FROM occurrences WHERE download_key=?""", (key,)).fetchone()
        filter_sql = "AND reported_species=?" if scientific_name else ""
        params = (key, scientific_name) if scientific_name else (key,)
        rows = db.execute(f"""SELECT reported_species AS scientific_name, COUNT(*) AS records,
            COUNT(reported_species_key) AS keyed_records,
            COUNT(DISTINCT reported_species_key) AS distinct_keys,
            MIN(reported_species_key) AS candidate_key
            FROM occurrences WHERE download_key=? AND reported_species IS NOT NULL {filter_sql}
            GROUP BY reported_species ORDER BY records DESC, reported_species
            LIMIT ? OFFSET ?""", (*params, limit, offset)).fetchall()
        candidates = []
        for row in rows:
            item = dict(row)
            candidate = item.pop("candidate_key")
            status = "candidate"
            if item["distinct_keys"] > 1:
                status = "conflicting_keys"
            elif item["distinct_keys"] == 0 or item["keyed_records"] != item["records"]:
                status = "missing_keys"
            elif db.execute("""SELECT 1 FROM occurrences WHERE download_key=?
                    AND reported_species_key=? AND reported_species IS NOT NULL
                    AND reported_species<>? LIMIT 1""",
                    (key, candidate, item["scientific_name"])).fetchone():
                status = "conflicting_names"
            item["gbif_species_key"] = candidate if status == "candidate" else None
            item["reconciliation_status"] = status
            candidates.append(item)
    return {
        "gbif": provenance(job), "records": totals["records"],
        "records_without_reported_species": totals["records"] - totals["named_records"],
        "distinct_reported_names": totals["distinct_names"], "limit": limit, "offset": offset,
        "species": candidates, "interpretation": LIMITATION,
    }


def iucn_evidence(store, job_id, scientific_name, lookup):
    result = inventory(store, job_id, 1, 0, scientific_name)
    if not result["species"]:
        raise StateConflict("No occurrences with this reported species name in the selected import")
    candidate = result["species"][0]
    if candidate["reconciliation_status"] != "candidate":
        raise StateConflict("Species evidence has incomplete or conflicting GBIF identifiers; review the inventory")
    # Exactly one operator-requested assessment lookup. This result is not
    # persisted and must not be used to claim a taxonomic synonym or identity.
    assessment = lookup(scientific_name)
    return {
        "gbif": result["gbif"], "species": candidate, "iucn": assessment,
        "crosswalk_status": "exact_name_candidate" if assessment["match_status"] == "matched"
        else assessment["match_status"],
        "stored": False,
        "interpretation": LIMITATION + " The IUCN assessment applies globally to its named taxon, "
                          "not specifically to the download area or date range.",
    }
