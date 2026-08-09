# Data sources and limitations

## Meaning of “uniform 10 m”

Uniform 10 m means common output pixel spacing, affine transform and tile alignment. All Earth Engine exports use `[10, 0, 0, 0, -10, 0]` in the selected UTM CRS. It does not mean every source has native 10 m information.

| Layer group | Main source resolution/character | 10 m treatment |
|---|---|---|
| Building polygons | Vector footprints | Rasterized at 4 m and aggregated to 10 m |
| Open Buildings Temporal | Effective 4 m raster | Mean/max/sum aggregation to 10 m |
| Sentinel-2 indices | 10–20 m source bands | Harmonized to the 10 m tile grid |
| Sentinel-1 | Approximately 10 m GRD pixel spacing | Median composite on the 10 m grid |
| Dynamic World | 10 m | Direct 10 m composite |
| GHSL built surface | 10 m, extensive m²/cell quantity | Convert to built fraction, overlap-weighted aggregation, then multiply by the 100 m² target-cell area |
| Surface water | Coarser historical product | Bilinear/categorical alignment as appropriate |
| Copernicus DEM | 30 m DSM | Source tiles use bilinear resampling before mosaicking; derivatives remain 30 m information snapped to the 10 m grid |
| GEDI | Sparse approximately 25 m footprint observations | Train with 2022 labels and 2022 predictors, then apply the fitted relationship to 2023 predictors |
| OSM roads | Vector geometry with incomplete tags | Per-tile rasterization and width inference |

## Analytical cautions

- Copernicus DEM is a digital surface model. In built-up areas it may include structures and vegetation. Aspect is undefined on nearly flat terrain; northness/eastness are set to neutral zero there.
- Building heights and temporal-building probabilities contain model uncertainty and spatial coverage limitations.
- Sentinel seasonal composites depend on available cloud-free and valid SAR observations.
- A 10 m grid cannot represent narrow roads, alleys or small gaps exactly. Road orientation is undefined and stored as NoData off-road.
- OSM road width is inferred from `width`, then `lanes`, then class defaults. It is a modelling attribute, not a surveyed width.
- The GHSL road layer is retained only as a fallback where OSM is unavailable.
- Canopy height is a model prediction, not a direct 10 m observation. The default model is trained with 2022 GEDI labels and 2022 predictors, then applied to 2023 predictors because the GEDI instrument entered hibernation during 2023. It is forced to zero outside minimum tree-probability and NDVI support. Validate it locally before using it as a deterministic obstruction height.
- The RF clutter class is an environmental category, not a calibrated propagation-loss value.
- Full 10 km cells are retained at the 90°E two-zone seam, but each raster is masked to its assigned Bangladesh/zone intersection. Tile rectangles can overlap geometrically; valid raster pixels do not.
- GEE rasters are masked outside the assigned Bangladesh/UTM-zone intersection. The standalone OSM raster covers the full tile for cross-boundary distance calculations; Python morphology and the final master stack apply the common GEE building-mask footprint.

- GHSL `built_surface` is an extensive quantity in square metres per source cell. It must not be treated as an ordinary continuous intensity; the project conserves area through fraction-based overlap weighting.
- Water distance is capped at 30 km. Dynamic World ocean support is queried over the same 30 km radius; reducing that halo truncates coastal distances.
- Building and vegetation gradients are expressed per metre in UTM east/north coordinates. The northing derivative reverses the image-row sign implied by a north-up affine transform.
- Building and road orientation are axial tangent directions: 0° means north–south, 90° means east–west, and 180° is equivalent to 0°.
- National canopy training is repeated when script 05 is run for each tile. This is computationally expensive but preserves a common national model configuration. Do not mix national and local-training outputs without recording the difference.

## Recommended validation

- Compare building masks against recent high-resolution imagery in several urban and rural tiles.
- Compare modelled canopy height with available field or lidar references.
- Check monsoon water expansion against known flood periods.
- Compare OSM road geometry and width classes against local maps.
- Keep source/provenance fields in the master-stack manifest when sampling XCAL measurements later.

## Restored auxiliary context

### MERIT Hydro

MERIT Hydro is approximately 90 m native hydrography. Its elevation, HAND/HND, upstream area, river width, water code, and flow-direction code are aligned to the 10 m output grid. Known source limitations include delta bifurcations, braided channels, imperfect coastal masks, and one-downstream-direction assumptions. These bands are contextual predictors, not 10 m hydrodynamic observations.

### GHSL settlement context

GHSL building height, volume, population, built surface, and degree of urbanization are 100 m or 1 km native products. Extensive totals are converted to source-cell density, aligned, then expressed per 10 m target cell. This supports consistent stacking but does not create census-scale 10 m truth.

### Global Pasture Watch short vegetation height

The 30 m annual short-vegetation product represents median vegetation height and was designed primarily for open ecosystems. Forest values must not be interpreted as top-of-canopy height.

### Sparse GEDI reference bands

GEDI RH98 composites remain sparse. Median, p90, observation count, and 1 km support bands may be entirely NoData on some tiles. They are references and QA layers, not wall-to-wall predictions.

### Geofabrik and OSM

Geofabrik mode improves nationwide reproducibility and avoids excessive public Overpass use. OSM road completeness, width, lanes, bridge, tunnel, one-way, and layer tags remain contributor-dependent. Width is estimated from lanes or road class when explicit width is absent.

### Building polygons

Selected-tile building polygons come from Open Buildings and are not cadastral boundaries. Polygon enrichment uses representative-point or centroid raster sampling and should not be interpreted as full polygon zonal statistics.
