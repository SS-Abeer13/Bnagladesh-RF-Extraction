# Bug audit 4.10.4

Fourth-pass audit of the uniform 10 m Bangladesh RF project.

## Corrected defects

1. **Gradient unit mismatch:** Earth Engine image gradients are discrete derivatives in pixel coordinates. The morphology export now divides building and vegetation gradients by the 10 m pixel spacing so the stored values are per metre, matching the Python fallback.
2. **False orientation on flat pixels:** Orientation is now NoData unless building-edge strength exceeds 0.015 coverage fraction per metre.
3. **Tile-edge inside-distance bias:** Script 04 now exports a halo-aware `building_inside_distance_m`; Python uses it instead of the tile-local distance-transform result.
4. **Edge-density semantic mismatch:** GEE now calculates the fraction of thresholded edge pixels, matching the Python implementation, rather than averaging edge magnitude.
5. **Canopy temporal leakage:** GEDI labels are restricted to `MODEL_YEAR`, matching the annual Sentinel/Dynamic World/SAR predictor period.
6. **False road orientation:** Non-road pixels now contain NoData in the road-orientation band; actual 0° roads remain valid.
7. **Flat-terrain direction:** Aspect is masked below 0.1° slope and northness/eastness are set to neutral zero rather than north-facing.
8. **False validation failures:** Deep validation now permits conditionally undefined orientation/width bands to be all-NoData on roadless, edge-free, or flat tiles while still failing missing required bands.
9. **Empty-building fallback:** Local free-space distance now returns the 5 km cap when no building exists, instead of measuring to the NumPy array boundary; all fallback distances are capped consistently.
10. **Duplicate band safety:** The morphology stage now rejects duplicate band descriptions instead of silently selecting the last duplicate.
11. **Product contract:** The morphology-base product now contains 24 bands, and the validator, storage estimator, tests, and documentation use the same count.

## Unchanged contract

The final decoded master stack remains 183 bands because `morphology_base` is an intermediate input and is not added directly to the final master stack.
