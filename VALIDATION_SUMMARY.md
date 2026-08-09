# Validation summary — v4.11.0

## Offline checks completed

- Seven Earth Engine JavaScript files passed `node --check`.
- All Python scripts and tests passed compilation.
- The synthetic integration test passed for the original core workflow.
- The five-band OSM core raster retained its existing contract.
- The seven-band OSM auxiliary raster passed exact-grid, empty-road, distance, orientation, and attribute tests.
- The restored organizer rules correctly routed auxiliary rasters and building polygons.
- The complete extended-master test produced exactly 221 Float32 bands.
- Building polygon shape calculation and raster-context sampling passed.
- The validator recognizes all restored product band counts and conditional sparse bands.
- The Colab notebook parses with valid cell IDs and contains the optional extended-master stage.

## Not executed in this environment

- Live Google Earth Engine server tasks.
- Live Overpass requests.
- Download and inspection of the approximately 1 GB current Geofabrik Bangladesh GeoPackage.
- Nationwide quota, memory, runtime, and storage behaviour.

## Required live diagnostic validation

Before national production, run urban, rural, coastal, sparse-building, and both 90°E seam cases. Confirm 183 core bands, 221 complete extended bands, exact raster alignment, plausible hydrology/settlement values, and consistent band descriptions across tiles.
