# Bangladesh RF Environment Map v4.11.0

Uniform 10 m core workflow with restored auxiliary environmental, settlement, hydrology, road-engineering, and building-vector components.

```text
Google Earth Engine → Google Drive / Cloud Storage → Google Colab or local Python
```

This package generates the RF environment database only. It does not yet merge, interpolate, calibrate, or model XCAL measurements.

---

## 1. Design decision

The fixed **183-band core master** remains unchanged so existing v4.10.5 outputs and downstream code remain compatible.

The useful components from the earlier mixed-resolution V4 package are restored as **optional exact-grid auxiliary products**:

- MERIT Hydro and flood context;
- GHSL population, building volume, built surface, and urbanization;
- short-vegetation height and sparse GEDI reference statistics;
- richer OSM road attributes;
- cached nationwide Geofabrik road extraction;
- selected-tile building polygon export and enrichment;
- optional **221-band extended master**.

All restored raster products are exported on the same 10 m UTM tile grid. Coarse datasets remain coarse-source information aligned to 10 m; alignment does not create genuine 10 m observations.

---

## 2. Exact raster contract

| Property | Required value |
|---|---|
| Pixel size | 10 m × 10 m |
| Nominal tile size | 10 km × 10 km |
| Nominal dimensions | 1000 × 1000 pixels |
| West of 90°E | EPSG:32645 |
| East of 90°E | EPSG:32646 |
| Affine transform | `[10, 0, 0, 0, -10, 0]` |
| UInt8 NoData | 255 |
| UInt16 NoData | 65535 |
| Int16 NoData | −32768 |
| Float32 NoData | −9999 |

At the 90°E seam, complete rectangular tiles may geometrically cross the meridian. Valid pixels are masked to Bangladesh intersected with the tile’s assigned UTM-zone region, preventing duplicated valid coverage.

---

## 3. Package structure

```text
Bangladesh_RF_v4/
├── gee/
│   ├── 01_gee_generate_tile_grid.js
│   ├── 02_gee_export_rf_tile.js
│   ├── 03_gee_export_seasonal_10m.js
│   ├── 04_gee_export_autonomous_metrics.js
│   ├── 05_gee_canopy_height_model.js
│   ├── 06_gee_export_auxiliary_context_10m.js
│   └── 07_gee_export_building_polygons.js
├── scripts/
│   ├── 06_python_derive_autonomous_morphology.py
│   ├── 07_python_fetch_osm_roads.py
│   ├── 08_python_build_master_stack.py
│   ├── 09_python_validate_10m.py
│   ├── 10_python_organize_drive_exports.py
│   ├── 11_python_estimate_storage.py
│   ├── 12_python_enrich_building_polygons.py
│   └── 13_python_build_extended_master_stack.py
├── colab/
│   └── Bangladesh_RF_10m_pipeline.ipynb
├── config/
│   └── project_config.json
├── docs/
│   ├── BAND_DICTIONARY.md
│   ├── DATA_SOURCES_AND_LIMITATIONS.md
│   ├── OFFICIAL_REFERENCES.md
│   ├── RUN_ORDER.md
│   └── STORAGE_ESTIMATE.md
├── tests/
│   └── synthetic_pipeline_test.py
├── gee_exports/
│   ├── grid/
│   ├── building_masks_10m/
│   ├── building_core_10m/
│   ├── building_morph_10m/
│   ├── clutter_classes_10m/
│   ├── clutter_continuous_10m/
│   ├── terrain_10m/
│   ├── seasonal_10m/
│   ├── morphology_base_10m/
│   ├── canopy_10m/
│   ├── aux_vegetation_10m/
│   ├── aux_hydrology_continuous_10m/
│   ├── aux_hydrology_classes_10m/
│   ├── aux_settlement_continuous_10m/
│   ├── aux_settlement_classes_10m/
│   └── building_polygons/
└── derived/
    ├── osm_roads/
    ├── osm_cache/
    ├── morphology/
    ├── master_stack/
    ├── extended_master/
    └── building_enrichment/
```

---

## 4. Output products per tile

### Core products

| Stage | Files | Bands |
|---|---:|---:|
| Static GEE export | 6 | 74 |
| Seasonal GEE export | 2 | 77 |
| Morphology-base intermediate | 1 | 24 |
| Canopy GEE export | 2 | 10 |
| OSM core raster | 1 | 5 |
| Python morphology | 1 | 17 |
| Decoded core master | 1 | **183** |

The 24-band morphology-base raster is an intermediate and is not inserted directly into the 183-band core master.

### Restored optional products

| Product | Bands | Storage type |
|---|---:|---|
| Auxiliary vegetation reference | 9 | Float32 |
| Auxiliary hydrology continuous | 11 | Float32 |
| Auxiliary hydrology classes | 2 | Int16 |
| Auxiliary settlement continuous | 8 | Float32 |
| Auxiliary settlement classes | 1 | Int16 |
| OSM road auxiliary | 7 | Int16 |
| Complete extended master | **221** | Float32 |

The extended count is `183 + 9 + 11 + 2 + 8 + 1 + 7 = 221`.

---

# Detailed implementation procedure

## Step 0 — Prepare accounts and storage

Required:

1. Google Earth Engine access.
2. Google Drive or a Google Cloud Storage bucket.
3. Python 3.10 or later, or Google Colab.
4. QGIS for visual inspection.
5. At least 3 TB for the core nationwide workflow, or 4–5 TB for the restored extended workflow. See the storage section.

Recommended project location in Drive:

```text
MyDrive/Bangladesh_RF_v4
```

Do not rename the project folder unless all configuration and notebook paths are updated consistently.

## Step 1 — Install Python dependencies

```bash
cd Bangladesh_RF_v4
python -m venv .venv
```

Linux/macOS:

```bash
source .venv/bin/activate
```

Windows PowerShell:

```powershell
.venv\Scripts\Activate.ps1
```

Install:

```bash
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Run the offline integration test:

```bash
python tests/synthetic_pipeline_test.py
```

Do not proceed until it completes without an exception.

## Step 2 — Generate the nationwide tile grid

1. Open Earth Engine Code Editor.
2. Paste `gee/01_gee_generate_tile_grid.js`.
3. Run it once.
4. Record the printed tile count.
5. Start both table tasks:
   - `BD_RF_10M_TILE_GRID_GEOJSON`
   - `BD_RF_10M_TILE_GRID_CSV`
6. Download or organize the resulting files:

```text
grid_bd_rf_10m_tiles.geojson
grid_bd_rf_10m_tiles.csv
```

The GeoJSON is required for OSM processing. The CSV is useful for batch tracking.

## Step 3 — Select diagnostic tiles

Before nationwide export, complete at least these diagnostic cases:

1. Dense urban tile.
2. Rural tile.
3. Coastal tile.
4. Tile adjacent to 90°E in zone 45.
5. Tile adjacent to 90°E in zone 46.
6. Tile with sparse buildings.

For the first run, use:

```javascript
var TILE_INDEX = 0;
```

Use the same `TILE_INDEX` in every GEE script for one tile. Record the printed ID, such as:

```text
Z46_E0050_N0260
```

## Step 4 — Export static core layers

Run `gee/02_gee_export_rf_tile.js`.

Keep:

```javascript
var TILE_SIZE_M = 10000;
var OUTPUT_SCALE_M = 10;
var OUTPUT_CRS_TRANSFORM = [10, 0, 0, 0, -10, 0];
var DRIVE_FOLDER = 'Bangladesh_RF_v4';
```

Start the six tasks:

1. Building masks.
2. Building core.
3. Building morphology.
4. Clutter classes.
5. Clutter continuous.
6. Terrain.

For a new account or modified script, start only one task first and confirm completion.

## Step 5 — Export seasonal core layers

Run `gee/03_gee_export_seasonal_10m.js` with the same tile index.

Start:

1. Seasonal continuous.
2. Seasonal classes.

The default analysis year is 2023.

## Step 6 — Export morphology-base intermediate

Run `gee/04_gee_export_autonomous_metrics.js` with the same tile index.

Start the single 24-band morphology-base task.

The processing halo is required for distances and neighbourhood statistics. Do not reduce it without revising the maximum-distance contract.

## Step 7 — Export canopy products

Run `gee/05_gee_canopy_height_model.js`.

1. Confirm that the GEDI training sample count is greater than zero.
2. Keep national training enabled for nationally consistent output.
3. Start canopy continuous and canopy class tasks.

The model pairs 2022 GEDI labels with 2022 predictors, then predicts the 2023 canopy surface.

## Step 8 — Export restored auxiliary context

Run `gee/06_gee_export_auxiliary_context_10m.js` using the same tile index.

Default tasks:

1. `aux_vegetation_10m`
2. `aux_hydrology_continuous_10m`
3. `aux_hydrology_classes_10m`
4. `aux_settlement_continuous_10m`
5. `aux_settlement_classes_10m`

Restored information includes:

- Global Pasture Watch short vegetation height;
- sparse GEDI RH98 median, p90, and support counts;
- annual Dynamic World tree, grass, crop, and shrub probabilities;
- MERIT elevation, HAND/HND, upstream area, river width, permanent-water code, and flow direction;
- persistent-water distance, 1 km relief, and flood-susceptibility proxy;
- GHSL average height, volume, population, built surface, non-residential fractions, and urbanization class.

The coarse-source GHSL and MERIT values are aligned to 10 m for stacking. They must not be described as native 10 m measurements.

## Step 9 — Export building polygons for selected tiles

This is optional and should normally be used for urban study tiles, not launched automatically for every tile.

Run `gee/07_gee_export_building_polygons.js`.

The output contains:

- polygon geometry;
- Open Buildings confidence and source properties;
- metric area and perimeter;
- compactness;
- UTM centroid;
- optional temporal mean height when `SAMPLE_TEMPORAL_HEIGHT = true`.

Expected output:

```text
building_polygons_Z46_E0050_N0260.geojson
```

Dense urban tiles may contain very large feature counts.

## Step 10 — Organize flattened Drive exports

Run:

```bash
python scripts/10_python_organize_drive_exports.py \
  --source /path/to/Drive/Bangladesh_RF_v4 \
  --project-root /path/to/Bangladesh_RF_v4
```

Use `--copy` only when the flattened originals must be retained. Copying temporarily doubles storage. Use `--overwrite` only for intentional replacement.

The organizer now handles core products, all five restored auxiliary products, grid files, and building polygons.

## Step 11 — Validate GEE rasters

For diagnostic tiles:

```bash
python scripts/09_python_validate_10m.py \
  gee_exports \
  --strict-tile-size \
  --deep \
  --json-report logs/gee_validation.json \
  --csv-report logs/gee_validation.csv
```

A valid full tile must have:

- 10 m resolution;
- EPSG:32645 or EPSG:32646 consistent with its ID;
- exact 1000 × 1000 dimensions;
- exact bounds encoded by the tile ID;
- no affine rotation or shear;
- complete, unique band descriptions;
- correct product-specific band count;
- a defined NoData value.

Sparse GEDI bands and conditional direction bands may legitimately be entirely NoData on some tiles; these are warnings rather than automatic failures.

## Step 12 — Generate OpenStreetMap roads

### 12.1 Diagnostic tile: Overpass mode

```bash
python scripts/07_python_fetch_osm_roads.py \
  --mode overpass \
  --grid gee_exports/grid/grid_bd_rf_10m_tiles.geojson \
  --tile-id Z46_E0050_N0260 \
  --output-vector derived/osm_roads/Z46_E0050_N0260.gpkg \
  --output-raster derived/osm_roads/Z46_E0050_N0260_roads_10m.tif \
  --output-aux-raster derived/osm_roads/Z46_E0050_N0260_road_aux_10m.tif \
  --distance-max-m 5000 \
  --query-buffer-m 5000
```

Do not submit hundreds of simultaneous requests to a public Overpass endpoint.

### 12.2 Nationwide processing: Geofabrik mode

```bash
python scripts/07_python_fetch_osm_roads.py \
  --mode geofabrik \
  --grid gee_exports/grid/grid_bd_rf_10m_tiles.geojson \
  --tile-id Z46_E0050_N0260 \
  --cache-dir derived/osm_cache \
  --output-vector derived/osm_roads/Z46_E0050_N0260.gpkg \
  --output-raster derived/osm_roads/Z46_E0050_N0260_roads_10m.tif \
  --output-aux-raster derived/osm_roads/Z46_E0050_N0260_road_aux_10m.tif
```

The official Bangladesh Geofabrik GeoPackage ZIP is downloaded once and reused. The current URL is stored in the script and configuration. Use `--refresh-geofabrik` to replace the cached archive with the latest release.

The core road raster remains five bands:

1. Road mask.
2. Road class.
3. Width in decimetres.
4. Orientation in deci-degrees.
5. Distance to road surface edge.

The restored auxiliary road raster contains seven bands:

1. Centerline mask.
2. Distance to centerline.
3. Distance to road edge.
4. Bridge mask.
5. Tunnel mask.
6. One-way mask.
7. OSM layer value.

## Step 13 — Derive the 17-band morphology raster

```bash
python scripts/06_python_derive_autonomous_morphology.py \
  --building-core gee_exports/building_core_10m/building_core_10m_Z46_E0050_N0260.tif \
  --morphology-base gee_exports/morphology_base_10m/morphology_base_10m_Z46_E0050_N0260.tif \
  --building-morph gee_exports/building_morph_10m/building_morph_10m_Z46_E0050_N0260.tif \
  --roads derived/osm_roads/Z46_E0050_N0260_roads_10m.tif \
  --canopy gee_exports/canopy_10m/canopy_10m_canopy_continuous_2023_Z46_E0050_N0260.tif \
  --output derived/morphology/Z46_E0050_N0260_morphology_10m.tif
```

Every supplied raster must be on the identical grid. The script rejects shifted optional inputs rather than silently resampling them.

## Step 14 — Build the unchanged 183-band core master

Use the twelve final core rasters:

1. Building masks.
2. Building core.
3. Building morphology.
4. Clutter classes.
5. Clutter continuous.
6. Terrain.
7. Seasonal continuous.
8. Seasonal classes.
9. Canopy continuous.
10. Canopy classes.
11. OSM core roads.
12. Python morphology.

Example:

```bash
python scripts/08_python_build_master_stack.py \
  --inputs \
    gee_exports/building_masks_10m/FILE.tif \
    gee_exports/building_core_10m/FILE.tif \
    gee_exports/building_morph_10m/FILE.tif \
    gee_exports/clutter_classes_10m/FILE.tif \
    gee_exports/clutter_continuous_10m/FILE.tif \
    gee_exports/terrain_10m/FILE.tif \
    gee_exports/seasonal_10m/SEASONAL_CONTINUOUS_FILE.tif \
    gee_exports/seasonal_10m/SEASONAL_CLASSES_FILE.tif \
    gee_exports/canopy_10m/CANOPY_CONTINUOUS_FILE.tif \
    gee_exports/canopy_10m/CANOPY_CLASSES_FILE.tif \
    derived/osm_roads/Z46_E0050_N0260_roads_10m.tif \
    derived/morphology/Z46_E0050_N0260_morphology_10m.tif \
  --expected-band-count 183 \
  --output derived/master_stack/rf_master_10m_Z46_E0050_N0260.tif
```

The Colab notebook resolves the actual filenames automatically.

## Step 15 — Build the complete 221-band extended master

```bash
python scripts/13_python_build_extended_master_stack.py \
  --core-master derived/master_stack/rf_master_10m_Z46_E0050_N0260.tif \
  --aux-vegetation gee_exports/aux_vegetation_10m/aux_vegetation_10m_Z46_E0050_N0260.tif \
  --aux-hydrology-continuous gee_exports/aux_hydrology_continuous_10m/aux_hydrology_continuous_10m_Z46_E0050_N0260.tif \
  --aux-hydrology-classes gee_exports/aux_hydrology_classes_10m/aux_hydrology_classes_10m_Z46_E0050_N0260.tif \
  --aux-settlement-continuous gee_exports/aux_settlement_continuous_10m/aux_settlement_continuous_10m_Z46_E0050_N0260.tif \
  --aux-settlement-classes gee_exports/aux_settlement_classes_10m/aux_settlement_classes_10m_Z46_E0050_N0260.tif \
  --road-aux derived/osm_roads/Z46_E0050_N0260_road_aux_10m.tif \
  --output derived/extended_master/rf_extended_master_10m_Z46_E0050_N0260.tif \
  --require-complete
```

Without `--require-complete`, the script can build a partial extended stack from whichever restored products are available. Production runs should use `--require-complete`.

## Step 16 — Enrich selected-tile building polygons

```bash
python scripts/12_python_enrich_building_polygons.py \
  --buildings gee_exports/building_polygons/building_polygons_Z46_E0050_N0260.geojson \
  --context-raster derived/osm_roads/Z46_E0050_N0260_roads_10m.tif \
  --context-raster derived/osm_roads/Z46_E0050_N0260_road_aux_10m.tif \
  --context-raster derived/morphology/Z46_E0050_N0260_morphology_10m.tif \
  --context-raster gee_exports/aux_hydrology_continuous_10m/aux_hydrology_continuous_10m_Z46_E0050_N0260.tif \
  --output derived/building_enrichment/Z46_E0050_N0260_buildings_enriched.gpkg
```

Added shape fields include:

- area and perimeter;
- compactness;
- convexity;
- long and short sides;
- elongation;
- axial orientation;
- hole count;
- sampled raster context;
- building-road orientation difference when road orientation is available.

Use representative-point sampling by default. Use `--sample-method centroid` only when centroid sampling is explicitly required.

## Step 17 — Validate final products

```bash
python scripts/09_python_validate_10m.py \
  derived/master_stack \
  derived/extended_master \
  derived/osm_roads \
  derived/morphology \
  --strict-tile-size \
  --deep \
  --json-report logs/final_validation.json \
  --csv-report logs/final_validation.csv
```

Then inspect in QGIS:

1. Building masks align with imagery.
2. Roads align with OpenStreetMap basemap.
3. Water and flood indicators are plausible at coast and rivers.
4. No shifted layers exist.
5. No duplicate valid pixels appear at 90°E.
6. Core masters always have 183 bands.
7. Complete extended masters always have 221 bands.
8. Band descriptions are identical across different tiles.

## Step 18 — Scale to nationwide batches

Do not launch every GEE task at once.

Recommended sequence:

1. Complete the diagnostic tile set.
2. Export 5–10 tiles.
3. Validate and inspect them.
4. Increase to manageable batches based on account quota and Drive capacity.
5. Record completed tile IDs in the grid CSV.
6. Use Geofabrik mode for national OSM processing.
7. Build and validate each master after its inputs are complete.
8. Keep logs for failed or rerun tiles.

---

## 5. Storage planning

The default assumption is **1,800 full tiles**, including coastline and UTM-zone overhead.

Run exact estimates after script 01 prints the tile count:

### Core workflow

```bash
python scripts/11_python_estimate_storage.py --tiles EXACT_COUNT
```

At 1,800 tiles:

- Core compact inputs: 615.6 GB raw.
- Morphology intermediate: 86.4 GB raw.
- Core masters: 1,317.6 GB raw.
- Core total: approximately 2.02 TB raw.
- Recommended workspace: **3 TB**.
- With Drive duplicates and backup: **4 TB**.

### Extended workflow, replacing core masters with extended masters

```bash
python scripts/11_python_estimate_storage.py \
  --tiles EXACT_COUNT \
  --include-auxiliary \
  --include-extended-master
```

At 1,800 tiles:

- Restored auxiliary rasters: 237.6 GB raw.
- Extended masters: 1,591.2 GB raw.
- Combined total: approximately 2.53 TB raw.
- Geofabrik cache allowance: approximately 2.2 GB.
- Recommended workspace: **4 TB**.
- With Drive duplicates and backup: **5 TB**.

### Retaining both core and extended masters

```bash
python scripts/11_python_estimate_storage.py \
  --tiles EXACT_COUNT \
  --include-auxiliary \
  --include-extended-master \
  --retain-core-master
```

At 1,800 tiles, the raw total is approximately **3.85 TB**. Plan for **5 TB working storage** or **6 TB with duplicates and backup**.

Building polygon vectors are excluded from the calculation because size varies sharply between rural and dense urban tiles.

---

## 6. Important limitations

- MERIT Hydro is approximately 90 m native data and has known limitations in deltas, braided channels, bifurcations, and coastal lowlands.
- GHSL population, volume, and urbanization layers are 100 m or 1 km native contextual products, even though they are aligned to the 10 m output grid.
- GEDI reference bands are sparse and may be entirely NoData on some tiles.
- Global Pasture Watch short-vegetation height is not forest top-of-canopy height.
- Road widths are inferred when explicit OSM width or lane information is unavailable.
- OSM completeness and tagging quality vary geographically.
- The building polygon workflow uses Open Buildings polygons and is not a cadastral database.
- The flood-susceptibility band is a descriptive proxy, not a calibrated hazard or probability product.
- Real Earth Engine execution, task memory, account quotas, and live dataset availability must still be verified on diagnostic tiles.

---

## 7. Recommended production baseline

Use:

- the 183-band core master for stable nationwide RF modelling;
- the 221-band extended master when hydrology, settlement, richer roads, and sparse vegetation reference context are required;
- enriched building polygons only for selected urban morphology studies.

Do not replace the core workflow with the older mixed-resolution package. The restored components in this package retain the exact-grid, validation, NoData, zone-mask, and deterministic-schema controls of the latest workflow.
