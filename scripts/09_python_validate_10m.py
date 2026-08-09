#!/usr/bin/env python3
"""Validate RF GeoTIFFs against the project-wide 10 m grid contract."""

from __future__ import annotations

import argparse
import csv
import json
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import rasterio

TARGET_RESOLUTION_M = 10.0
TILE_SIZE_M = 10000.0
ALLOWED_EPSG = {32645, 32646}
TILE_ID_RE = re.compile(r"Z(?P<zone>45|46)_E(?P<e>\d+)_N(?P<n>\d+)", re.IGNORECASE)
EXPECTED_PRODUCT_BANDS = [
    ("seasonal_continuous", 68),
    ("seasonal_classes", 9),
    ("clutter_continuous", 22),
    ("clutter_classes", 10),
    ("building_masks", 3),
    ("building_core", 8),
    ("building_morph", 21),
    ("morphology_base", 24),
    ("canopy_continuous", 8),
    ("canopy_classes", 2),
    ("road_aux_10m", 7),
    ("roads_10m", 5),
    ("aux_vegetation_10m", 9),
    ("aux_hydrology_continuous_10m", 11),
    ("aux_hydrology_classes_10m", 2),
    ("aux_settlement_continuous_10m", 8),
    ("aux_settlement_classes_10m", 1),
    ("morphology_10m", 17),
    ("rf_extended_master_10m", 221),
    ("rf_master_10m", 183),
    ("terrain_10m", 10),
]

# These directional/conditional bands are legitimately empty on some tiles
# (for example, no roads, no building edges, or completely flat terrain).
OPTIONAL_EMPTY_BAND_SUFFIXES = {
    "road_width_dm",
    "road_width_m",
    "road_orientation_ddeg",
    "road_orientation_deg",
    "building_orientation_ddeg",
    "building_orientation_deg",
    "building_orientation_cos2_x10000",
    "building_orientation_cos2",
    "building_orientation_sin2_x10000",
    "building_orientation_sin2",
    "aspect_ddeg_src30m",
    "aspect_deg_src30m",
    "road_layer",
    "gedi_rh98_median_m_2022",
    "gedi_rh98_p90_m_2022",
    "gedi_valid_observation_count_2022",
    "gedi_valid_count_1km_2022",
}


def optional_empty_band(name: str) -> bool:
    return any(
        name == suffix or name.endswith("__" + suffix)
        for suffix in OPTIONAL_EMPTY_BAND_SUFFIXES
    )

EXPECTED_NODATA = {
    "uint8": 255.0,
    "uint16": 65535.0,
    "int16": -32768.0,
    "float32": -9999.0,
    "float64": -9999.0,
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("paths", nargs="+", type=Path)
    parser.add_argument("--json-report", type=Path)
    parser.add_argument("--csv-report", type=Path)
    parser.add_argument("--strict-tile-size", action="store_true")
    parser.add_argument(
        "--deep",
        action="store_true",
        help="Read raster masks to detect all-NoData files. Slower for nationwide runs.",
    )
    return parser.parse_args()


def discover(paths: List[Path]) -> List[Path]:
    files: List[Path] = []
    for path in paths:
        if path.is_file() and path.suffix.lower() in {".tif", ".tiff"}:
            files.append(path)
        elif path.is_dir():
            files.extend(
                candidate
                for candidate in path.rglob("*")
                if candidate.is_file() and candidate.suffix.lower() in {".tif", ".tiff"}
            )
    return sorted(set(files))


def close(a: float, b: float, tolerance: float = 0.01) -> bool:
    return bool(np.isclose(a, b, atol=tolerance, rtol=0.0))


def is_multiple(value: float, step: float, tolerance: float = 0.01) -> bool:
    return close(value / step, round(value / step), tolerance / step)


def expected_bounds_from_name(path: Path) -> Optional[Tuple[int, int, float, float, float, float]]:
    match = TILE_ID_RE.search(path.stem)
    if not match:
        return None
    zone = int(match.group("zone"))
    e_index = int(match.group("e"))
    n_index = int(match.group("n"))
    minx = e_index * TILE_SIZE_M
    miny = n_index * TILE_SIZE_M
    return 32600 + zone, e_index, minx, miny, minx + TILE_SIZE_M, miny + TILE_SIZE_M


def validate(path: Path, strict_tile_size: bool, deep: bool) -> Dict[str, object]:
    errors: List[str] = []
    warnings: List[str] = []
    result: Dict[str, object] = {"path": str(path)}
    try:
        with rasterio.open(path) as dataset:
            xres, yres = dataset.res
            epsg = dataset.crs.to_epsg() if dataset.crs else None
            transform = dataset.transform
            descriptions = [description or "" for description in dataset.descriptions]
            duplicate_descriptions = sorted(
                {name for name in descriptions if name and descriptions.count(name) > 1}
            )
            dtypes = list(dataset.dtypes)
            result.update(
                {
                    "width": dataset.width,
                    "height": dataset.height,
                    "bands": dataset.count,
                    "dtype": ",".join(dtypes),
                    "nodata": dataset.nodata,
                    "epsg": epsg,
                    "x_resolution": xres,
                    "y_resolution": yres,
                    "origin_x": transform.c,
                    "origin_y": transform.f,
                    "bounds": list(dataset.bounds),
                    "descriptions_complete": all(descriptions),
                }
            )

            lower_name = path.stem.lower()
            for token, expected_count in EXPECTED_PRODUCT_BANDS:
                if token in lower_name:
                    if dataset.count != expected_count:
                        errors.append(
                            f"recognized product {token} has {dataset.count} bands; "
                            f"expected {expected_count}"
                        )
                    break

            if not close(abs(xres), TARGET_RESOLUTION_M):
                errors.append(f"x resolution {xres} is not 10 m")
            if not close(abs(yres), TARGET_RESOLUTION_M):
                errors.append(f"y resolution {yres} is not 10 m")
            if not close(transform.a, TARGET_RESOLUTION_M):
                errors.append(f"affine x scale {transform.a} is not +10")
            if not close(transform.e, -TARGET_RESOLUTION_M):
                errors.append(f"affine y scale {transform.e} is not -10")
            if not close(transform.b, 0.0) or not close(transform.d, 0.0):
                errors.append("rotated/sheared affine transform is not allowed")
            if not is_multiple(transform.c, TARGET_RESOLUTION_M):
                errors.append(f"x origin {transform.c} is not aligned to the global 10 m grid")
            if not is_multiple(transform.f, TARGET_RESOLUTION_M):
                errors.append(f"y origin {transform.f} is not aligned to the global 10 m grid")

            if dataset.crs is None or not dataset.crs.is_projected:
                errors.append("CRS is missing or geographic")
            elif epsg not in ALLOWED_EPSG:
                errors.append(f"CRS EPSG:{epsg} is outside the project contract")

            if strict_tile_size and (dataset.width != 1000 or dataset.height != 1000):
                errors.append(
                    f"dimensions {dataset.width}x{dataset.height} do not match a 10 km tile at 10 m"
                )

            named_contract = expected_bounds_from_name(path)
            if named_contract is not None:
                expected_epsg, _, minx, miny, maxx, maxy = named_contract
                if epsg is not None and epsg != expected_epsg:
                    errors.append(
                        f"filename tile zone expects EPSG:{expected_epsg}, raster uses EPSG:{epsg}"
                    )
                expected = (minx, miny, maxx, maxy)
                actual = tuple(dataset.bounds)
                if strict_tile_size and not all(close(a, b) for a, b in zip(actual, expected)):
                    errors.append(
                        "raster bounds do not match the 10 km tile encoded in the filename: "
                        f"actual={actual}, expected={expected}"
                    )

            if duplicate_descriptions:
                errors.append(
                    "duplicate band descriptions: " + ", ".join(duplicate_descriptions)
                )
            if not all(descriptions):
                message = "one or more bands lack descriptions"
                (errors if strict_tile_size else warnings).append(message)

            if dataset.nodata is None:
                message = "NoData is not defined"
                (errors if strict_tile_size else warnings).append(message)
            else:
                unique_dtypes = set(dtypes)
                if len(unique_dtypes) == 1:
                    dtype = next(iter(unique_dtypes))
                    expected_nodata = EXPECTED_NODATA.get(dtype)
                    if expected_nodata is not None and not close(
                        float(dataset.nodata), expected_nodata, tolerance=1e-6
                    ):
                        message = (
                            f"NoData {dataset.nodata} differs from project default "
                            f"{expected_nodata} for {dtype}"
                        )
                        (errors if strict_tile_size else warnings).append(message)

            block_shapes = dataset.block_shapes
            if not all(
                shape[0] <= 512 and shape[1] <= 512 and shape[0] > 1 and shape[1] > 1
                for shape in block_shapes
            ):
                warnings.append("raster is not efficiently tiled")

            if deep:
                mask = dataset.dataset_mask()
                valid_fraction = float(np.count_nonzero(mask) / mask.size)
                result["valid_fraction"] = valid_fraction
                band_valid_fractions = []
                empty_bands = []
                for band_index in range(1, dataset.count + 1):
                    band_mask = dataset.read_masks(band_index)
                    fraction = float(np.count_nonzero(band_mask) / band_mask.size)
                    band_valid_fractions.append(fraction)
                    if fraction == 0.0:
                        empty_bands.append(
                            descriptions[band_index - 1] or f"band_{band_index}"
                        )
                result["band_valid_fractions"] = band_valid_fractions
                result["empty_bands"] = empty_bands
                if valid_fraction == 0.0:
                    errors.append("raster contains no valid pixels")
                elif valid_fraction < 0.001:
                    warnings.append(f"very low valid-pixel fraction: {valid_fraction:.6f}")
                if empty_bands:
                    allowed_empty = [name for name in empty_bands if optional_empty_band(name)]
                    required_empty = [name for name in empty_bands if not optional_empty_band(name)]
                    if allowed_empty:
                        warnings.append(
                            "conditionally undefined all-NoData bands: "
                            + ", ".join(allowed_empty)
                        )
                    if required_empty:
                        errors.append("all-NoData required bands: " + ", ".join(required_empty))
    except Exception as error:
        errors.append(f"could not open raster: {error}")

    result["status"] = "PASS" if not errors else "FAIL"
    result["errors"] = errors
    result["warnings"] = warnings
    return result


def main() -> None:
    args = parse_args()
    files = discover(args.paths)
    if not files:
        raise SystemExit("No GeoTIFF files found")
    records = [validate(path, args.strict_tile_size, args.deep) for path in files]
    failed = [record for record in records if record["status"] == "FAIL"]

    json_path = args.json_report or Path("validation_10m.json")
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(
        json.dumps(
            {
                "project": "Bangladesh_RF_v4",
                "target_resolution_m": TARGET_RESOLUTION_M,
                "file_count": len(records),
                "failed_count": len(failed),
                "records": records,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    csv_path = args.csv_report or json_path.with_suffix(".csv")
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "path",
        "status",
        "width",
        "height",
        "bands",
        "dtype",
        "nodata",
        "epsg",
        "x_resolution",
        "y_resolution",
        "origin_x",
        "origin_y",
        "descriptions_complete",
        "valid_fraction",
        "errors",
        "warnings",
    ]
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for record in records:
            row = {field: record.get(field) for field in fieldnames}
            row["errors"] = " | ".join(record.get("errors", []))
            row["warnings"] = " | ".join(record.get("warnings", []))
            writer.writerow(row)

    print(f"Validated {len(records)} file(s): {len(failed)} failed")
    print(f"JSON report: {json_path}")
    print(f"CSV report: {csv_path}")
    if failed:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
