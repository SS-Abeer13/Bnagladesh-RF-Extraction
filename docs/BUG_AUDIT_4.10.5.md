# Bug audit 4.10.5

Fifth-pass audit of the uniform 10 m Bangladesh RF project.

## Newly corrected defects

1. **Northing-gradient sign:** Earth Engine `Image.derivative()` operates in image pixel coordinates. A north-up affine transform has negative row-to-northing scale, so the raw y derivative had the opposite sign from UTM northing. The y gradient is now multiplied by −1 and divided by 10 m.
2. **Edge-normal/tangent confusion:** The previous building orientation represented the gradient normal. RF street/building alignment requires the edge tangent; both GEE and NumPy implementations now rotate by 90° and use a clockwise-from-UTM-north axial convention.
3. **Tile-specific normalization:** Building and canopy heights were normalized by each tile’s 99th percentile, making identical physical heights produce different values in neighboring tiles. Fixed 30 m reference scales now provide national consistency.
4. **Fallback distance contamination:** Outside-country NoData could be interpreted as open space, and empty-building tiles could measure distance to the array boundary. The fallback now operates only on valid support and returns the 5 km cap when no target exists.
5. **Temporal-count overflow:** A 250 m neighborhood count stored at ×100 could exceed UInt16. Neighborhood temporal counts now use ×10; the cell-level fractional count remains ×100.
6. **Extensive-count resampling:** Temporal fractional building counts were previously exposed to continuous resampling before summation. Native counts now flow directly through overlap-weighted sum aggregation.
7. **Canopy temporal mismatch:** Multi-year or 2023 labels were not suitable for a 2023 predictor pairing because GEDI entered hibernation in March 2023. The default training pair is 2022 labels plus 2022 predictors, applied to 2023 predictors.
8. **Coastal water omission:** JRC historical surface-water support excludes ocean pixels. Dynamic World water probability now supplements the target mask used for distance to water.
9. **GHSL built-surface interpolation:** `built_surface` is square metres per source cell, not an intensive reflectance-like variable. It is now converted to a fraction, aggregated with overlap weighting, and converted back to m² per 10 m target cell.
10. **Unstable master schema:** Duplicate decoded names previously depended on source filenames or caller order. Stable product namespaces and canonical product ordering now make all master tiles schema-identical.
11. **Unstable default mask:** The default common mask depended on the first CLI input. It now uses the canonical first product after sorting.
12. **Destructive paths:** Local processing commands could overwrite an input raster. Output and manifest paths are now checked against all protected inputs before processing.
13. **OSM/grid interoperability:** Strict zero-tolerance geometry comparison rejected harmless WGS84 GeoJSON serialization error. The tolerance now permits sub-metre round-trip differences while still rejecting a 10 m grid shift.
14. **Discovery gaps:** Uppercase GeoTIFF suffixes, case-varied tile IDs, and valid `.json` grids are now recognized.
15. **Water-distance halo mismatch:** The water-distance cap was 30 km, but Dynamic World ocean support was requested only around the 500 m general halo. A dedicated 30 km search geometry now supplies coastal targets.
16. **Small-radius density bias:** Building density divided discrete 10 m neighborhood counts by continuous `pi*r^2`. The denominator now uses the exact raster-kernel support area.

## Contract after correction

- Common grid: 10 m, 1000 × 1000 pixels per nominal tile.
- Final compact inputs: 183 bands.
- Intermediate morphology base: 24 bands.
- Final decoded master: 183 Float32 bands with deterministic ordering and names.
- Orientation: axial tangent direction, clockwise from UTM north, NoData where undefined.
- Standard national canopy configuration: train on 2022, predict 2023.
