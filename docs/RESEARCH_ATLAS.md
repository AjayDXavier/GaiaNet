# GaiaNet research atlas — v0.5.0

Open http://127.0.0.1:8000/research/atlas after starting FastAPI from the same
backend working directory as your imported jobs. The /research/grid address
also works. Enter a job ID and your local operator token, then load the grid.
The atlas reads the existing operator-protected one-degree grid endpoint; no
database migration, new download, dependency install or additional map token is
required.

## Globe and analytical controls

- **3D globe** opens by default in WebGL-capable browsers. Drag to rotate the
  spherical Earth, scroll to zoom, or use the labelled zoom buttons.
- **Focus data** centers the displayed retained cells and zooms to their angular
  extent. **Reset globe** returns to a whole-globe view centered on these cells.
  The globe's keyboard alternatives are arrow keys (rotation), plus/minus (zoom),
  and Home (focus data).
- **3D metric relief** toggles radial mesh extrusion of cell polygons. The height
  is a bounded visual encoding of the currently selected metric, scaled to loaded
  cells. It is not a terrain model, altitude, population, or habitat measurement.
- **Color by** switches between occurrence records, distinct reported species
  names, records per 1,000 square km of full spherical cell, and dominant
  dataset share. All except dominant dataset share use a square-root display
  scale; the latter uses its natural linear 0–100% range.
- Click a visible cell to inspect its aggregates. A table cell button also
  centers that cell on the globe. Far-side cells are blocked by the opaque sphere
  in rendering and picking. **2D grid** switches to the existing flat analytical
  view; both views inspect the same authorized aggregates and share the same
  metric selection. Paging or changing the metric can change the loaded-cell
  visualization scale.
- If WebGL is unavailable or the rendering context is lost, the page retains
  the 2D grid. If the local land asset fails to load, the globe still displays
  cells and explicitly reports that the coastline basemap is unavailable.

## Conservation panel

After loading the grid, enter an exact reported species name from the chosen
import to request a single current global IUCN assessment. It uses the existing
job-scoped IUCN evidence endpoint and source authorization; no new background
requests, IUCN category persistence or automatic bulk lookups occur. The
assessment applies to the named taxon globally, not to the selected grid cell.
An exact-name crosswalk candidate does not establish concept equivalence.

## Basemap provenance

Made with Natural Earth. Its map datasets are public domain
([terms of use](https://www.naturalearthdata.com/about/terms-of-use/)).

- Layer: **1:110 million land polygons** (coarse coastlines only).
- Official repository: [natural-earth-vector](https://github.com/nvkelso/natural-earth-vector).
- Pinned source: [ne_110m_land.geojson at commit ca96624a56bd078437bca8184e78163e5039ad19](https://github.com/nvkelso/natural-earth-vector/blob/ca96624a56bd078437bca8184e78163e5039ad19/geojson/ne_110m_land.geojson).
- Source Git blob: 04811d72fff2701ec67587e30ad8942675b511e3.
- Local `backend/gaianet/static/land110.json`: geometry-only derivative; 127 polygons,
  coordinates rounded to four decimal places, non-geometric properties removed.
  The browser builds an equirectangular land texture from this local file and
  projects it onto a three-dimensional spherical WebGL mesh. It never contacts
  an external map or tile service. No country borders are shown.

## Research and privacy limits

The globe only receives the same retained all-taxa cells as the 2D grid;
no precise points, species-specific spatial filters, restricted geometry or
additional observation records are exposed. Controls rotate and scale a
visualization, not the underlying aggregation grid. The map is not an
anonymization guarantee, and these outputs are intended for authorized internal
research, not publication without review. The selected imported job defines the
date range; arbitrary time-sliced spatial outputs remain deferred because
overlapping subsets could expose sparse records by differencing. Importing
another authorized job and loading its ID selects a different observation period.

Version 0.6 adds [local conservation boundary screening](CONSERVATION_SCREENING.md)
with an isolated demonstration. Real intersections require an authorized local
polygon snapshot. Raw protected-area overlays, the full Next.js research dashboard
and cloud deployment remain future work.
The local interface and WebGL rendering code do not require Google Maps,
Cesium ion, or a third-party account.

## Verification

From `backend/` run:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
# Optional local frontend math tests, with Node.js 22+:
node --test tests/js/globe.test.cjs
```

The automated suite checks API access, local static assets, spherical geometry,
cell relief, antimeridian-safe centering, and occlusion-aware picking. Browser/WebGL
driver behavior should also be validated interactively on the operator's computer.
