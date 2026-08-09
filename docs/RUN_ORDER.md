# Execution order

## Core workflow

1. Run `gee/01_gee_generate_tile_grid.js` once.
2. Select one diagnostic `TILE_INDEX`.
3. Run `gee/02_gee_export_rf_tile.js` and start six tasks.
4. Run `gee/03_gee_export_seasonal_10m.js` and start two tasks.
5. Run `gee/04_gee_export_autonomous_metrics.js` and start one task.
6. Run `gee/05_gee_canopy_height_model.js` and start two tasks.
7. Organize Drive exports with script 10.
8. Validate all GEE rasters with script 09.
9. Generate the five-band OSM core raster with script 07.
10. Generate the 17-band morphology raster with script 06.
11. Build the 183-band core master with script 08.
12. Validate and visually inspect the core master.

## Restored optional workflow

13. Run `gee/06_gee_export_auxiliary_context_10m.js` and start five tasks.
14. For selected tiles, run `gee/07_gee_export_building_polygons.js`.
15. Use script 07 with `--output-aux-raster` to produce the seven restored road bands.
16. Use `--mode geofabrik` for nationwide roads; use Overpass only for diagnostic tiles.
17. Build the complete 221-band extended master with script 13 and `--require-complete`.
18. Enrich selected-tile building polygons with script 12.
19. Validate auxiliary and extended rasters with script 09.
20. Scale to national batches only after urban, rural, coastal, sparse-building, and both 90°E seam diagnostic cases pass.

The root `README.md` contains complete commands, filename examples, storage assumptions, and troubleshooting guidance.
