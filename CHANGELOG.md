# Changelog

## 4.11.0 — restored extended context

- Preserved the existing 183-band core master and exact 10 m grid contract.
- Added `06_gee_export_auxiliary_context_10m.js` with five optional products:
  - 9-band vegetation/GEDI reference;
  - 11-band hydrology continuous context;
  - 2-band hydrology classes;
  - 8-band settlement continuous context;
  - 1-band settlement class.
- Added `07_gee_export_building_polygons.js` for selected-tile Open Buildings vector export.
- Extended OSM processing with cached Geofabrik mode for nationwide runs.
- Added a seven-band OSM road auxiliary raster containing centerlines, centerline/edge distances, bridge, tunnel, one-way, and layer attributes.
- Retained the original five-band OSM core raster for backward compatibility.
- Added `12_python_enrich_building_polygons.py`.
- Added `13_python_build_extended_master_stack.py`; a complete stack contains 221 bands.
- Updated the Drive organizer, raster validator, storage estimator, project configuration, Colab notebook, band dictionary, source limitations, official references, and run order.
- Expanded synthetic tests to cover the 221-band stack, road auxiliary raster, auxiliary organizer rules, and building polygon enrichment.

## 4.10.5-audited — 2026-08-02

- Corrected north-up raster derivative sign so GEE gradients use positive UTM northing rather than positive image-row direction.
- Converted building orientation from gradient-normal direction to building-edge tangent direction and synchronized the NumPy fallback convention.
- Replaced per-tile percentile height normalization with fixed 30 m physical reference scales for cross-tile consistency.
- Made inside-building fallback distance ignore outside-country NoData and return the 5 km cap when no valid building exists.
- Changed 250 m temporal-building neighborhood storage from ×100 to ×10 to prevent UInt16 saturation.
- Preserved temporal fractional building counts as extensive quantities during native-to-10 m aggregation.
- Paired canopy training labels and predictors in 2022, then applied the national relationship to the 2023 predictor stack.
- Added Dynamic World water to coastal distance targets because historical surface-water occurrence omits ocean support.
- Added a dedicated 30 km Dynamic World search halo so coastal water distance is not truncated by the 500 m general processing buffer.
- Replaced continuous `pi*r^2` density denominators with the exact discrete 10 m neighborhood support area.
- Converted GHSL built surface from m²/source-cell to built fraction before overlap-weighted alignment, then restored m²/target-cell.
- Made master-stack product order, duplicate-band namespaces, and default common-mask selection deterministic under input reordering.
- Added duplicate-band, duplicate-input, output-overwrite, and manifest-overwrite guards.
- Tightened morphology alignment handling and corrected road/building directional NoData semantics.
- Added case-insensitive raster/tile discovery, `.json` grid organization, and safe sub-metre GeoJSON round-trip tolerance.
- Expanded the synthetic audit to cover all fifth-pass defects and reversed-input schema stability.

## 4.10.4-audited — 2026-08-02

- Converted autonomous building and vegetation gradients from pixel-coordinate differences to per-metre values.
- Made GEE and Python building-edge density use the same thresholded-edge fraction definition.
- Masked building orientation where no meaningful edge exists.
- Added halo-aware inside-building distance to the morphology base and Python output.
- Restricted GEDI canopy labels to the same `MODEL_YEAR` as predictor data.
- Stored road orientation as NoData away from roads while preserving valid 0° roads.
- Masked terrain aspect on nearly flat ground and set flat-terrain northness/eastness to neutral zero.
- Made deep validation tolerate conditionally undefined sparse bands while still failing missing required bands.
- Added decoded sparse-band names to the master-stack validation rules.
- Corrected the local no-building distance fallback and capped fallback distances at 5 km.
- Rejected duplicate morphology input-band descriptions.
- Updated the morphology-base contract and storage estimate from 23 to 24 Int16 bands.
- Expanded synthetic tests for all fourth-pass defects.

## 4.10.3-audited — 2026-08-02

- Replaced repeated image-vectorization grid construction with projection-native `Geometry.coveringGrid()` cells.
- Removed boundary-touching cells with zero/near-zero zone or Bangladesh intersection area.
- Added zone-specific raster masks so UTM seam tiles remain full rectangles without duplicate valid pixels across 90°E.
- Preserved the sign of near-zero denominators in guarded spectral-index division.
- Moved temporal-building and DEM resampling onto source images before mosaicking and removed direct resampling of computed composites.
- Restricted autonomous building-height standard deviation to pixels with valid building-height support.
- Zeroed predicted canopy height outside tree/NDVI support to prevent false canopy obstruction over non-tree surfaces.
- Added exact grid-geometry verification before OSM download and rasterization.
- Made Python morphology reject shifted road and canopy rasters instead of silently resampling them.
- Applied a common Bangladesh-and-zone mask to all master-stack bands.
- Enforced the complete 183-band master-stack contract by default.
- Corrected the validator’s morphology-base contract from 7 bands to the actual 24 bands.
- Added case-insensitive GeoTIFF discovery, product-specific band counts, strict NoData/description checks, and per-band all-NoData detection.
- Restricted Colab grid fallback discovery to geometry-bearing formats and added explicit master mask/count arguments.
- Expanded the synthetic integration test for geometry mismatch, optional-input misalignment, incomplete masters, common masks, and uppercase extensions.

## 4.10.2-audited — 2026-08-02

- Prevented `reduceToVectors` from clipping coastal and zone-boundary cells by vectorizing over a buffered extent and retaining full 10 km cells.
- Added zone-region filtering to keep the grid definitions identical across scripts 01–05.
- Set the 4 m UTM projection before painting Open Buildings footprints, preventing coarse default-projection rasterization.
- Anchored terrain processing to a fixed global 30 m UTM transform before 10 m alignment.
- Replaced the canopy-model EVI expression with guarded division and clamping.
- Added halo-aware building-morph overrides to the Python morphology stage and Colab notebook.
- Added valid Jupyter cell IDs to remove future notebook-format failures.
- Added a standalone synthetic end-to-end audit test and a storage estimator script.
- Raised the conservative national assumption to 1,800 tiles, 3 TB working storage, or 4 TB with duplicates/backups.

## 4.10.1-audited — 2026-08-02

- Corrected the Colab grid filename and replaced hard-coded incomplete stack inputs with deterministic per-tile file discovery.
- Added all 12 final input products to the 183-band master-stack workflow.
- Forced OSM rasters onto the exact UTM 10 m tile transform derived from the tile ID.
- Added a 5 km OSM query halo so road-distance values remain valid at tile edges.
- Corrected empty-road distance rasters to use the configured cap instead of a false distance-transform pattern.
- Added robust handling for clipped line and geometry-collection outputs.
- Made Python morphology local statistics NoData-aware.
- Corrected scale decoding when unit tokens are followed by year or provenance suffixes, including `_dm_2023` and `_cdeg_src30m`.
- Added duplicate-input and tolerant affine checks to master-stack construction.
- Made Python morphology prefer the halo-aware GEE building-distance band instead of a tile-edge-biased local distance transform.
- Masked derived road width/orientation outside actual road pixels.
- Added strict CRS, origin, affine, filename-bound, band-description, and deep valid-pixel checks to the validator.
- Rasterized building centroids directly on the 10 m grid instead of aggregating a 4 m point raster.
- Increased the autonomous morphology processing halo to cover the full 5 km distance cap.
- Restricted canopy training samples to valid GEDI support and configured the training collection through 2025-07-02 (superseded in 4.10.4 by same-year GEDI filtering).
- Moved bilinear resampling onto source images before collection compositing, as required by the Earth Engine resampling API.
- Applied bilinear alignment to continuous S1, S2, Dynamic World probability, and GHSL continuous layers.
- Replaced normalized-difference calls with guarded ratio calculations to avoid unintended masking from negative reflectance values.
- Added a complete step-by-step README, troubleshooting guide, Colab workflow, and national storage estimate.

## 4.10m-uniform — 2026-08-01

- Rebuilt every raster export around a uniform 10 m output grid.
- Replaced 4 m building exports with 10 m aggregate products.
- Aligned terrain outputs to 10 m while retaining `src30m` provenance in names.
- Added four-season optical, SAR, land-cover, and flood-variation exports.
- Added 10 m GEDI-trained canopy prediction workflow.
- Added autonomous morphology base and Python-derived morphology.
- Added per-tile OpenStreetMap road download, classification, width, orientation, and distance rasterization.
- Added master-stack assembly, scale decoding, manifests, and strict grid validation.
- Corrected metric grid vectorization and Drive filename handling.
