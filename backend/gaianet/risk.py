"""Conservation evidence screening, not a model of local extinction risk."""
from collections import Counter
from pydantic import BaseModel, ConfigDict, Field

from .evidence import imported_job, provenance
from .reference_models import RED_LIST_CATEGORIES
from .service import StateConflict

CATEGORIES = ("EX","EW","CR","EN","VU","NT","LC","DD","NE")
THREATENED = frozenset({"CR","EN","VU"})
STATES = ("candidate","conflicting_keys","missing_keys","conflicting_names")
MAX_NAMES = 100_000
LIMITATION = ("Exact-name matches are candidates, not verified taxonomic concept equivalence. "
              "Global Red List categories are not local risk, trend, abundance, or conservation "
              "effectiveness. Unmatched and ambiguous names are not assigned a category. "
              "Counts of reported names are not validated species richness. Record counts "
              "reflect reporting effort and do not weight extinction risk.")


class RiskQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    batch_id: str = Field(min_length=1,max_length=64)


def taxonomic_quality(db,key):
    rows=db.execute("""WITH names AS (
        SELECT reported_species AS name,COUNT(*) AS records,
               COUNT(reported_species_key) AS keyed,COUNT(DISTINCT reported_species_key) AS distinct_keys,
               MIN(reported_species_key) AS candidate_key
        FROM occurrences WHERE download_key=? AND reported_species IS NOT NULL
        GROUP BY reported_species
      ), conflicting AS (
        SELECT reported_species_key AS species_key FROM occurrences
        WHERE download_key=? AND reported_species_key IS NOT NULL AND reported_species IS NOT NULL
        GROUP BY reported_species_key HAVING COUNT(DISTINCT reported_species)>1
      )
      SELECT n.name,n.records,
      CASE WHEN n.distinct_keys>1 THEN 'conflicting_keys'
           WHEN n.distinct_keys=0 OR n.keyed<>n.records THEN 'missing_keys'
           WHEN c.species_key IS NOT NULL THEN 'conflicting_names'
           ELSE 'candidate' END AS state
      FROM names n LEFT JOIN conflicting c ON c.species_key=n.candidate_key
      ORDER BY n.name LIMIT ?""",(key,key,MAX_NAMES+1)).fetchall()
    if len(rows)>MAX_NAMES:
        raise StateConflict("The imported job exceeds the taxonomic screening name limit")
    return rows


def quality(store,job_id):
    job=imported_job(store,job_id)
    key=job["gbif_key"]
    with store.connect() as db:
        rows=taxonomic_quality(db,key)
        counts=db.execute("""SELECT COUNT(*) AS records,
            COUNT(reported_species) AS named_records,COUNT(reported_species_key) AS keyed_records,
            COUNT(DISTINCT dataset_key) AS datasets
            FROM occurrences WHERE download_key=?""",(key,)).fetchone()
        maximum=db.execute("""SELECT MAX(n) FROM (SELECT COUNT(*) AS n FROM occurrences
            WHERE download_key=? GROUP BY dataset_key)""",(key,)).fetchone()[0]
    if counts["records"]!=job["imported"]:
        raise StateConflict("Stored record count does not match the imported job")
    names=Counter({s:0 for s in STATES});records=Counter({s:0 for s in STATES})
    for r in rows:
        names[r["state"]]+=1
        records[r["state"]]+=r["records"]
    return {"gbif":provenance(job),"records":counts["records"],
            "records_without_reported_name":counts["records"]-counts["named_records"],
            "records_without_reported_key":counts["records"]-counts["keyed_records"],
            "distinct_reported_names":len(rows),"names_by_reconciliation":dict(names),
            "records_by_reconciliation":dict(records),"contributing_datasets":counts["datasets"],
            "dominant_dataset_share":round(maximum/counts["records"],6) if counts["records"] else None,
            "interpretation":LIMITATION+" Dataset concentration is a reporting-bias indicator, not sampling effort."}


def risk_screen(store,references,job_id,batch_id):
    job=imported_job(store,job_id)
    with store.connect() as db:
        rows=taxonomic_quality(db,job["gbif_key"])
        total=db.execute("SELECT COUNT(*) FROM occurrences WHERE download_key=?",(job["gbif_key"],)).fetchone()[0]
    if total!=job["imported"]:
        raise StateConflict("Stored record count does not match the imported job")
    candidates={r["name"]:r["records"] for r in rows if r["state"]=="candidate"}
    names_by=Counter({c:0 for c in CATEGORIES});records_by=Counter({c:0 for c in CATEGORIES})
    counts={"matched_names":0,"matched_records":0,"ambiguous_names":0,"ambiguous_records":0,
            "unmatched_names":0,"unmatched_records":0}
    with references.connect() as db:
        batch=references._batch(db,batch_id,"iucn")
        if batch is None:
            return None
        # Bounded lookups in one imported snapshot, no external requests.
        keys=list(candidates)
        for i in range(0,len(keys),500):
            chunk=keys[i:i+500]
            marks=",".join("?" for _ in chunk)
            matched={r["scientific_name"]:(r["matches"],r["category"]) for r in db.execute(
                f"""SELECT scientific_name,COUNT(*) AS matches,MIN(category_code) AS category
                    FROM assessments WHERE batch_id=? AND scope_code='1' AND is_latest=1
                    AND scientific_name IN ({marks}) GROUP BY scientific_name""",(batch_id,*chunk))}
            for name in chunk:
                n,cat=matched.get(name,(0,None))
                state="matched" if n==1 and cat in RED_LIST_CATEGORIES else "ambiguous" if n else "unmatched"
                counts[state+"_names"]+=1
                counts[state+"_records"]+=candidates[name]
                if state=="matched":
                    names_by[cat]+=1;records_by[cat]+=candidates[name]
    all_named=sum(r["records"] for r in rows)
    return {"mode":"authorized_snapshot","gbif":provenance(job),"reference":batch,
            "counts":{"records":total,"distinct_reported_names":len(rows),
                      "records_without_reported_name":total-all_named,
                      "ineligible_names":len(rows)-len(candidates),
                      "ineligible_records":all_named-sum(candidates.values()),**counts,
                      "threatened_candidate_names":sum(names_by[c] for c in THREATENED)},
            "names_by_global_category":dict(names_by),"records_by_global_category":dict(records_by),
            "stored":False,"interpretation":LIMITATION}
