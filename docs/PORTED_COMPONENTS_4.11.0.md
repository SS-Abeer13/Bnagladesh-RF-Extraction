# Ported legacy components — v4.11.0

This document records the useful components restored from the earlier mixed-resolution Bangladesh RF workflow and how they were adapted to the exact-grid 10 m architecture.

## Compatibility policy

The existing 183-band core master is unchanged. Restored products are optional auxiliary layers. A complete auxiliary set can be combined with the core master to create a deterministic 221-band extended master.

## Restored GEE context layers

### Vegetation reference

- Global Pasture Watch short-vegetation height.
- Sparse GEDI RH98 median and p90.
- GEDI observation and support counts.
- Annual Dynamic World tree, grass, crop and shrub probabilities.

The outputs are aligned to the exact 10 m tile grid. Sparse GEDI reference bands remain NoData where no valid observations exist.

### Hydrology context

- MERIT elevation and HAND/HND.
- Upstream drainage area and logarithmic upstream area.
- River width.
- Permanent-water and flow-direction codes.
- Persistent-water distance.
- Water occurrence and seasonality.
- Local slope, 1 km relief and a descriptive flood-susceptibility proxy.

These layers retain their source-scale meaning. Reprojection to 10 m provides alignment, not additional physical detail.

### Settlement context

- GHSL average building height.
- Total and non-residential building volume.
- Population.
- Total and non-residential built surface.
- Non-residential volume fraction.
- Built-surface fraction.
- Degree of urbanization.

Extensive quantities are converted through area- or population-density representations before overlap-weighted aggregation to conserve totals as closely as possible during reprojection.

## Restored road components

The five-band core road raster remains unchanged. A separate seven-band auxiliary road raster restores:

1. road centerline mask;
2. centerline distance;
3. road-edge distance;
4. bridge mask;
5. tunnel mask;
6. one-way mask;
7. OSM layer value.

The road script supports:

- Overpass mode for diagnostic tiles;
- cached Geofabrik GeoPackage mode for nationwide processing;
- exact tile-bound verification;
- shared 10 m affine alignment;
- empty-road handling;
- optional core and auxiliary raster generation in one run.

## Restored building-vector workflow

Selected tiles can export Open Buildings polygons and enrich them locally with:

- area and perimeter;
- compactness and convexity;
- long and short sides;
- elongation;
- axial orientation;
- hole count;
- sampled road, morphology and environmental context;
- building-road orientation difference.

This workflow is optional because nationwide polygon export and enrichment can be extremely large.

## Extended master contract

A complete extended master contains:

| Component | Bands |
|---|---:|
| Existing core master | 183 |
| Auxiliary vegetation | 9 |
| Auxiliary hydrology continuous | 11 |
| Auxiliary hydrology classes | 2 |
| Auxiliary settlement continuous | 8 |
| Auxiliary settlement classes | 1 |
| Auxiliary roads | 7 |
| **Complete extended master** | **221** |

The extended builder enforces exact grid equality, stable product ordering, deterministic namespaces, unique descriptions and the common core valid-data mask.

## Components intentionally not restored as core replacements

- The old 4 m and 30/90/100 m output grids were not restored as separate nationwide master grids.
- The earlier mixed-resolution master concept was not restored.
- Sparse reference layers are not treated as wall-to-wall observations.
- Polygon enrichment is not required for the raster-only core workflow.

This preserves the exact-grid architecture while retaining the useful environmental and vector context from the earlier package.
