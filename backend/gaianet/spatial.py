"""Coarse, job-scoped observation grids. No observation coordinates are returned."""
import math

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .evidence import imported_job, provenance

# Fixed 1-degree grid, chosen as a coarse internal MVP rather than a privacy guarantee.
MIN_RECORDS = 10
MIN_NAMES = 3
EARTH_RADIUS_KM = 6371.0088

# CAST truncates toward zero: correct the negative fractional coordinates to floor.
# Assign the north pole to the topmost cell and canonicalize +180 to -180.
GRID_SQL = """
WITH points AS (
    SELECT CASE WHEN longitude=180 THEN -180
                 ELSE CAST(longitude AS INTEGER) - (longitude < CAST(longitude AS INTEGER)) END AS west,
           CASE WHEN latitude=90 THEN 89
                 ELSE CAST(latitude AS INTEGER) - (latitude < CAST(latitude AS INTEGER)) END AS south,
           reported_species, dataset_key
    FROM occurrences WHERE download_key=?
      AND longitude BETWEEN -180 AND 180 AND latitude BETWEEN -90 AND 90
),
cell_points AS (
    SELECT * FROM points WHERE south>=? AND south<? AND ({longitude_filter})
),
eligible AS (
    SELECT west, south, COUNT(*) AS records,
           COUNT(reported_species) AS named_records,
           COUNT(DISTINCT reported_species) AS observed_species_names,
           COUNT(DISTINCT dataset_key) AS source_datasets
    FROM cell_points GROUP BY west,south
    HAVING COUNT(*)>=? AND COUNT(DISTINCT reported_species)>=?
),
source_counts AS (
    SELECT p.west,p.south,p.dataset_key,COUNT(*) AS records
    FROM cell_points p JOIN eligible e USING(west,south)
    GROUP BY p.west,p.south,p.dataset_key
),
dominant AS (
    SELECT west,south,MAX(records) AS dominant_source_records FROM source_counts GROUP BY west,south
)
SELECT e.*,d.dominant_source_records FROM eligible e JOIN dominant d USING(west,south)
ORDER BY e.records DESC,e.south,e.west
"""


class GridQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    west: int = Field(-180, ge=-180, le=179)
    south: int = Field(-90, ge=-90, le=89)
    east: int = Field(180, ge=-179, le=180)
    north: int = Field(90, ge=-89, le=90)
    limit: int = Field(500, ge=1, le=1000)
    offset: int = Field(0, ge=0, le=64800)

    @model_validator(mode="after")
    def validate_extent(self):
        if self.west == self.east or self.south >= self.north:
            raise ValueError("west and east must differ and south must be below north")
        return self


def cell_area_km2(south: int) -> float:
    """Spherical area of a 1° longitude by 1° latitude cell, not its land area."""
    return EARTH_RADIUS_KM**2 * math.radians(1) * (
        math.sin(math.radians(south + 1)) - math.sin(math.radians(south))
    )


def feature(row):
    west, south = row["west"], row["south"]
    east, north = west + 1, south + 1
    area = cell_area_km2(south)
    return {
        "type": "Feature",
        "id": f"{west}:{south}",
        "geometry": {"type": "Polygon", "coordinates": [[
            [west, south], [east, south], [east, north], [west, north], [west, south]
        ]]},
        "properties": {
            "records": row["records"],
            "named_records": row["named_records"],
            "observed_species_names": row["observed_species_names"],
            "source_datasets": row["source_datasets"],
            "dominant_dataset_share": round(row["dominant_source_records"] / row["records"], 4),
            "cell_area_km2": round(area, 2),
            "records_per_1000_km2": round(row["records"] * 1000 / area, 3),
        },
    }


def observation_grid(store, job_id, west=-180, south=-90, east=180, north=90,
                     limit=500, offset=0):
    # Bounds are integer cell edges, never filters selecting fractions of cells.
    if not (-180 <= west < 180 and -180 < east <= 180 and
            -90 <= south < north <= 90 and west != east and
            all(type(n) is int for n in (west, south, east, north))):
        raise ValueError("Use whole-degree cell edges; west and east must differ and south must be below north")
    if not (1 <= limit <= 1000 and 0 <= offset <= 64800):
        raise ValueError("Invalid grid pagination")
    job = imported_job(store, job_id)
    # Support antimeridian-spanning extents by selecting the union of complete cells.
    longitude_filter = "west>=? AND west<?" if west < east else "west>=? OR west<?"
    sql = GRID_SQL.format(longitude_filter=longitude_filter)
    with store.connect() as db:
        rows = db.execute(sql, (job["gbif_key"], south, north, west, east, MIN_RECORDS, MIN_NAMES))
        page = []
        cells = records = 0
        for row in rows:
            if offset <= cells < offset + limit:
                page.append(feature(row))
            cells += 1
            records += row["records"]

    return {
        "type": "FeatureCollection", "features": page,
        "gbif": provenance(job),
        "analysis": {
            "grid_degrees": 1, "cell_area_model": "sphere_full_cell",
            "min_records_per_cell": MIN_RECORDS, "min_distinct_reported_names_per_cell": MIN_NAMES,
            "bounds": {"west": west, "south": south, "east": east, "north": north},
            "job_imported_records": job["imported"],
            # Totals only for cells meeting disclosure criteria. No suppressed-cell
            # counts or records are returned for an arbitrary selected extent.
            "retained_cells": cells, "retained_records": records,
            "offset": offset, "limit": limit, "returned_cells": len(page),
            "next_offset": offset + len(page) if offset + len(page) < cells else None,
        },
        "interpretation": (
            "Internal coarse all-taxa observation grid, not species ranges, population density, "
            "sampling effort or verified species richness. Observed species names reflect the "
            "selected download's taxonomy. Dataset concentration and records per full spherical "
            "cell area are sampling-bias indicators, not corrections for uneven effort. "
            "Missing or suppressed cells do not imply absence. No individual points, species-specific "
            "spatial filters or protected-area intersections are provided. Thresholds do not guarantee anonymity."
        ),
    }
