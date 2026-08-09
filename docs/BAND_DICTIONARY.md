# Band dictionary and scaling

All rasters use 10 m output pixel spacing. Integer exports use suffixes to preserve compact storage.

## Scaling rules

| Suffix | Stored value | Physical value |
|---|---:|---:|
| `_x10000` | physical × 10000 | stored ÷ 10000 |
| `_x5000` | physical × 5000 | stored ÷ 5000 |
| `_x1000` | physical × 1000 | stored ÷ 1000 |
| `_x100` | physical × 100 | stored ÷ 100 |
| `_x10` | physical × 10 | stored ÷ 10 |
| `_dm` | decimetres | stored ÷ 10 m |
| `_cm` | centimetres | stored ÷ 100 m |
| `_cdeg` | centidegrees | stored ÷ 100° |
| `_ddeg` | deci-degrees | stored ÷ 10° |

NoData values: UInt8 = 255; UInt16 = 65535; Int16 = −32768; Float32 master stack = −9999.

## `building_masks_10m`

- `bldg_mask_conf070`: any ≥0.70 confidence footprint in the cell
- `bldg_mask_conf075`: any ≥0.75 confidence footprint in the cell
- `bldg_height_valid_2023`: valid temporal height support in the cell

## `building_core_10m`

- `bldg_coverage_cell_10m_x10000`
- `bldg_presence_mean_2023_x10000`
- `bldg_presence_max_2023_x10000`
- `bldg_fractional_count_2023_x100`
- `bldg_height_mean_cell_dm_2023`
- `bldg_height_max_cell_dm_2023`
- `bldg_height_x_coverage_cell_dm_2023`
- `bldg_centroid_count_cell_10m`

## `building_morph_10m`

For each radius 20, 50, 100 and 250 m:

- `bldg_coverage_RADIUSm_x10000`
- `bldg_count_RADIUSm`
- `bldg_density_per_ha_RADIUSm_x10`
- `temporal_bldg_count_RADIUSm_x10`

Additional 50 m metrics:

- `bldg_height_mean_50m_dm`
- `bldg_height_p90_50m_dm`
- `bldg_height_std_50m_dm`
- `bldg_volume_proxy_50m_x10`
- `urban_canyon_proxy_50m_x10`

## `clutter_classes_10m`

- `dw_label_2023`, `dw_label_2025`
- `rf_clutter_class`
- `worldcover_built_2021`
- `ghsl_built_characteristics_2018`
- `ghsl_road_surface_fallback_2018`
- `ghsl_nonresidential_2018`
- `surface_water_occurrence_pct`
- `surface_water_seasonality_months`
- `new_built_candidate_2025_vs_2023`

## `clutter_continuous_10m`

- Dynamic World probabilities: water, trees, grass, flooded vegetation, crops, shrub, built and bare
- Sentinel-2: `s2_ndvi`, `s2_ndbi`, `s2_ndmi`, `s2_mndwi`, `s2_bsi`, `s2_evi`
- Sentinel-1: `s1_vv_db`, `s1_vh_db`, `s1_vv_minus_vh_db`, `s1_rvi`, `s1_vh_vv_ratio`
- `ghsl_built_surface_m2_2018_x100` — square metres of built surface per aligned 10 m cell, aggregated through built fraction to conserve area
- `distance_to_water_m`

The year is embedded in applicable names.

## `terrain_10m`

All terrain names retain `src30m` because the source is the 30 m Copernicus DSM.

- `copernicus_dsm_m_src30m`
- `slope_cdeg_src30m`
- `aspect_ddeg_src30m`
- `terrain_northness_src30m_x10000`
- `terrain_eastness_src30m_x10000`
- `hillshade_src30m`
- `terrain_mean_elev_250m_m_src30m`
- `terrain_tpi_250m_m_src30m`
- `terrain_roughness_std_250m_dm_src30m`
- `terrain_relief_250m_dm_src30m`

## `seasonal_10m`

Each season uses `dry`, `premonsoon`, `monsoon` or `postmonsoon`, followed by the year.

Continuous per-season bands:

- `ndvi`, `ndbi`, `ndmi`, `mndwi`, `bsi`, `evi`
- `vv_db`, `vh_db`, `vv_minus_vh_db`, `rvi`, `vh_vv_ratio`
- Dynamic World water, trees, flooded vegetation, crops and built probabilities

Class bands:

- `seasonal_water_SEASON_YEAR`
- `seasonal_flooded_vegetation_SEASON_YEAR`
- `monsoon_water_expansion_YEAR`

Amplitude bands:

- `ndvi_monsoon_minus_dry_YEAR_x10000`
- `ndmi_monsoon_minus_dry_YEAR_x10000`
- `mndwi_monsoon_minus_dry_YEAR_x10000`
- `dw_water_monsoon_minus_dry_YEAR_x10000`

## `morphology_base_10m`

- building coverage, height, outside distance and inside-building distance
- per-metre building gradients in UTM east/north coordinates, edge magnitude and edge-tangent orientation components
- edge density and local building variability
- tree, vegetation and wet probabilities
- vegetation edge magnitude and clutter heterogeneity
- GHSL road fallback distance
- terrain slope and roughness
- RF obstruction, openness and canyon-directional proxies

## `canopy_10m`

Continuous:

- `canopy_height_pred_dm`
- `canopy_height_mean_50m_dm`
- `canopy_height_mean_100m_dm`
- `canopy_height_std_50m_dm`
- `tree_probability_x10000`
- `vegetation_probability_x10000`
- `canopy_obstruction_proxy_x10000`
- `vegetation_indicator_x10000`

Classes:

- `canopy_presence`
- `tree_dominant`

## OSM road raster

- `road_mask`
- `road_class`: 1 minor/non-motor, 2 service, 3 local, 4 tertiary, 5 secondary, 6 primary, 7 trunk, 8 motorway
- `road_width_dm`
- `road_orientation_ddeg`: axial road-tangent orientation from 0° to <180°, measured clockwise from UTM north; NoData off-road
- `road_distance_m`

## Python morphology raster

The 17-band raster combines the building core, halo-aware GEE morphology inputs, OSM roads and canopy products:

- `building_distance_m`
- `building_inside_distance_m`
- `street_width_proxy_m`
- `building_edge_strength_x10000`
- `building_edge_density_50m_x10000`
- `building_orientation_ddeg`: axial building-edge tangent orientation measured clockwise from UTM north; NoData where no meaningful edge exists
- `local_building_coverage_50m_x10000`
- `local_building_coverage_100m_x10000`
- `local_building_height_mean_50m_dm`
- `local_building_height_std_50m_dm`
- `urban_canyon_aspect_ratio_x1000`
- `urban_enclosure_proxy_x10000`
- `road_proximity_proxy_x10000`
- `road_width_dm`
- `road_orientation_ddeg`
- `combined_obstruction_proxy_x10000`
- `combined_openness_proxy_x10000`

When `--building-morph` is supplied, local building coverage and height statistics come from the halo-aware GEE product. When omitted, the Python script uses tile-local NoData-aware fallbacks.

## Final master stack

The master builder combines the 12 final rasters and decodes recognized unit/scale tokens into Float32 physical values. The morphology-base raster is an intermediate and is not included. Input rasters are sorted by a fixed product order so every tile has the same band order. Duplicate physical band names receive stable product namespaces, such as `building_core__` or `morphology__`; tile IDs and caller input order never enter the output schema.

---

# Restored optional products added in v4.11.0

These products are not part of the unchanged 183-band core master. A complete extended master contains 221 decoded Float32 bands.

## `aux_vegetation_10m` — 9 Float32 bands

All values are stored in physical units or probabilities from 0 to 1.

1. `short_vegetation_height_m_2023`
2. `gedi_rh98_median_m_2022`
3. `gedi_rh98_p90_m_2022`
4. `gedi_valid_observation_count_2022`
5. `gedi_valid_count_1km_2022`
6. `annual_tree_probability_2023`
7. `annual_grass_probability_2023`
8. `annual_crop_probability_2023`
9. `annual_shrub_probability_2023`

GEDI bands are sparse reference layers and may be all-NoData on some tiles.

## `aux_hydrology_continuous_10m` — 11 Float32 bands

1. `merit_elevation_m`
2. `merit_hnd_m`
3. `merit_upstream_area_km2`
4. `merit_log10_upstream_area_plus1`
5. `merit_river_width_m`
6. `distance_to_persistent_water_m`
7. `surface_water_occurrence_pct`
8. `surface_water_seasonality_months`
9. `mean_slope_90m_deg`
10. `terrain_relief_1km_m`
11. `flood_susceptibility_proxy_0_100`

## `aux_hydrology_classes_10m` — 2 Int16 bands

1. `merit_permanent_water_code`
2. `merit_flow_direction_code`

MERIT flow direction retains its source codes, including `-1` for inland depression and `0` for river mouth.

## `aux_settlement_continuous_10m` — 8 Float32 bands

1. `ghsl_avg_building_height_m_2018`
2. `ghsl_building_volume_total_m3_per_10m_cell_2020`
3. `ghsl_building_volume_nres_m3_per_10m_cell_2020`
4. `ghsl_population_count_per_10m_cell_2020`
5. `ghsl_built_surface_m2_per_10m_cell_2020`
6. `ghsl_built_surface_nres_m2_per_10m_cell_2020`
7. `ghsl_nonresidential_volume_fraction_2020`
8. `ghsl_built_surface_fraction_2020`

The per-cell totals are contextual downscaling of 100 m GHSL totals using source-cell density and 10 m target-cell area. They are not observed 10 m census or volume measurements.

## `aux_settlement_classes_10m` — 1 Int16 band

1. `ghsl_degree_urbanization_code_2020`

The native source is a 1 km classification aligned by nearest-neighbour resampling.

## OSM road auxiliary raster — 7 Int16 bands

1. `road_centerline_mask`
2. `road_centerline_distance_m`
3. `road_edge_distance_m`
4. `road_bridge_mask`
5. `road_tunnel_mask`
6. `road_oneway_mask`
7. `road_layer`

`road_layer` is NoData away from road surfaces. Other masks are 0 or 1 across valid tile pixels.

## Complete extended master — 221 Float32 bands

The extended master is assembled in this fixed order:

1. Existing 183-band core master.
2. 9 auxiliary vegetation bands.
3. 11 auxiliary hydrology continuous bands.
4. 2 auxiliary hydrology class bands.
5. 8 auxiliary settlement continuous bands.
6. 1 auxiliary settlement class band.
7. 7 OSM road auxiliary bands.

The extended builder preserves the core band order and applies stable namespaces only when duplicate descriptions occur.
