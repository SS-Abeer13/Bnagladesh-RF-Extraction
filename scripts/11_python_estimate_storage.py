#!/usr/bin/env python3
"""Estimate core and optional extended Bangladesh RF storage requirements."""

from __future__ import annotations

import argparse

PIXELS_PER_FULL_TILE = 1_000_000
CORE_COMPACT_UINT8_BANDS = 24
CORE_COMPACT_INT16_BANDS = 159
MORPHOLOGY_BASE_INT16_BANDS = 24
CORE_MASTER_FLOAT32_BANDS = 183
AUX_FLOAT32_BANDS = 28
AUX_INT16_BANDS = 10
EXTENDED_MASTER_FLOAT32_BANDS = 221
GEOFABRIK_CACHE_GB = 2.2  # compressed archive plus extracted GeoPackage


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tiles", type=int, default=1800)
    parser.add_argument("--compact-compression-ratio", type=float, default=0.55)
    parser.add_argument("--float-compression-ratio", type=float, default=0.65)
    parser.add_argument(
        "--include-auxiliary",
        action="store_true",
        help="Include restored GEE auxiliary rasters and road auxiliary raster.",
    )
    parser.add_argument(
        "--include-extended-master",
        action="store_true",
        help="Include a separate 221-band extended master in addition to core outputs.",
    )
    parser.add_argument(
        "--retain-core-master",
        action="store_true",
        help="When using the extended master, retain the separate 183-band core master too.",
    )
    return parser.parse_args()


def gb(value: float) -> float:
    return value / 1_000_000_000


def print_line(label: str, value: float) -> None:
    print(f"{label}: {gb(value):,.1f} GB raw")


def main() -> None:
    args = parse_args()
    if args.tiles <= 0:
        raise ValueError("--tiles must be positive")
    for label, value in [
        ("--compact-compression-ratio", args.compact_compression_ratio),
        ("--float-compression-ratio", args.float_compression_ratio),
    ]:
        if not 0 < value <= 1:
            raise ValueError(f"{label} must be in (0, 1]")

    core_compact_per_tile = PIXELS_PER_FULL_TILE * (
        CORE_COMPACT_UINT8_BANDS + 2 * CORE_COMPACT_INT16_BANDS
    )
    morphology_base_per_tile = PIXELS_PER_FULL_TILE * 2 * MORPHOLOGY_BASE_INT16_BANDS
    core_master_per_tile = PIXELS_PER_FULL_TILE * 4 * CORE_MASTER_FLOAT32_BANDS
    aux_per_tile = PIXELS_PER_FULL_TILE * (
        4 * AUX_FLOAT32_BANDS + 2 * AUX_INT16_BANDS
    )
    extended_master_per_tile = PIXELS_PER_FULL_TILE * 4 * EXTENDED_MASTER_FLOAT32_BANDS

    core_compact = core_compact_per_tile * args.tiles
    morphology_base = morphology_base_per_tile * args.tiles
    core_master = core_master_per_tile * args.tiles
    auxiliary = aux_per_tile * args.tiles if args.include_auxiliary else 0

    if args.include_extended_master:
        master_storage = extended_master_per_tile * args.tiles
        if args.retain_core_master:
            master_storage += core_master
    else:
        master_storage = core_master

    total_raw = core_compact + morphology_base + auxiliary + master_storage
    compressed = (
        (core_compact + morphology_base + auxiliary) * args.compact_compression_ratio
        + master_storage * args.float_compression_ratio
    )

    print(f"Tiles: {args.tiles:,}")
    print_line("Core compact final inputs", core_compact)
    print_line("Morphology-base intermediate", morphology_base)
    if args.include_auxiliary:
        print_line("Restored auxiliary rasters", auxiliary)
        print(f"Geofabrik cache planning allowance: {GEOFABRIK_CACHE_GB:.1f} GB")
    if args.include_extended_master:
        print_line(
            "Master storage (extended" + (" + retained core" if args.retain_core_master else "") + ")",
            master_storage,
        )
    else:
        print_line("Decoded 183-band core masters", master_storage)
    print_line("Total", total_raw)
    print(f"Estimated compressed total: {gb(compressed):,.1f} GB")

    if args.include_auxiliary and args.include_extended_master and args.retain_core_master:
        print("Planning recommendation: 5 TB working storage; 6 TB with Drive duplicates/backups.")
    elif args.include_auxiliary and args.include_extended_master:
        print("Planning recommendation: 4 TB working storage; 5 TB with Drive duplicates/backups.")
    elif args.include_auxiliary:
        print("Planning recommendation: 4 TB working storage; 5 TB with Drive duplicates/backups.")
    else:
        print("Planning recommendation: 3 TB working storage; 4 TB with Drive duplicates/backups.")
    print("Building polygon vectors are not included because their size depends strongly on tile density and output format.")


if __name__ == "__main__":
    main()
