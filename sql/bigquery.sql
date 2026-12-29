-- Replace PROJECT_ID and DATASET with your own managed project and dataset.
-- Load CLI-exported NDJSON as NEWLINE_DELIMITED_JSON using this schema.
-- Preserve citation identifiers and the archived download's digest.
CREATE TABLE IF NOT EXISTS `PROJECT_ID.DATASET.gbif_occurrences` (
  download_key STRING NOT NULL,
  gbif_id STRING NOT NULL,
  scientific_name STRING NOT NULL,
  latitude FLOAT64 NOT NULL,
  longitude FLOAT64 NOT NULL,
  event_date STRING,
  country_code STRING NOT NULL,
  dataset_key STRING NOT NULL,
  licence STRING NOT NULL,
  basis_of_record STRING NOT NULL,
  download_doi STRING,
  archive_sha256 STRING,
  imported_at TIMESTAMP NOT NULL
)
PARTITION BY DATE(imported_at)
CLUSTER BY country_code, scientific_name;

-- Internal analytical view. Apply appropriate sensitive-species access and
-- location masking before exposing any coordinates outside the research team.
CREATE OR REPLACE VIEW `PROJECT_ID.DATASET.gbif_occurrences_geo` AS
SELECT *,
  ST_GEOGPOINT(longitude, latitude) AS geography
FROM `PROJECT_ID.DATASET.gbif_occurrences`
WHERE latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180
QUALIFY ROW_NUMBER() OVER (PARTITION BY gbif_id ORDER BY imported_at DESC, download_key DESC) = 1;
