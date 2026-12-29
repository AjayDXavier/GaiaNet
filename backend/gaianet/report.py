"""Reproducible internal GBIF-only report. No restricted reference data or raw points."""
import re

from . import __version__
from .evidence import imported_job, inventory, provenance
from .risk import quality
from .spatial import observation_grid
from .store import utc_now

SCHEMA_VERSION = "1.0"
LIMITATIONS = [
    "Occurrence record counts are not population or abundance estimates. Reported species names are not verified species richness.",
    "Grid retention uses whole-degree cells with at least 10 records and 3 reported names; unshown areas do not imply absence. Thresholds do not guarantee anonymity.",
    "Dataset concentration is a reporting-bias indicator, not sampling effort. The job country and date range are selection criteria, not a biological range.",
    "Candidate name/key reconciliation does not establish a verified cross-taxonomy concept. No local extinction risk, conservation effectiveness or climate trend is inferred.",
    "This internal report includes job-only GBIF-derived aggregates, not IUCN/Protected Planet results, NASA POWER data, synthetic fixtures or precise coordinates. Verify underlying dataset licenses and attribution before sharing.",
]


def build_report(store,job_id):
    job=imported_job(store,job_id)
    q=quality(store,job_id)
    grid=observation_grid(store,job_id,limit=1)["analysis"]
    inv=inventory(store,job_id,10,0)
    return {"schema_version":SCHEMA_VERSION,"gaianet_version":__version__,"generated_at":utc_now(),
            "mode":"internal_gbif_aggregate","gbif":provenance(job),
            "ingestion":{"imported":job["imported"],"rejected":job["rejected"],
                         "duplicates":job["duplicates"],"imported_at":job["updated_at"]},
            "quality":{k:v for k,v in q.items() if k not in ("gbif","interpretation")},
            "grid":{"grid_degrees":grid["grid_degrees"],
                    "min_records_per_cell":grid["min_records_per_cell"],
                    "min_distinct_reported_names_per_cell":grid["min_distinct_reported_names_per_cell"],
                    "retained_cells":grid["retained_cells"],"retained_records":grid["retained_records"],
                    "retained_record_share":round(grid["retained_records"]/job["imported"],6) if job["imported"] else None},
            "most_reported_names":[{"scientific_name":r["scientific_name"],"records":r["records"],
                    "reconciliation_status":r["reconciliation_status"]} for r in inv["species"]],
            "external_evidence":{"iucn":"excluded","protected_planet":"excluded","nasa_power":"excluded"},
            "limitations":LIMITATIONS,
            "citation":"GBIF occurrence download DOI: "+(job["doi"] or "unavailable; obtain source DOI before sharing"),
            "stored":False}


def escaped(value):
    # Make provenance strings literal Markdown, not executable HTML or links.
    raw = str(value if value is not None else "Unavailable").replace("\r"," ").replace("\n"," ")
    return re.sub(r"([\\`*_{}\[\]()<>#+.!|~-])",r"\\\1",raw)


def markdown(report):
    r=report;g=r["gbif"];q=r["quality"];grid=r["grid"];ing=r["ingestion"]
    pct=lambda v: "Unavailable" if v is None else f"{100*v:.1f}%"
    lines=["# GaiaNet research report", "", "**Internal GBIF aggregate — not a conservation assessment.**", "",
           f"Generated: {escaped(r['generated_at'])} · GaiaNet {escaped(r['gaianet_version'])} · schema {r['schema_version']}",
           "", "## Provenance", "",
           f"- Job ID: {escaped(g['id'])}",
           f"- GBIF download key: {escaped(g['gbif_key'])}",
           f"- Download DOI: {escaped(g['doi'])}",
           f"- Archive SHA-256: {escaped(g['archive_sha256'])}",
           f"- Scope: {escaped(g['query']['country'])}, {escaped(g['query']['start_date'])} to {escaped(g['query']['end_date'])} (inclusive)",
           f"- Imported: {escaped(ing['imported_at'])}", "",
           "## Observation and data quality", "",
           "| Metric | Value |","|---|---:|",
           f"| Imported occurrence records | {ing['imported']:,} |",
           f"| Rejected rows | {ing['rejected']:,} |",
           f"| Duplicate rows | {ing['duplicates']:,} |",
           f"| Distinct reported names | {q['distinct_reported_names']:,} |",
           f"| Records without reported name | {q['records_without_reported_name']:,} |",
           f"| Records without reported key | {q['records_without_reported_key']:,} |",
           f"| Contributing datasets | {q['contributing_datasets']:,} |",
           f"| Dominant dataset share | {pct(q['dominant_dataset_share'])} |",
           "", "## Reported-name reconciliation", "", "| Status | Names | Records |","|---|---:|---:|"]
    for key,n in q["names_by_reconciliation"].items():
        lines.append(f"| {escaped(key.replace('_',' '))} | {n:,} | {q['records_by_reconciliation'][key]:,} |")
    lines += ["", "## Whole-job spatial overview", "",
              f"- Retained {grid['grid_degrees']}° cells: {grid['retained_cells']:,}",
              f"- Records in retained cells: {grid['retained_records']:,} ({pct(grid['retained_record_share'])} of imported records)",
              f"- Retention thresholds: {grid['min_records_per_cell']} records and {grid['min_distinct_reported_names_per_cell']} reported names per cell.",
              "", "## Ten most-reported names (or fewer)", "",
              "| Reported name | Job records | Reconciliation |","|---|---:|---|"]
    for item in r["most_reported_names"]:
        lines.append(f"| {escaped(item['scientific_name'])} | {item['records']:,} | {escaped(item['reconciliation_status'])} |")
    lines += ["","## Interpretation and limitations",""]+["- "+v for v in r["limitations"]]
    lines += ["","## Citation","",escaped(r["citation"]),""]
    return "\n".join(lines)
