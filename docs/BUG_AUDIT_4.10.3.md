# Third-pass bug audit — v4.10.3

## Scope

The audit used a clean extraction of v4.10.2 and reviewed all GEE scripts, Python scripts, the Colab notebook, product contracts, masks, alignment rules, storage arithmetic and synthetic tests.

## Corrected defects

| Severity | Defect | Effect | Correction |
|---|---|---|---|
| Critical | Zone seam tiles were masked only by Bangladesh | Duplicate valid raster coverage near 90°E | Mask every export by Bangladesh intersected with its assigned UTM-zone region |
| High | Boundary-touching cells could survive grid filtering | Empty/sliver cells and unstable tile counts | Use `coveringGrid()` and require positive intersection area |
| High | OSM geometry was not checked against its tile ID | Wrong grid feature could generate a correctly named but spatially wrong raster | Compare projected geometry with the exact encoded 10 km box |
| High | Master bands retained different source footprints | OSM values remained valid offshore/outside the assigned zone | Apply one common mask-reference footprint to all bands |
| High | Master completeness was not enforced | Missing products could silently produce a partial stack | Require 183 bands by default |
| High | Optional morphology rasters were silently reprojected | Shifted roads/canopy could corrupt morphology | Reject non-identical grids |
| High | Some composite images were directly resampled | Possible Earth Engine runtime failure or undefined projection behavior | Resample source images before compositing; snap derived products without direct composite resampling |
| Medium | Tiny negative denominators became positive epsilon | Sign reversal and clipping artefacts in spectral ratios | Preserve denominator sign |
| Medium | Height standard deviation included non-building zeros | Inflated/biased building-height variability | Restrict the neighborhood reducer to valid height support |
| Medium | Canopy prediction remained nonzero outside tree support | False RF obstruction over roads, water and bare/built surfaces | Zero prediction outside tree probability and NDVI support |
| Medium | Validator expected 7 morphology-base bands | Correct 23-band exports would fail validation | Correct product contract to 23 |
| Medium | Dataset-level deep mask could hide an empty band | Partially failed export could pass | Validate every band mask independently |
| Low | Colab grid fallback could select CSV | OSM stage would fail reading geometry | Restrict fallback to GeoJSON/JSON/GPKG |
| Low | Directory discovery ignored uppercase GeoTIFF suffixes | Some rasters were skipped | Case-insensitive suffix discovery |

## Remaining operational risks

These are not code defects that can be eliminated offline:

- Earth Engine quotas and memory limits vary by account and tile.
- Public Overpass endpoints can throttle nationwide extraction.
- Cloud-free seasonal coverage varies by tile and year.
- GEDI and Open Buildings are model/observation products with uncertainty.
- A nationwide public-Overpass workflow is slower and less reproducible than using a dated local OSM PBF extract.

## Required live acceptance test

1. Run grid script 01 and record the exact tile count.
2. Run scripts 02–05 for one urban tile and one coastal/seam tile.
3. Complete all Earth Engine exports.
4. Run strict/deep validation.
5. Run OSM, morphology and master-stack stages.
6. Confirm the master has 183 bands and a common valid mask.
7. Inspect the 90°E seam and coastal NoData boundary in QGIS.
