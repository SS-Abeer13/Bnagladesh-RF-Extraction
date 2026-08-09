#!/usr/bin/env python3
"""Derive additional RF morphology metrics on the uniform 10 m tile grid."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Dict, Iterable, Optional, Tuple

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.warp import reproject
from scipy import ndimage

NODATA_I16 = -32768
TARGET_RESOLUTION_M = 10.0
MAX_DISTANCE_M = 5000.0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--building-core", required=True, type=Path)
    parser.add_argument("--morphology-base", required=True, type=Path)
    parser.add_argument(
        "--building-morph",
        type=Path,
        help="Optional halo-aware GEE building morphology raster. Recommended.",
    )
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--roads", type=Path)
    parser.add_argument("--canopy", type=Path)
    parser.add_argument("--manifest", type=Path)
    return parser.parse_args()


def band_map(dataset: rasterio.io.DatasetReader) -> Dict[str, int]:
    result: Dict[str, int] = {}
    for index, description in enumerate(dataset.descriptions, start=1):
        if description:
            if description in result:
                raise ValueError(f"Duplicate band description: {description}")
            result[description] = index
    return result


def find_band(mapping: Dict[str, int], candidates: Iterable[str]) -> Optional[int]:
    for name in candidates:
        if name in mapping:
            return mapping[name]
    return None


def assert_grid(dataset: rasterio.io.DatasetReader, label: str) -> None:
    xres, yres = dataset.res
    if not np.isclose(abs(xres), TARGET_RESOLUTION_M, atol=0.01):
        raise ValueError(f"{label}: x resolution is {xres}, expected 10 m")
    if not np.isclose(abs(yres), TARGET_RESOLUTION_M, atol=0.01):
        raise ValueError(f"{label}: y resolution is {yres}, expected 10 m")
    if dataset.crs is None or not dataset.crs.is_projected:
        raise ValueError(f"{label}: projected UTM CRS is required")


def assert_identical_grid(
    dataset: rasterio.io.DatasetReader,
    reference: rasterio.io.DatasetReader,
    label: str,
) -> None:
    assert_grid(dataset, label)
    if (
        dataset.crs != reference.crs
        or not np.allclose(
            tuple(dataset.transform), tuple(reference.transform), atol=1e-8, rtol=0.0
        )
        or dataset.width != reference.width
        or dataset.height != reference.height
    ):
        raise ValueError(f"{label} grid is not identical to the morphology-base grid")


def read_aligned(
    path: Path,
    reference: rasterio.io.DatasetReader,
    band_index: int,
    resampling: Resampling = Resampling.bilinear,
) -> Tuple[np.ndarray, Optional[float]]:
    with rasterio.open(path) as source:
        source_data = source.read(band_index)
        source_nodata = source.nodata
        if (
            source.crs == reference.crs
            and np.allclose(tuple(source.transform), tuple(reference.transform), atol=1e-8, rtol=0.0)
            and source.width == reference.width
            and source.height == reference.height
        ):
            return source_data.astype(np.float32), source_nodata

        destination = np.full(
            (reference.height, reference.width),
            np.nan,
            dtype=np.float32,
        )
        reproject(
            source=source_data,
            destination=destination,
            src_transform=source.transform,
            src_crs=source.crs,
            src_nodata=source_nodata,
            dst_transform=reference.transform,
            dst_crs=reference.crs,
            dst_nodata=np.nan,
            resampling=resampling,
        )
        return destination, np.nan


def valid_mask(data: np.ndarray, nodata: Optional[float]) -> np.ndarray:
    mask = np.isfinite(data)
    if nodata is not None and np.isfinite(nodata):
        mask &= data != nodata
    return mask


SCALE_TOKEN_FACTORS = [
    (re.compile(r"_x10000(?=$|_)"), 10000.0),
    (re.compile(r"_x5000(?=$|_)"), 5000.0),
    (re.compile(r"_x1000(?=$|_)"), 1000.0),
    (re.compile(r"_x100(?=$|_)"), 100.0),
    (re.compile(r"_x10(?=$|_)"), 10.0),
    (re.compile(r"_cdeg(?=$|_)"), 100.0),
    (re.compile(r"_ddeg(?=$|_)"), 10.0),
    (re.compile(r"_dm(?=$|_)"), 10.0),
    (re.compile(r"_cm(?=$|_)"), 100.0),
]


def decode_scaled(data: np.ndarray, description: str) -> np.ndarray:
    """Decode project scale tokens even when a year/source suffix follows them."""
    output = data.astype(np.float32)
    for pattern, factor in SCALE_TOKEN_FACTORS:
        if pattern.search(description):
            output /= factor
            break
    return output




def circular_kernel(radius_m: float) -> np.ndarray:
    """Return a binary cell-centre disk matching the GEE metre-radius kernels."""
    if radius_m <= 0:
        raise ValueError("radius_m must be positive")
    radius_pixels = int(np.ceil(radius_m / TARGET_RESOLUTION_M))
    offsets = np.arange(-radius_pixels, radius_pixels + 1, dtype=np.float32)
    yy, xx = np.meshgrid(offsets, offsets, indexing="ij")
    kernel = ((xx * TARGET_RESOLUTION_M) ** 2 + (yy * TARGET_RESOLUTION_M) ** 2) <= (
        radius_m**2 + 1e-6
    )
    return kernel.astype(np.float32)


def masked_circular_mean(
    data: np.ndarray, valid: np.ndarray, radius_m: float
) -> Tuple[np.ndarray, np.ndarray]:
    """Return a NoData-aware circular moving mean and valid-cell count."""
    kernel = circular_kernel(radius_m)
    numerator = ndimage.convolve(
        np.where(valid, data, 0.0).astype(np.float32),
        kernel,
        mode="constant",
        cval=0.0,
    )
    denominator = ndimage.convolve(
        valid.astype(np.float32), kernel, mode="constant", cval=0.0
    )
    mean = np.divide(
        numerator,
        denominator,
        out=np.zeros_like(numerator, dtype=np.float32),
        where=denominator > 0,
    )
    return mean.astype(np.float32), denominator.astype(np.float32)


def masked_circular_std(
    data: np.ndarray, valid: np.ndarray, radius_m: float
) -> np.ndarray:
    mean, support = masked_circular_mean(data, valid, radius_m)
    mean_sq, _ = masked_circular_mean(data * data, valid, radius_m)
    variance = np.maximum(mean_sq - mean * mean, 0.0)
    output = np.sqrt(variance).astype(np.float32)
    output[support <= 0] = 0.0
    return output

def scale_i16(data: np.ndarray, factor: float, mask: np.ndarray) -> np.ndarray:
    scaled = np.full(data.shape, NODATA_I16, dtype=np.int16)
    valid = mask & np.isfinite(data)
    clipped = np.clip(np.rint(data[valid] * factor), -32767, 32767)
    scaled[valid] = clipped.astype(np.int16)
    return scaled


def main() -> None:
    args = parse_args()
    output_path = args.output.expanduser().resolve()
    input_paths = [
        path.expanduser().resolve()
        for path in [
            args.building_core,
            args.morphology_base,
            args.building_morph,
            args.roads,
            args.canopy,
        ]
        if path is not None
    ]
    if len(set(input_paths)) != len(input_paths):
        raise ValueError("Duplicate input raster paths are not allowed")
    if output_path in input_paths:
        raise ValueError("Output raster must not overwrite an input raster")
    manifest_path = (args.manifest or args.output.with_suffix(".json")).expanduser().resolve()
    if manifest_path == output_path or manifest_path in input_paths:
        raise ValueError("Manifest path must differ from all raster input/output paths")
    args.output.parent.mkdir(parents=True, exist_ok=True)

    with rasterio.open(args.building_core) as building_ds, rasterio.open(
        args.morphology_base
    ) as base_ds:
        assert_grid(building_ds, "building-core")
        assert_grid(base_ds, "morphology-base")
        if (
            building_ds.crs != base_ds.crs
            or not np.allclose(
                tuple(building_ds.transform), tuple(base_ds.transform), atol=1e-8, rtol=0.0
            )
            or building_ds.shape != base_ds.shape
        ):
            raise ValueError("building-core and morphology-base grids are not identical")

        building_bands = band_map(building_ds)
        base_bands = band_map(base_ds)

        coverage_index = find_band(
            building_bands,
            [
                "bldg_coverage_cell_10m_x10000",
                "bldg_coverage_10m_x10000",
                "bldg_temporal_coverage_10m_x10000",
                "bldg_coverage_cell_x10000",
            ],
        )
        height_index = find_band(
            building_bands,
            [
                "bldg_height_mean_cell_dm_2023",
                "bldg_height_mean_10m_dm",
                "bldg_height_mean_cell_dm",
                "bldg_height_10m_dm",
            ],
        )
        if coverage_index is None:
            raise KeyError(
                "No building-coverage band found. Available bands: "
                + ", ".join(building_bands)
            )

        coverage_name = building_ds.descriptions[coverage_index - 1] or "coverage"
        coverage_raw = building_ds.read(coverage_index).astype(np.float32)
        coverage_valid = valid_mask(coverage_raw, building_ds.nodata)
        coverage = decode_scaled(coverage_raw, coverage_name)
        coverage = np.clip(coverage, 0.0, 1.0)
        coverage[~coverage_valid] = 0.0

        if height_index is not None:
            height_name = building_ds.descriptions[height_index - 1] or "height"
            height_raw = building_ds.read(height_index).astype(np.float32)
            height_valid = valid_mask(height_raw, building_ds.nodata)
            height = decode_scaled(height_raw, height_name)
            height[~height_valid] = 0.0
        else:
            height_valid = coverage_valid.copy()
            height = np.zeros_like(coverage, dtype=np.float32)

        # Coverage defines the valid Bangladesh tile footprint. Missing height values
        # must not invalidate distance, edge, road, or coverage metrics.
        common_valid = coverage_valid.copy()
        building_mask = (coverage >= 0.05) & common_valid
        if np.any(building_mask):
            local_free_space_distance_m = ndimage.distance_transform_edt(
                ~building_mask, sampling=TARGET_RESOLUTION_M
            ).astype(np.float32)
            local_free_space_distance_m = np.minimum(
                local_free_space_distance_m, MAX_DISTANCE_M
            )
        else:
            local_free_space_distance_m = np.full_like(
                coverage, MAX_DISTANCE_M, dtype=np.float32
            )
        free_space_distance_m = local_free_space_distance_m

        if np.any(common_valid & ~building_mask):
            # EDT measures distance to zero-valued cells. Mark pixels outside the
            # valid Bangladesh footprint as foreground so coast/tile-mask NoData
            # cannot masquerade as nearby open space inside a building.
            inside_source = building_mask | ~common_valid
            inside_distance_m = ndimage.distance_transform_edt(
                inside_source, sampling=TARGET_RESOLUTION_M
            ).astype(np.float32)
            inside_distance_m = np.minimum(inside_distance_m, MAX_DISTANCE_M)
        else:
            inside_distance_m = np.full_like(
                coverage, MAX_DISTANCE_M, dtype=np.float32
            )
        inside_distance_m[~building_mask] = 0.0

        gradient_row, gradient_x = np.gradient(
            coverage, TARGET_RESOLUTION_M, TARGET_RESOLUTION_M
        )
        # Raster rows increase southward while UTM northing increases northward.
        # Reverse the row derivative so gradient_y uses the projected CRS axis.
        gradient_y = -gradient_row
        gradient_valid = ndimage.minimum_filter(
            common_valid.astype(np.uint8), size=3, mode="constant", cval=0
        ).astype(bool)
        edge_strength = np.hypot(gradient_x, gradient_y).astype(np.float32)
        edge_strength[~gradient_valid] = np.nan
        # A scalar-field gradient is normal to its boundary. Rotate by 90°
        # so this band describes the building-edge tangent, matching road
        # orientation and the intended urban-canyon axis convention.
        orientation_rad = np.arctan2(gradient_y, gradient_x) + (np.pi / 2.0)
        orientation_deg = np.mod(np.degrees(orientation_rad), 180.0).astype(np.float32)
        orientation_deg[~gradient_valid] = np.nan

        local_coverage_50m, _ = masked_circular_mean(
            coverage, common_valid, radius_m=50.0
        )
        local_coverage_100m, _ = masked_circular_mean(
            coverage, common_valid, radius_m=100.0
        )
        height_support = common_valid & height_valid & building_mask & (height > 0)
        local_height_50m, _ = masked_circular_mean(
            height, height_support, radius_m=50.0
        )
        local_height_std_50m = masked_circular_std(
            height, height_support, radius_m=50.0
        )
        edge_binary = np.isfinite(edge_strength) & (edge_strength > 0.015)
        edge_density_50m, _ = masked_circular_mean(
            edge_binary.astype(np.float32), gradient_valid, radius_m=50.0
        )

        base_arrays: Dict[str, np.ndarray] = {}
        for name_candidates, output_name in [
            (["rf_obstruction_proxy_x10000", "rf_obstruction_proxy_0_1_x10000"], "gee_obstruction"),
            (["rf_openness_proxy_x10000", "rf_openness_proxy_0_1_x10000"], "gee_openness"),
            (["tree_probability_x10000"], "tree_probability"),
            (["vegetation_probability_x10000"], "vegetation_probability"),
            (["wet_probability_x10000"], "wet_probability"),
            (["terrain_slope_cdeg_src30m", "terrain_slope_deg_src30m_x100"], "terrain_slope"),
            (["building_distance_m"], "building_distance"),
            (["building_inside_distance_m"], "building_inside_distance"),
            (["building_edge_magnitude_x10000"], "building_edge_strength"),
            (["building_edge_density_50m_x10000"], "building_edge_density"),
            (["building_orientation_cos2_x10000"], "building_orientation_cos2"),
            (["building_orientation_sin2_x10000"], "building_orientation_sin2"),
        ]:
            idx = find_band(base_bands, name_candidates)
            if idx is not None:
                raw = base_ds.read(idx).astype(np.float32)
                valid = valid_mask(raw, base_ds.nodata)
                decoded = decode_scaled(raw, base_ds.descriptions[idx - 1] or "")
                decoded[~valid] = np.nan
                base_arrays[output_name] = decoded

        # Prefer halo-aware GEE edge and orientation products. The local
        # calculations remain a fallback for older packages.
        gee_edge_strength = base_arrays.get("building_edge_strength")
        if gee_edge_strength is not None:
            use = common_valid & np.isfinite(gee_edge_strength)
            edge_strength = np.where(use, gee_edge_strength, edge_strength).astype(np.float32)
        gee_edge_density = base_arrays.get("building_edge_density")
        if gee_edge_density is not None:
            use = common_valid & np.isfinite(gee_edge_density)
            edge_density_50m = np.where(use, gee_edge_density, edge_density_50m).astype(np.float32)
        orientation_cos2 = base_arrays.get("building_orientation_cos2")
        orientation_sin2 = base_arrays.get("building_orientation_sin2")
        if orientation_cos2 is not None and orientation_sin2 is not None:
            use = common_valid & np.isfinite(orientation_cos2) & np.isfinite(orientation_sin2)
            gee_orientation_deg = np.mod(
                np.degrees(0.5 * np.arctan2(orientation_sin2, orientation_cos2)),
                180.0,
            ).astype(np.float32)
            orientation_deg = np.where(use, gee_orientation_deg, orientation_deg).astype(np.float32)

        # Use the GEE building-morph raster for local-window products because it
        # was calculated with a processing halo. Tile-only Python windows are
        # retained as a fallback for backward compatibility.
        if args.building_morph:
            with rasterio.open(args.building_morph) as morph_ds:
                assert_grid(morph_ds, "building-morph")
                if (
                    morph_ds.crs != base_ds.crs
                    or not np.allclose(
                        tuple(morph_ds.transform), tuple(base_ds.transform), atol=1e-8, rtol=0.0
                    )
                    or morph_ds.shape != base_ds.shape
                ):
                    raise ValueError("building-morph and morphology-base grids are not identical")
                morph_bands = band_map(morph_ds)
                overrides = [
                    (["bldg_coverage_50m_x10000"], "coverage50"),
                    (["bldg_coverage_100m_x10000"], "coverage100"),
                    (["bldg_height_mean_50m_dm"], "height50"),
                    (["bldg_height_std_50m_dm"], "heightstd50"),
                ]
                for candidates, target in overrides:
                    idx = find_band(morph_bands, candidates)
                    if idx is None:
                        continue
                    raw = morph_ds.read(idx).astype(np.float32)
                    valid = valid_mask(raw, morph_ds.nodata) & common_valid
                    decoded = decode_scaled(raw, morph_ds.descriptions[idx - 1] or "")
                    if target == "coverage50":
                        local_coverage_50m = np.where(valid, decoded, local_coverage_50m).astype(np.float32)
                    elif target == "coverage100":
                        local_coverage_100m = np.where(valid, decoded, local_coverage_100m).astype(np.float32)
                    elif target == "height50":
                        local_height_50m = np.where(valid, decoded, local_height_50m).astype(np.float32)
                    else:
                        local_height_std_50m = np.where(valid, decoded, local_height_std_50m).astype(np.float32)

        # Prefer the halo-aware Earth Engine distance layer. The local fallback
        # cannot see buildings in adjacent tiles and is therefore edge-biased.
        gee_building_distance = base_arrays.get("building_distance")
        if gee_building_distance is not None:
            use_gee_distance = common_valid & np.isfinite(gee_building_distance)
            free_space_distance_m = np.where(
                use_gee_distance,
                gee_building_distance,
                local_free_space_distance_m,
            ).astype(np.float32)

        # Prefer the halo-aware inside-building distance too. The tile-local
        # fallback truncates buildings that continue into adjacent tiles.
        gee_inside_distance = base_arrays.get("building_inside_distance")
        if gee_inside_distance is not None:
            use_gee_inside = common_valid & np.isfinite(gee_inside_distance)
            inside_distance_m = np.where(
                use_gee_inside, gee_inside_distance, inside_distance_m
            ).astype(np.float32)

        # Orientation is undefined where there is no meaningful building edge.
        # Do this after the GEE overrides so both GEE and local fallbacks use
        # the same per-metre threshold.
        meaningful_orientation = (
            common_valid & np.isfinite(edge_strength) & (edge_strength > 0.015)
        )
        orientation_deg[~meaningful_orientation] = np.nan

        # Recalculate distance-dependent morphology after selecting the
        # halo-aware distance source.
        street_width_proxy_m = np.clip(2.0 * free_space_distance_m, 0.0, 500.0)
        canyon_aspect_ratio = np.divide(
            local_height_50m,
            np.maximum(street_width_proxy_m, TARGET_RESOLUTION_M),
            out=np.zeros_like(local_height_50m),
            where=common_valid,
        )
        # Use fixed physical reference scales so values are comparable across
        # every tile. Per-tile percentile normalization creates seam artifacts.
        built_height_unit = np.clip(local_height_50m / 30.0, 0.0, 1.0).astype(
            np.float32
        )
        enclosure_proxy = np.clip(
            local_coverage_50m * built_height_unit,
            0.0,
            1.0,
        )

        road_distance = np.full_like(coverage, np.nan, dtype=np.float32)
        road_width = np.full_like(coverage, np.nan, dtype=np.float32)
        road_orientation = np.full_like(coverage, np.nan, dtype=np.float32)
        if args.roads:
            with rasterio.open(args.roads) as road_ds:
                assert_identical_grid(road_ds, base_ds, "roads")
                road_map = band_map(road_ds)
                road_pixels = np.zeros_like(common_valid, dtype=bool)
                mask_index = find_band(road_map, ["road_mask"])
                if mask_index is not None:
                    mask_data, mask_nodata = read_aligned(
                        args.roads, base_ds, mask_index, Resampling.nearest
                    )
                    road_pixels = valid_mask(mask_data, mask_nodata) & (mask_data > 0)

                for candidates, target, resampling in [
                    (["road_distance_m"], "distance", Resampling.bilinear),
                    (["road_width_dm"], "width", Resampling.bilinear),
                    (["road_orientation_ddeg"], "orientation", Resampling.nearest),
                ]:
                    index = find_band(road_map, candidates)
                    if index is not None:
                        data, nodata = read_aligned(args.roads, base_ds, index, resampling)
                        valid = valid_mask(data, nodata)
                        name = road_ds.descriptions[index - 1] or ""
                        data = decode_scaled(data, name)
                        if target in {"width", "orientation"}:
                            valid &= road_pixels
                        data[~valid] = np.nan
                        if target == "distance":
                            road_distance = data
                        elif target == "width":
                            road_width = data
                        else:
                            road_orientation = data

        canopy_height = np.zeros_like(coverage, dtype=np.float32)
        if args.canopy:
            with rasterio.open(args.canopy) as canopy_ds:
                assert_identical_grid(canopy_ds, base_ds, "canopy")
                canopy_map = band_map(canopy_ds)
                index = find_band(
                    canopy_map,
                    ["canopy_height_pred_m_x10", "canopy_height_pred_dm"],
                )
                if index is not None:
                    canopy_height, canopy_nodata = read_aligned(
                        args.canopy, base_ds, index, Resampling.bilinear
                    )
                    canopy_valid = valid_mask(canopy_height, canopy_nodata)
                    canopy_height = decode_scaled(
                        canopy_height, canopy_ds.descriptions[index - 1] or ""
                    )
                    canopy_height[~canopy_valid] = 0.0

        canopy_unit = np.clip(canopy_height / 30.0, 0.0, 1.0).astype(np.float32)
        road_proximity = np.where(
            np.isfinite(road_distance), np.exp(-road_distance / 50.0), 0.0
        ).astype(np.float32)
        vegetation = np.nan_to_num(
            base_arrays.get(
                "vegetation_probability", np.zeros_like(coverage, dtype=np.float32)
            ),
            nan=0.0,
        )
        wetness = np.nan_to_num(
            base_arrays.get(
                "wet_probability", np.zeros_like(coverage, dtype=np.float32)
            ),
            nan=0.0,
        )
        combined_obstruction = np.clip(
            0.45 * local_coverage_50m
            + 0.25 * built_height_unit
            + 0.20 * canopy_unit
            + 0.10 * vegetation,
            0.0,
            1.0,
        )
        combined_openness = np.clip(
            1.0 - combined_obstruction + 0.10 * wetness - 0.05 * road_proximity,
            0.0,
            1.0,
        )

        output_bands = [
            ("building_distance_m", free_space_distance_m, 1.0),
            ("building_inside_distance_m", inside_distance_m, 1.0),
            ("street_width_proxy_m", street_width_proxy_m, 1.0),
            ("building_edge_strength_x10000", edge_strength, 10000.0),
            ("building_edge_density_50m_x10000", edge_density_50m, 10000.0),
            ("building_orientation_ddeg", orientation_deg, 10.0),
            ("local_building_coverage_50m_x10000", local_coverage_50m, 10000.0),
            ("local_building_coverage_100m_x10000", local_coverage_100m, 10000.0),
            ("local_building_height_mean_50m_dm", local_height_50m, 10.0),
            ("local_building_height_std_50m_dm", local_height_std_50m, 10.0),
            ("urban_canyon_aspect_ratio_x1000", canyon_aspect_ratio, 1000.0),
            ("urban_enclosure_proxy_x10000", enclosure_proxy, 10000.0),
            ("road_proximity_proxy_x10000", road_proximity, 10000.0),
            ("road_width_dm", road_width, 10.0),
            ("road_orientation_ddeg", road_orientation, 10.0),
            ("combined_obstruction_proxy_x10000", combined_obstruction, 10000.0),
            ("combined_openness_proxy_x10000", combined_openness, 10000.0),
        ]

        profile = base_ds.profile.copy()
        profile.update(
            driver="GTiff",
            dtype="int16",
            count=len(output_bands),
            nodata=NODATA_I16,
            compress="DEFLATE",
            predictor=2,
            tiled=True,
            blockxsize=256,
            blockysize=256,
            BIGTIFF="IF_SAFER",
        )

        with rasterio.open(args.output, "w", **profile) as output:
            for index, (name, data, factor) in enumerate(output_bands, start=1):
                mask = common_valid & np.isfinite(data)
                output.write(scale_i16(data, factor, mask), index)
                output.set_band_description(index, name)
            output.update_tags(
                project="Bangladesh_RF_v4",
                output_resolution_m="10",
                processing="Python autonomous morphology",
            )

    manifest = {
        "output": str(args.output),
        "resolution_m": TARGET_RESOLUTION_M,
        "source_building_core": str(args.building_core),
        "source_morphology_base": str(args.morphology_base),
        "source_building_morph": str(args.building_morph) if args.building_morph else None,
        "source_roads": str(args.roads) if args.roads else None,
        "source_canopy": str(args.canopy) if args.canopy else None,
        "bands": [name for name, _, _ in output_bands],
    }
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Wrote {args.output}")
    print(f"Wrote {manifest_path}")


if __name__ == "__main__":
    main()
