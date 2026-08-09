#!/usr/bin/env python3
"""Enrich selected-tile building polygons with shape and raster context metrics."""

from __future__ import annotations

import argparse
import math
from pathlib import Path
from typing import Dict, Iterable, List, Tuple

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from shapely.geometry import Polygon
from shapely.geometry.base import BaseGeometry


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--buildings", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument(
        "--context-raster",
        action="append",
        type=Path,
        default=[],
        help="Repeat for road, morphology, canopy, hydrology, or settlement rasters.",
    )
    parser.add_argument(
        "--sample-method",
        choices=["centroid", "representative-point"],
        default="representative-point",
    )
    return parser.parse_args()


def iter_polygon_parts(geometry: BaseGeometry) -> Iterable[Polygon]:
    if geometry is None or geometry.is_empty:
        return
    if geometry.geom_type == "Polygon":
        yield geometry  # type: ignore[misc]
    elif geometry.geom_type == "MultiPolygon":
        yield from geometry.geoms  # type: ignore[union-attr]


def axial_angle_difference(a: float, b: float) -> float:
    difference = abs(a - b) % 180.0
    return min(difference, 180.0 - difference)


def minimum_rotated_axes(geometry: BaseGeometry) -> Tuple[float, float, float]:
    rectangle = geometry.minimum_rotated_rectangle
    if rectangle.is_empty or rectangle.geom_type != "Polygon":
        return math.nan, math.nan, math.nan
    coordinates = list(rectangle.exterior.coords)
    sides: List[Tuple[float, float]] = []
    for start, end in zip(coordinates[:-1], coordinates[1:]):
        dx = end[0] - start[0]
        dy = end[1] - start[1]
        length = math.hypot(dx, dy)
        if length > 0:
            sides.append((length, math.degrees(math.atan2(dy, dx)) % 180.0))
    if len(sides) < 2:
        return math.nan, math.nan, math.nan
    sides.sort(key=lambda item: item[0], reverse=True)
    long_length, long_orientation = sides[0]
    short_length = min(length for length, _ in sides)
    return float(long_length), float(short_length), float(long_orientation)


def geometry_metrics(geometry: BaseGeometry) -> Dict[str, float]:
    if geometry is None or geometry.is_empty:
        return {
            "shape_area_m2": math.nan,
            "shape_perimeter_m": math.nan,
            "shape_compactness_4piA_P2": math.nan,
            "shape_convexity_area_ratio": math.nan,
            "shape_long_side_m": math.nan,
            "shape_short_side_m": math.nan,
            "shape_elongation": math.nan,
            "shape_orientation_deg": math.nan,
            "shape_hole_count": math.nan,
        }
    area = float(geometry.area)
    perimeter = float(geometry.length)
    convex_area = float(geometry.convex_hull.area)
    long_side, short_side, orientation = minimum_rotated_axes(geometry)
    hole_count = sum(len(part.interiors) for part in iter_polygon_parts(geometry))
    return {
        "shape_area_m2": area,
        "shape_perimeter_m": perimeter,
        "shape_compactness_4piA_P2": (
            4.0 * math.pi * area / (perimeter * perimeter) if perimeter > 0 else math.nan
        ),
        "shape_convexity_area_ratio": area / convex_area if convex_area > 0 else math.nan,
        "shape_long_side_m": long_side,
        "shape_short_side_m": short_side,
        "shape_elongation": (
            long_side / short_side if np.isfinite(short_side) and short_side > 0 else math.nan
        ),
        "shape_orientation_deg": orientation,
        "shape_hole_count": float(hole_count),
    }


def unique_column(name: str, existing: set[str], prefix: str) -> str:
    candidate = name
    if candidate in existing:
        candidate = f"{prefix}__{name}"
    counter = 2
    while candidate in existing:
        candidate = f"{prefix}__{name}_{counter}"
        counter += 1
    existing.add(candidate)
    return candidate


def sample_raster(
    buildings: gpd.GeoDataFrame,
    raster_path: Path,
    sample_method: str,
    existing_columns: set[str],
) -> pd.DataFrame:
    with rasterio.open(raster_path) as dataset:
        if dataset.crs is None:
            raise ValueError(f"Raster CRS missing: {raster_path}")
        projected = buildings.to_crs(dataset.crs)
        points = (
            projected.geometry.centroid
            if sample_method == "centroid"
            else projected.geometry.representative_point()
        )
        coordinates = [(point.x, point.y) for point in points]
        values = np.asarray(list(dataset.sample(coordinates, masked=True)), dtype=np.float64)
        descriptions = [
            description or f"band_{index}"
            for index, description in enumerate(dataset.descriptions, start=1)
        ]
        nodata = dataset.nodata
        if nodata is not None and np.isfinite(nodata):
            values[values == nodata] = np.nan
        prefix = raster_path.stem
        columns: Dict[str, np.ndarray] = {}
        for band_index, description in enumerate(descriptions):
            name = unique_column(description, existing_columns, prefix)
            columns[name] = values[:, band_index]
        return pd.DataFrame(columns, index=buildings.index)


def write_output(frame: gpd.GeoDataFrame, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        output.unlink()
    suffix = output.suffix.lower()
    if suffix == ".gpkg":
        frame.to_file(output, layer="buildings_enriched", driver="GPKG")
    elif suffix in {".geojson", ".json"}:
        frame.to_file(output, driver="GeoJSON")
    elif suffix == ".parquet":
        frame.to_parquet(output, index=False)
    else:
        raise ValueError("--output must end in .gpkg, .geojson, .json, or .parquet")


def main() -> None:
    args = parse_args()
    buildings_path = args.buildings.expanduser().resolve()
    output_path = args.output.expanduser().resolve()
    context_paths = [path.expanduser().resolve() for path in args.context_raster]
    all_paths = [buildings_path, output_path, *context_paths]
    if len(set(all_paths)) != len(all_paths):
        raise ValueError("Input and output paths must be distinct")

    buildings = (
        gpd.read_parquet(buildings_path)
        if buildings_path.suffix.lower() == ".parquet"
        else gpd.read_file(buildings_path)
    )
    if buildings.empty:
        raise ValueError("Building file is empty")
    if buildings.crs is None:
        raise ValueError("Building polygons require a CRS")

    metric_crs = None
    for path in context_paths:
        with rasterio.open(path) as dataset:
            if dataset.crs and dataset.crs.is_projected:
                metric_crs = dataset.crs
                break
    if metric_crs is None:
        centroid = buildings.to_crs("EPSG:4326").geometry.unary_union.centroid
        zone = int((centroid.x + 180) // 6) + 1
        metric_crs = f"EPSG:{32600 + zone}"

    metric_buildings = buildings.to_crs(metric_crs)
    shape_frame = pd.DataFrame(
        [geometry_metrics(geometry) for geometry in metric_buildings.geometry],
        index=buildings.index,
    )
    enriched = buildings.join(shape_frame)
    existing_columns = set(enriched.columns)
    for raster_path in context_paths:
        enriched = enriched.join(
            sample_raster(enriched, raster_path, args.sample_method, existing_columns)
        )

    orientation_columns = [
        column for column in enriched.columns
        if column in {"road_orientation_ddeg", "road_orientation_deg"}
        or column.endswith("road_orientation_ddeg")
        or column.endswith("road_orientation_deg")
    ]
    if orientation_columns:
        road_column = orientation_columns[0]
        road_values = pd.to_numeric(enriched[road_column], errors="coerce")
        if road_column.endswith("_ddeg"):
            road_values = road_values / 10.0
        enriched["building_road_orientation_difference_deg"] = [
            axial_angle_difference(building, road)
            if np.isfinite(building) and np.isfinite(road)
            else math.nan
            for building, road in zip(enriched["shape_orientation_deg"], road_values)
        ]

    write_output(enriched, output_path)
    print(f"Buildings: {len(enriched):,}")
    print(f"Columns: {len(enriched.columns):,}")
    print(f"Wrote {output_path}")


if __name__ == "__main__":
    main()
