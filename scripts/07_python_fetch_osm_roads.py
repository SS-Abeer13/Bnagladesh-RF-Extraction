#!/usr/bin/env python3
"""Fetch and rasterize OpenStreetMap roads on the exact 10 m RF tile grid.

Modes
-----
overpass
    Queries one diagnostic tile from an Overpass endpoint.

geofabrik
    Downloads and caches the Bangladesh Geofabrik free GeoPackage once, then
    reads each tile locally. This is the recommended nationwide mode.

Outputs
-------
Core raster, 5 bands (unchanged core contract):
  road_mask, road_class, road_width_dm, road_orientation_ddeg, road_distance_m

Optional auxiliary raster, 7 restored bands:
  road_centerline_mask, road_centerline_distance_m, road_edge_distance_m,
  road_bridge_mask, road_tunnel_mask, road_oneway_mask, road_layer
"""

from __future__ import annotations

import argparse
import math
import re
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

import fiona
import geopandas as gpd
import numpy as np
import rasterio
import requests
from pyproj import CRS
from rasterio.enums import MergeAlg
from rasterio.features import rasterize
from rasterio.transform import from_origin
from scipy import ndimage
from shapely.geometry import GeometryCollection, LineString, MultiLineString, box
from shapely.geometry.base import BaseGeometry

TARGET_RESOLUTION_M = 10.0
TILE_SIZE_M = 10000.0
MAX_GRID_BOUND_ERROR_M = 2.0
MAX_GRID_SYMMETRIC_DIFFERENCE_M2 = 100000.0
NODATA_I16 = -32768
DEFAULT_DISTANCE_MAX_M = 5000.0
ROAD_GEOMETRY_MARGIN_M = 50.0
DEFAULT_GEOFABRIK_URL = (
    "https://download.geofabrik.de/asia/bangladesh-latest-free.gpkg.zip"
)
TILE_ID_RE = re.compile(
    r"^Z(?P<zone>45|46)_E(?P<e>\d+)_N(?P<n>\d+)$", re.IGNORECASE
)

ROAD_CLASS: Dict[str, int] = {
    "motorway": 8,
    "motorway_link": 8,
    "trunk": 7,
    "trunk_link": 7,
    "primary": 6,
    "primary_link": 6,
    "secondary": 5,
    "secondary_link": 5,
    "tertiary": 4,
    "tertiary_link": 4,
    "residential": 3,
    "unclassified": 3,
    "living_street": 3,
    "service": 2,
    "road": 2,
    "track": 1,
    "path": 1,
    "footway": 1,
    "cycleway": 1,
    "pedestrian": 1,
    "steps": 1,
}

DEFAULT_WIDTH_M: Dict[str, float] = {
    "motorway": 24.0,
    "motorway_link": 10.0,
    "trunk": 18.0,
    "trunk_link": 9.0,
    "primary": 14.0,
    "primary_link": 8.0,
    "secondary": 11.0,
    "secondary_link": 7.0,
    "tertiary": 9.0,
    "tertiary_link": 6.0,
    "residential": 6.0,
    "unclassified": 5.5,
    "living_street": 5.0,
    "service": 4.0,
    "road": 4.0,
    "track": 3.0,
    "path": 2.0,
    "footway": 2.0,
    "cycleway": 2.5,
    "pedestrian": 4.0,
    "steps": 2.0,
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--grid", required=True, type=Path)
    parser.add_argument("--tile-id", required=True)
    parser.add_argument("--output-vector", required=True, type=Path)
    parser.add_argument("--output-raster", required=True, type=Path)
    parser.add_argument(
        "--output-aux-raster",
        type=Path,
        help="Optional restored 7-band road-context raster.",
    )
    parser.add_argument(
        "--mode",
        choices=["overpass", "geofabrik"],
        default="overpass",
        help="Use Overpass for pilot tiles or cached Geofabrik data nationwide.",
    )
    parser.add_argument(
        "--endpoint",
        default="https://overpass-api.de/api/interpreter",
        help="Overpass interpreter endpoint.",
    )
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--retries", type=int, default=4)
    parser.add_argument(
        "--distance-max-m",
        type=float,
        default=DEFAULT_DISTANCE_MAX_M,
        help="Cap road distances and fetch at least this much halo.",
    )
    parser.add_argument(
        "--query-buffer-m",
        type=float,
        default=DEFAULT_DISTANCE_MAX_M,
        help="Road query halo; automatically raised to distance-max-m.",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=Path("derived/osm_cache"),
        help="Cache directory for the Bangladesh Geofabrik archive/extract.",
    )
    parser.add_argument(
        "--geofabrik-url",
        default=DEFAULT_GEOFABRIK_URL,
        help="Official Bangladesh Geofabrik free GeoPackage ZIP.",
    )
    parser.add_argument(
        "--geofabrik-gpkg",
        type=Path,
        help="Use an existing extracted Geofabrik GeoPackage instead of downloading.",
    )
    parser.add_argument(
        "--refresh-geofabrik",
        action="store_true",
        help="Redownload the current Geofabrik archive.",
    )
    return parser.parse_args()


def parse_numeric(value: object) -> Optional[float]:
    if value is None:
        return None
    text = str(value).strip().lower().replace(",", ".")
    match = re.search(r"[-+]?\d*\.?\d+", text)
    if not match:
        return None
    number = float(match.group())
    if "ft" in text or "feet" in text or "foot" in text or "'" in text:
        number *= 0.3048
    return number


def truthy_osm(value: object) -> bool:
    if value is None:
        return False
    return str(value).strip().lower() in {
        "yes", "true", "1", "designated", "permissive", "-1", "reverse"
    }


def infer_width(tags: Dict[str, Any], highway: str) -> float:
    explicit = parse_numeric(tags.get("width"))
    if explicit is not None and 0.8 <= explicit <= 80.0:
        return explicit
    lanes = parse_numeric(tags.get("lanes"))
    if lanes is not None and 1 <= lanes <= 16:
        return max(2.5, lanes * 3.2)
    return DEFAULT_WIDTH_M.get(highway, 4.0)


def request_overpass(endpoint: str, query: str, timeout: int, retries: int) -> dict:
    headers = {
        "User-Agent": "Bangladesh-RF-v4-10m/1.2 (academic RF environment mapping)"
    }
    last_error: Optional[Exception] = None
    for attempt in range(max(1, retries)):
        try:
            response = requests.post(
                endpoint, data={"data": query}, timeout=timeout, headers=headers
            )
            response.raise_for_status()
            payload = response.json()
            if "elements" not in payload:
                raise ValueError("Overpass response has no elements field")
            return payload
        except (requests.RequestException, ValueError) as error:
            last_error = error
            if attempt + 1 < retries:
                retry_after = 0
                if isinstance(error, requests.HTTPError) and error.response is not None:
                    try:
                        retry_after = int(error.response.headers.get("Retry-After", "0"))
                    except ValueError:
                        retry_after = 0
                time.sleep(max(retry_after, (2**attempt) * 5))
    raise RuntimeError(f"Overpass request failed after {retries} attempts: {last_error}")


def load_tile(grid_path: Path, tile_id: str) -> gpd.GeoDataFrame:
    grid = gpd.read_file(grid_path)
    if "tile_id" not in grid.columns:
        raise KeyError("Grid file does not contain a tile_id field")
    selected = grid.loc[
        grid["tile_id"].astype(str).str.upper() == tile_id.upper()
    ].copy()
    if selected.empty:
        raise KeyError(f"Tile {tile_id!r} was not found in {grid_path}")
    if len(selected) > 1:
        raise ValueError(f"Grid contains duplicate tile_id {tile_id!r}")
    if selected.crs is None:
        selected = selected.set_crs("EPSG:4326")
    return selected


def exact_tile_contract(
    tile_id: str, tile: gpd.GeoDataFrame
) -> Tuple[CRS, BaseGeometry]:
    match = TILE_ID_RE.match(tile_id)
    if not match:
        raise ValueError(
            f"Tile ID {tile_id!r} does not match Z45_E####_N#### or Z46_E####_N####"
        )
    zone = int(match.group("zone"))
    e_index = int(match.group("e"))
    n_index = int(match.group("n"))
    expected_crs = CRS.from_epsg(32600 + zone)

    attr = tile.iloc[0].get("tile_crs")
    if attr is not None and str(attr).strip() and str(attr).lower() != "nan":
        attr_crs = CRS.from_user_input(str(attr))
        if attr_crs != expected_crs:
            raise ValueError(
                f"tile_crs {attr_crs.to_string()} conflicts with {tile_id} "
                f"({expected_crs.to_string()})"
            )

    minx = e_index * TILE_SIZE_M
    miny = n_index * TILE_SIZE_M
    expected_geometry = box(minx, miny, minx + TILE_SIZE_M, miny + TILE_SIZE_M)
    projected = tile.to_crs(expected_crs)
    actual_geometry = projected.geometry.iloc[0]
    if actual_geometry is None or actual_geometry.is_empty:
        raise ValueError(f"Grid geometry for {tile_id} is empty")
    bound_error = max(
        abs(actual - expected)
        for actual, expected in zip(actual_geometry.bounds, expected_geometry.bounds)
    )
    symmetric_difference_m2 = actual_geometry.symmetric_difference(
        expected_geometry
    ).area
    if (
        bound_error > MAX_GRID_BOUND_ERROR_M
        or symmetric_difference_m2 > MAX_GRID_SYMMETRIC_DIFFERENCE_M2
    ):
        raise ValueError(
            f"Grid geometry for {tile_id} violates its exact 10 km contract: "
            f"max_bound_error_m={bound_error:.3f}, "
            f"symmetric_difference_m2={symmetric_difference_m2:.3f}"
        )
    return expected_crs, expected_geometry


def iter_line_parts(geometry: BaseGeometry) -> Iterable[LineString]:
    if geometry is None or geometry.is_empty:
        return
    if isinstance(geometry, LineString):
        yield geometry
    elif isinstance(geometry, MultiLineString):
        yield from geometry.geoms
    elif isinstance(geometry, GeometryCollection):
        for part in geometry.geoms:
            yield from iter_line_parts(part)


def build_road_records(payload: dict) -> List[dict]:
    records: List[dict] = []
    for element in payload.get("elements", []):
        if element.get("type") != "way":
            continue
        tags = element.get("tags", {}) or {}
        highway = str(tags.get("highway", ""))
        if highway not in ROAD_CLASS:
            continue
        geometry = element.get("geometry", []) or []
        coordinates = [
            (float(node["lon"]), float(node["lat"]))
            for node in geometry
            if "lon" in node and "lat" in node
        ]
        if len(coordinates) < 2:
            continue
        line = LineString(coordinates)
        if line.is_empty or line.length == 0:
            continue
        records.append(
            {
                "osm_id": int(element["id"]),
                "highway": highway,
                "road_class": ROAD_CLASS[highway],
                "width_m": infer_width(tags, highway),
                "lanes": parse_numeric(tags.get("lanes")),
                "surface": tags.get("surface"),
                "name": tags.get("name"),
                "bridge": tags.get("bridge"),
                "tunnel": tags.get("tunnel"),
                "oneway": tags.get("oneway"),
                "layer": parse_numeric(tags.get("layer")) or 0.0,
                "geometry": line,
            }
        )
    return records


def download_file(url: str, destination: Path, refresh: bool) -> Path:
    if destination.exists() and not refresh:
        return destination
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".part")
    headers = {
        "User-Agent": "Bangladesh-RF-v4-10m/1.2 (academic RF environment mapping)"
    }
    with requests.get(url, stream=True, timeout=180, headers=headers) as response:
        response.raise_for_status()
        with temporary.open("wb") as handle:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                if chunk:
                    handle.write(chunk)
    temporary.replace(destination)
    return destination


def prepare_geofabrik(args: argparse.Namespace) -> Path:
    if args.geofabrik_gpkg:
        path = args.geofabrik_gpkg.expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(path)
        return path

    cache = args.cache_dir.expanduser().resolve()
    cache.mkdir(parents=True, exist_ok=True)
    filename = Path(urlparse(args.geofabrik_url).path).name or "bangladesh-latest-free.gpkg.zip"
    archive = download_file(args.geofabrik_url, cache / filename, args.refresh_geofabrik)
    extract_dir = cache / "bangladesh_geofabrik_gpkg"
    marker = extract_dir / ".source_archive"
    needs_extract = args.refresh_geofabrik or not extract_dir.exists()
    if marker.exists() and marker.read_text(encoding="utf-8").strip() != archive.name:
        needs_extract = True
    if needs_extract:
        extract_dir.mkdir(parents=True, exist_ok=True)
        for old in extract_dir.glob("*.gpkg"):
            old.unlink()
        with zipfile.ZipFile(archive) as zf:
            gpkg_members = [name for name in zf.namelist() if name.lower().endswith(".gpkg")]
            if not gpkg_members:
                raise FileNotFoundError("No GeoPackage found in Geofabrik archive")
            member = gpkg_members[0]
            extracted = Path(zf.extract(member, extract_dir))
            target = extract_dir / Path(member).name
            if extracted != target:
                target.write_bytes(extracted.read_bytes())
                extracted.unlink()
        marker.write_text(archive.name, encoding="utf-8")
    gpkg_files = sorted(extract_dir.rglob("*.gpkg"))
    if not gpkg_files:
        raise FileNotFoundError("No extracted Geofabrik GeoPackage found")
    return gpkg_files[0]


def choose_road_layer(gpkg_path: Path) -> str:
    layers = list(fiona.listlayers(gpkg_path))
    exact = [name for name in layers if name.lower() in {"roads", "road"}]
    candidates = exact or [name for name in layers if "road" in name.lower()]
    if not candidates:
        raise KeyError(f"No road layer found in {gpkg_path}; layers={layers}")
    return candidates[0]


def first_column(frame: gpd.GeoDataFrame, names: Sequence[str]) -> Optional[str]:
    lookup = {column.lower(): column for column in frame.columns}
    for name in names:
        if name.lower() in lookup:
            return lookup[name.lower()]
    return None


def geofabrik_roads(
    gpkg_path: Path, query_geometry: BaseGeometry, tile_crs: CRS
) -> gpd.GeoDataFrame:
    layer = choose_road_layer(gpkg_path)
    with fiona.open(gpkg_path, layer=layer) as source:
        source_crs = CRS.from_user_input(source.crs_wkt or source.crs)
    query = gpd.GeoDataFrame(geometry=[query_geometry], crs=tile_crs).to_crs(source_crs)
    frame = gpd.read_file(gpkg_path, layer=layer, bbox=tuple(query.total_bounds))
    if frame.empty:
        return gpd.GeoDataFrame(
            columns=[
                "osm_id", "highway", "road_class", "width_m", "lanes",
                "surface", "name", "bridge", "tunnel", "oneway", "layer", "geometry",
            ],
            geometry="geometry",
            crs=tile_crs,
        )
    if frame.crs is None:
        frame = frame.set_crs(source_crs)
    frame = frame.to_crs(tile_crs)

    highway_column = first_column(frame, ["highway", "fclass", "class", "type"])
    if highway_column is None:
        raise KeyError(f"Could not identify highway class column in {list(frame.columns)}")
    id_column = first_column(frame, ["osm_id", "osm_way_id", "id", "osm_id2"])
    lanes_column = first_column(frame, ["lanes", "lane_count"])
    width_column = first_column(frame, ["width", "width_m"])
    surface_column = first_column(frame, ["surface"])
    name_column = first_column(frame, ["name"])
    bridge_column = first_column(frame, ["bridge"])
    tunnel_column = first_column(frame, ["tunnel"])
    oneway_column = first_column(frame, ["oneway"])
    layer_column = first_column(frame, ["layer"])

    records: List[dict] = []
    for index, row in frame.iterrows():
        highway = str(row.get(highway_column, "")).strip().lower()
        if highway not in ROAD_CLASS:
            continue
        tags: Dict[str, Any] = {
            "width": row.get(width_column) if width_column else None,
            "lanes": row.get(lanes_column) if lanes_column else None,
        }
        geometry = row.geometry
        if geometry is None or geometry.is_empty:
            continue
        records.append(
            {
                "osm_id": int(parse_numeric(row.get(id_column)) or index),
                "highway": highway,
                "road_class": ROAD_CLASS[highway],
                "width_m": infer_width(tags, highway),
                "lanes": parse_numeric(row.get(lanes_column)) if lanes_column else None,
                "surface": row.get(surface_column) if surface_column else None,
                "name": row.get(name_column) if name_column else None,
                "bridge": row.get(bridge_column) if bridge_column else None,
                "tunnel": row.get(tunnel_column) if tunnel_column else None,
                "oneway": row.get(oneway_column) if oneway_column else None,
                "layer": parse_numeric(row.get(layer_column)) if layer_column else 0.0,
                "geometry": geometry,
            }
        )
    if not records:
        return empty_roads(tile_crs)
    return gpd.GeoDataFrame(records, geometry="geometry", crs=tile_crs)


def clean_and_clip_lines(
    roads: gpd.GeoDataFrame, clip_geometry: BaseGeometry
) -> gpd.GeoDataFrame:
    if roads.empty:
        return roads.copy()
    clipped_rows: List[dict] = []
    attribute_names = [column for column in roads.columns if column != "geometry"]
    for row in roads.itertuples(index=False):
        attrs = {name: getattr(row, name) for name in attribute_names}
        intersection = row.geometry.intersection(clip_geometry)
        for part in iter_line_parts(intersection):
            if not part.is_empty and part.length > 0:
                clipped_rows.append({**attrs, "geometry": part})
    if not clipped_rows:
        return gpd.GeoDataFrame(columns=roads.columns, geometry="geometry", crs=roads.crs)
    return gpd.GeoDataFrame(clipped_rows, geometry="geometry", crs=roads.crs)


def segment_records(roads: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    rows: List[dict] = []
    for row in roads.itertuples(index=False):
        for part in iter_line_parts(row.geometry):
            coordinates: Sequence[Tuple[float, float]] = list(part.coords)
            for start, end in zip(coordinates[:-1], coordinates[1:]):
                dx = end[0] - start[0]
                dy = end[1] - start[1]
                if math.hypot(dx, dy) <= 0:
                    continue
                rows.append(
                    {
                        "osm_id": row.osm_id,
                        "road_class": int(row.road_class),
                        "width_m": float(row.width_m),
                        "orientation_deg": math.degrees(math.atan2(dy, dx)) % 180.0,
                        "geometry": LineString([start, end]),
                    }
                )
    return gpd.GeoDataFrame(rows, geometry="geometry", crs=roads.crs)


def write_vector(roads: gpd.GeoDataFrame, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    suffix = output_path.suffix.lower()
    if output_path.exists():
        output_path.unlink()
    if not roads.empty:
        if suffix == ".gpkg":
            roads.to_file(output_path, layer="roads", driver="GPKG")
        elif suffix in {".geojson", ".json"}:
            roads.to_file(output_path, driver="GeoJSON")
        else:
            raise ValueError("output-vector must end in .gpkg, .geojson, or .json")
        return

    schema = {
        "geometry": "LineString",
        "properties": {
            "osm_id": "int64",
            "highway": "str",
            "road_class": "int",
            "width_m": "float",
            "lanes": "float",
            "surface": "str",
            "name": "str",
            "bridge": "str",
            "tunnel": "str",
            "oneway": "str",
            "layer": "float",
        },
    }
    crs_wkt = CRS.from_user_input(roads.crs).to_wkt() if roads.crs else None
    driver = "GPKG" if suffix == ".gpkg" else "GeoJSON"
    kwargs = {"layer": "roads"} if driver == "GPKG" else {}
    with fiona.open(
        output_path,
        mode="w",
        driver=driver,
        schema=schema,
        crs_wkt=crs_wkt,
        **kwargs,
    ):
        pass


def rasterize_roads(
    roads_halo: gpd.GeoDataFrame,
    tile_crs: CRS,
    tile_geometry: BaseGeometry,
    core_output: Path,
    aux_output: Optional[Path],
    distance_max_m: float,
) -> None:
    if distance_max_m <= 0 or distance_max_m > 32767:
        raise ValueError("distance-max-m must be in the range 1..32767")
    minx, miny, maxx, maxy = tile_geometry.bounds
    width = int(round((maxx - minx) / TARGET_RESOLUTION_M))
    height = int(round((maxy - miny) / TARGET_RESOLUTION_M))
    if width != 1000 or height != 1000:
        raise ValueError(f"Expected 1000x1000 tile, got {width}x{height}")

    pad_pixels = int(math.ceil(distance_max_m / TARGET_RESOLUTION_M))
    padded_shape = (height + 2 * pad_pixels, width + 2 * pad_pixels)
    padded_transform = from_origin(
        minx - pad_pixels * TARGET_RESOLUTION_M,
        maxy + pad_pixels * TARGET_RESOLUTION_M,
        TARGET_RESOLUTION_M,
        TARGET_RESOLUTION_M,
    )

    road_mask = np.zeros(padded_shape, dtype=np.int16)
    centerline = np.zeros(padded_shape, dtype=np.int16)
    road_class = np.zeros(padded_shape, dtype=np.int16)
    road_width_dm = np.zeros(padded_shape, dtype=np.int16)
    orientation_ddeg = np.full(padded_shape, NODATA_I16, dtype=np.int16)
    bridge_mask = np.zeros(padded_shape, dtype=np.int16)
    tunnel_mask = np.zeros(padded_shape, dtype=np.int16)
    oneway_mask = np.zeros(padded_shape, dtype=np.int16)
    road_layer = np.full(padded_shape, NODATA_I16, dtype=np.int16)

    if not roads_halo.empty:
        buffered = roads_halo.copy()
        buffered["geometry"] = [
            geometry.buffer(
                max(float(width_m) / 2.0, TARGET_RESOLUTION_M / 2.0),
                cap_style=2,
                join_style=2,
            )
            for geometry, width_m in zip(roads_halo.geometry, roads_halo["width_m"])
        ]
        buffered = buffered.loc[~buffered.geometry.is_empty].copy()
        ordered = buffered.sort_values(["road_class", "width_m"])

        road_mask = rasterize(
            ((geometry, 1) for geometry in buffered.geometry),
            out_shape=padded_shape,
            transform=padded_transform,
            fill=0,
            dtype="int16",
            all_touched=True,
        )
        centerline = rasterize(
            ((geometry, 1) for geometry in roads_halo.geometry),
            out_shape=padded_shape,
            transform=padded_transform,
            fill=0,
            dtype="int16",
            all_touched=True,
        )
        road_class = rasterize(
            ((geometry, int(value)) for geometry, value in zip(ordered.geometry, ordered["road_class"])),
            out_shape=padded_shape,
            transform=padded_transform,
            fill=0,
            dtype="int16",
            all_touched=True,
            merge_alg=MergeAlg.replace,
        )
        road_width_dm = rasterize(
            (
                (geometry, int(round(float(value) * 10.0)))
                for geometry, value in zip(ordered.geometry, ordered["width_m"])
            ),
            out_shape=padded_shape,
            transform=padded_transform,
            fill=0,
            dtype="int16",
            all_touched=True,
            merge_alg=MergeAlg.replace,
        )
        bridge_geometries = [
            geometry for geometry, value in zip(
                buffered.geometry, roads_halo.loc[buffered.index, "bridge"]
            ) if truthy_osm(value)
        ]
        tunnel_geometries = [
            geometry for geometry, value in zip(
                buffered.geometry, roads_halo.loc[buffered.index, "tunnel"]
            ) if truthy_osm(value)
        ]
        oneway_geometries = [
            geometry for geometry, value in zip(
                buffered.geometry, roads_halo.loc[buffered.index, "oneway"]
            ) if truthy_osm(value)
        ]
        if bridge_geometries:
            bridge_mask = rasterize(
                ((geometry, 1) for geometry in bridge_geometries),
                out_shape=padded_shape, transform=padded_transform, fill=0,
                dtype="int16", all_touched=True,
            )
        if tunnel_geometries:
            tunnel_mask = rasterize(
                ((geometry, 1) for geometry in tunnel_geometries),
                out_shape=padded_shape, transform=padded_transform, fill=0,
                dtype="int16", all_touched=True,
            )
        if oneway_geometries:
            oneway_mask = rasterize(
                ((geometry, 1) for geometry in oneway_geometries),
                out_shape=padded_shape, transform=padded_transform, fill=0,
                dtype="int16", all_touched=True,
            )
        layer_values = [
            int(np.clip(round(parse_numeric(value) or 0.0), -32767, 32767))
            for value in roads_halo.loc[buffered.index, "layer"]
        ]
        road_layer = rasterize(
            ((geometry, value) for geometry, value in zip(buffered.geometry, layer_values)),
            out_shape=padded_shape,
            transform=padded_transform,
            fill=NODATA_I16,
            dtype="int16",
            all_touched=True,
            merge_alg=MergeAlg.replace,
        )

        segments = segment_records(roads_halo)
        if not segments.empty:
            segment_buffers = [
                geometry.buffer(
                    max(float(width_m) / 2.0, TARGET_RESOLUTION_M / 2.0),
                    cap_style=2,
                    join_style=2,
                )
                for geometry, width_m in zip(segments.geometry, segments["width_m"])
            ]
            ordered_indices = np.lexsort(
                (segments["width_m"].to_numpy(), segments["road_class"].to_numpy())
            )
            orientation_ddeg = rasterize(
                (
                    (
                        segment_buffers[int(index)],
                        int(round(float(segments.iloc[int(index)]["orientation_deg"]) * 10.0)),
                    )
                    for index in ordered_indices
                ),
                out_shape=padded_shape,
                transform=padded_transform,
                fill=NODATA_I16,
                dtype="int16",
                all_touched=True,
                merge_alg=MergeAlg.replace,
            )

    if np.any(road_mask):
        edge_distance = np.minimum(
            ndimage.distance_transform_edt(road_mask == 0, sampling=TARGET_RESOLUTION_M),
            distance_max_m,
        )
    else:
        edge_distance = np.full(padded_shape, distance_max_m, dtype=np.float32)
    if np.any(centerline):
        center_distance = np.minimum(
            ndimage.distance_transform_edt(centerline == 0, sampling=TARGET_RESOLUTION_M),
            distance_max_m,
        )
    else:
        center_distance = np.full(padded_shape, distance_max_m, dtype=np.float32)

    crop = np.s_[pad_pixels : pad_pixels + height, pad_pixels : pad_pixels + width]
    transform = from_origin(minx, maxy, TARGET_RESOLUTION_M, TARGET_RESOLUTION_M)
    common_profile = {
        "driver": "GTiff",
        "width": width,
        "height": height,
        "dtype": "int16",
        "crs": tile_crs,
        "transform": transform,
        "nodata": NODATA_I16,
        "compress": "DEFLATE",
        "predictor": 2,
        "tiled": True,
        "blockxsize": 256,
        "blockysize": 256,
        "BIGTIFF": "IF_SAFER",
    }

    core_arrays = [
        road_mask[crop].astype(np.int16),
        road_class[crop].astype(np.int16),
        road_width_dm[crop].astype(np.int16),
        orientation_ddeg[crop].astype(np.int16),
        np.rint(edge_distance[crop]).astype(np.int16),
    ]
    core_names = [
        "road_mask",
        "road_class",
        "road_width_dm",
        "road_orientation_ddeg",
        "road_distance_m",
    ]
    core_output.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(core_output, "w", count=5, **common_profile) as dst:
        for index, (array, name) in enumerate(zip(core_arrays, core_names), 1):
            dst.write(array, index)
            dst.set_band_description(index, name)
        dst.update_tags(
            project="Bangladesh_RF_v4",
            source="OpenStreetMap contributors",
            license="ODbL 1.0",
            road_distance_definition="distance to buffered road surface edge",
            output_resolution_m="10",
            distance_cap_m=str(distance_max_m),
        )

    if aux_output is not None:
        aux_arrays = [
            centerline[crop].astype(np.int16),
            np.rint(center_distance[crop]).astype(np.int16),
            np.rint(edge_distance[crop]).astype(np.int16),
            bridge_mask[crop].astype(np.int16),
            tunnel_mask[crop].astype(np.int16),
            oneway_mask[crop].astype(np.int16),
            road_layer[crop].astype(np.int16),
        ]
        aux_names = [
            "road_centerline_mask",
            "road_centerline_distance_m",
            "road_edge_distance_m",
            "road_bridge_mask",
            "road_tunnel_mask",
            "road_oneway_mask",
            "road_layer",
        ]
        aux_output.parent.mkdir(parents=True, exist_ok=True)
        with rasterio.open(aux_output, "w", count=7, **common_profile) as dst:
            for index, (array, name) in enumerate(zip(aux_arrays, aux_names), 1):
                dst.write(array, index)
                dst.set_band_description(index, name)
            dst.update_tags(
                project="Bangladesh_RF_v4",
                source="OpenStreetMap contributors",
                license="ODbL 1.0",
                output_resolution_m="10",
                distance_cap_m=str(distance_max_m),
            )


def empty_roads(crs: CRS) -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(
        columns=[
            "osm_id", "highway", "road_class", "width_m", "lanes", "surface",
            "name", "bridge", "tunnel", "oneway", "layer", "geometry",
        ],
        geometry="geometry",
        crs=crs,
    )


def main() -> None:
    args = parse_args()
    if args.timeout <= 0:
        raise ValueError("--timeout must be positive")
    if args.retries < 1:
        raise ValueError("--retries must be at least 1")
    if args.distance_max_m <= 0 or args.distance_max_m > 32767:
        raise ValueError("--distance-max-m must be in the range 1..32767")
    if args.query_buffer_m < 0:
        raise ValueError("--query-buffer-m must be non-negative")

    paths = [args.grid, args.output_vector, args.output_raster]
    if args.output_aux_raster:
        paths.append(args.output_aux_raster)
    resolved = [path.expanduser().resolve() for path in paths]
    if len(set(resolved)) != len(resolved):
        raise ValueError("Grid and all output paths must be distinct")
    if args.output_vector.suffix.lower() not in {".gpkg", ".geojson", ".json"}:
        raise ValueError("--output-vector must end in .gpkg, .geojson, or .json")
    for raster_path in [args.output_raster, args.output_aux_raster]:
        if raster_path and raster_path.suffix.lower() not in {".tif", ".tiff"}:
            raise ValueError("Raster outputs must end in .tif or .tiff")

    tile = load_tile(args.grid, args.tile_id)
    tile_crs, tile_geometry = exact_tile_contract(args.tile_id, tile)
    query_buffer_m = max(
        float(args.query_buffer_m),
        float(args.distance_max_m) + ROAD_GEOMETRY_MARGIN_M,
    )
    query_geometry = tile_geometry.buffer(query_buffer_m)

    if args.mode == "overpass":
        query_gdf = gpd.GeoDataFrame(
            geometry=[query_geometry], crs=tile_crs
        ).to_crs("EPSG:4326")
        west, south, east, north = query_gdf.total_bounds
        query = f"""
[out:json][timeout:{args.timeout}];
(
  way[\"highway\"]({south},{west},{north},{east});
);
out tags geom;
"""
        payload = request_overpass(args.endpoint, query, args.timeout, args.retries)
        records = build_road_records(payload)
        roads = (
            gpd.GeoDataFrame(records, geometry="geometry", crs="EPSG:4326").to_crs(tile_crs)
            if records
            else empty_roads(tile_crs)
        )
        source_label = "Overpass"
    else:
        gpkg = prepare_geofabrik(args)
        roads = geofabrik_roads(gpkg, query_geometry, tile_crs)
        source_label = str(gpkg)

    roads_halo = clean_and_clip_lines(roads, query_geometry)
    roads_tile = clean_and_clip_lines(roads_halo, tile_geometry)
    write_vector(roads_tile, args.output_vector)
    rasterize_roads(
        roads_halo,
        tile_crs,
        tile_geometry,
        args.output_raster,
        args.output_aux_raster,
        float(args.distance_max_m),
    )
    print(f"Source mode: {args.mode} ({source_label})")
    print(f"Loaded {len(roads):,} road features in the buffered query")
    print(f"Retained {len(roads_tile):,} road line parts inside {args.tile_id}")
    print(f"Wrote {args.output_vector}")
    print(f"Wrote {args.output_raster}")
    if args.output_aux_raster:
        print(f"Wrote {args.output_aux_raster}")


if __name__ == "__main__":
    main()
