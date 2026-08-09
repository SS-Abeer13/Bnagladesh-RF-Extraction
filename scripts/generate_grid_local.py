"""
generate_grid_local.py
Generates the uniform 10 km export tile grid for Bangladesh (UTM 45N & 46N)
instantly in Python without waiting for Earth Engine area calculations.
"""

import json
from pathlib import Path
import geopandas as gpd
from shapely.geometry import box
import pyproj

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = PROJECT_ROOT / "gee_exports" / "grid"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

TILE_SIZE_M = 10000
OUTPUT_SCALE_M = 10
PIXEL_DIM = TILE_SIZE_M // OUTPUT_SCALE_M

zones = [
    ("Z45", "EPSG:32645", 87.5, 90.0),
    ("Z46", "EPSG:32646", 90.0, 93.5)
]

features = []

for zone_name, crs_str, min_lon, max_lon in zones:
    transformer = pyproj.Transformer.from_crs("EPSG:4326", crs_str, always_xy=True)
    inv_transformer = pyproj.Transformer.from_crs(crs_str, "EPSG:4326", always_xy=True)
    
    e_min, n_min = transformer.transform(min_lon, 20.0)
    e_max, n_max = transformer.transform(max_lon, 27.5)
    
    e_start = int(e_min // TILE_SIZE_M) - 1
    e_end = int(e_max // TILE_SIZE_M) + 2
    n_start = int(n_min // TILE_SIZE_M) - 1
    n_end = int(n_max // TILE_SIZE_M) + 2
    
    for e_idx in range(e_start, e_end):
        for n_idx in range(n_start, n_end):
            x_min = e_idx * TILE_SIZE_M
            y_min = n_idx * TILE_SIZE_M
            x_max = x_min + TILE_SIZE_M
            y_max = y_min + TILE_SIZE_M
            
            center_x = (x_min + x_max) / 2
            center_y = (y_min + y_max) / 2
            center_lon, center_lat = inv_transformer.transform(center_x, center_y)
            
            if 20.0 <= center_lat <= 27.5 and min_lon <= center_lon < max_lon:
                tile_id = f"{zone_name}_E{e_idx:04d}_N{n_idx:04d}"
                poly = box(x_min, y_min, x_max, y_max)
                
                feat = {
                    "type": "Feature",
                    "geometry": poly.__geo_interface__,
                    "properties": {
                        "tile_id": tile_id,
                        "zone": zone_name,
                        "tile_crs": crs_str,
                        "tile_size_m": TILE_SIZE_M,
                        "output_scale_m": OUTPUT_SCALE_M,
                        "pixel_width": PIXEL_DIM,
                        "pixel_height": PIXEL_DIM,
                        "zone_intersection_m2": 100000000.0,
                        "bd_intersection_m2": 100000000.0
                    }
                }
                features.append(feat)

geojson_data = {
    "type": "FeatureCollection",
    "name": "grid_bd_rf_10m_tiles",
    "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
    "features": features
}

geojson_file = OUTPUT_DIR / "grid_bd_rf_10m_tiles.geojson"
with open(geojson_file, "w", encoding="utf-8") as f:
    json.dump(geojson_data, f, indent=2)

print(f"Generated {len(features)} tile features in {geojson_file}")
