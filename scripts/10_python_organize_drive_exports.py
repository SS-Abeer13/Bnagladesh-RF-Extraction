#!/usr/bin/env python3
"""Move or copy flattened Earth Engine Drive exports into project subfolders."""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path
from typing import Dict

RULES: Dict[str, str] = {
    "grid_bd_rf_10m_tiles": "gee_exports/grid",
    "building_masks_10m_": "gee_exports/building_masks_10m",
    "building_core_10m_": "gee_exports/building_core_10m",
    "building_morph_10m_": "gee_exports/building_morph_10m",
    "clutter_classes_10m_": "gee_exports/clutter_classes_10m",
    "clutter_continuous_10m_": "gee_exports/clutter_continuous_10m",
    "terrain_10m_": "gee_exports/terrain_10m",
    "seasonal_10m_": "gee_exports/seasonal_10m",
    "morphology_base_10m_": "gee_exports/morphology_base_10m",
    "canopy_10m_": "gee_exports/canopy_10m",
    "aux_vegetation_10m_": "gee_exports/aux_vegetation_10m",
    "aux_hydrology_continuous_10m_": "gee_exports/aux_hydrology_continuous_10m",
    "aux_hydrology_classes_10m_": "gee_exports/aux_hydrology_classes_10m",
    "aux_settlement_continuous_10m_": "gee_exports/aux_settlement_continuous_10m",
    "aux_settlement_classes_10m_": "gee_exports/aux_settlement_classes_10m",
    "building_polygons_": "gee_exports/building_polygons",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--project-root", required=True, type=Path)
    parser.add_argument("--copy", action="store_true", help="Copy instead of move")
    parser.add_argument("--overwrite", action="store_true")
    return parser.parse_args()


def destination_for(filename: str) -> str | None:
    for prefix, destination in RULES.items():
        if filename.startswith(prefix):
            return destination
    return None


def main() -> None:
    args = parse_args()
    if not args.source.is_dir():
        raise NotADirectoryError(args.source)
    moved = 0
    skipped = 0
    unknown = 0
    supported_extensions = {".tif", ".tiff", ".geojson", ".json", ".gpkg", ".csv"}
    for source in sorted(args.source.iterdir()):
        if not source.is_file() or source.suffix.lower() not in supported_extensions:
            continue
        destination_rel = destination_for(source.name)
        if destination_rel is None:
            unknown += 1
            print(f"UNKNOWN  {source.name}")
            continue
        destination_dir = args.project_root / destination_rel
        destination_dir.mkdir(parents=True, exist_ok=True)
        destination = destination_dir / source.name
        if source.resolve() == destination.resolve():
            raise ValueError(
                f"Source and destination are the same file: {source}. "
                "Run the organizer on the flat Drive-export folder, not an already organized subfolder."
            )
        if destination.exists() and not args.overwrite:
            skipped += 1
            print(f"SKIP     {destination}")
            continue
        if destination.exists():
            destination.unlink()
        if args.copy:
            shutil.copy2(source, destination)
            action = "COPIED"
        else:
            shutil.move(str(source), str(destination))
            action = "MOVED"
        moved += 1
        print(f"{action:<8} {source.name} -> {destination_rel}")
    print(f"Processed={moved}, skipped={skipped}, unknown={unknown}")


if __name__ == "__main__":
    main()
