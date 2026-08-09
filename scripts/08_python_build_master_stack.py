#!/usr/bin/env python3
"""Combine aligned 10 m RF rasters into a decoded Float32 master stack."""

from __future__ import annotations

import argparse
from collections import Counter
import json
import re
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import rasterio

TARGET_RESOLUTION_M = 10.0
NODATA_F32 = -9999.0
TRANSFORM_TOLERANCE = 1e-8
EXPECTED_MASTER_BANDS = 183

SCALE_PATTERNS: Sequence[Tuple[re.Pattern[str], float, str]] = [
    (re.compile(r"_x10000(?=$|_)"), 10000.0, ""),
    (re.compile(r"_x5000(?=$|_)"), 5000.0, ""),
    (re.compile(r"_x1000(?=$|_)"), 1000.0, ""),
    (re.compile(r"_x100(?=$|_)"), 100.0, ""),
    (re.compile(r"_x10(?=$|_)"), 10.0, ""),
    (re.compile(r"_cdeg(?=$|_)"), 100.0, "_deg"),
    (re.compile(r"_ddeg(?=$|_)"), 10.0, "_deg"),
    (re.compile(r"_dm(?=$|_)"), 10.0, "_m"),
    (re.compile(r"_cm(?=$|_)"), 100.0, "_m"),
]

# Canonical product order.  Master-band order must not depend on the order in
# which input paths are supplied on the command line.
SOURCE_NAMESPACE_RULES: Sequence[Tuple[str, str]] = [
    ("building_masks", "building_masks"),
    ("building_core", "building_core"),
    ("building_morph", "building_morph"),
    ("morphology_base", "morphology_base"),
    ("clutter_classes", "clutter_classes"),
    ("clutter_continuous", "clutter_continuous"),
    ("terrain_10m", "terrain"),
    ("seasonal_continuous", "seasonal_continuous"),
    ("seasonal_classes", "seasonal_classes"),
    ("canopy_continuous", "canopy_continuous"),
    ("canopy_classes", "canopy_classes"),
    ("roads_10m", "osm_roads"),
    ("morphology_10m", "derived_morphology"),
]
SOURCE_NAMESPACE_RANK = {
    namespace: rank for rank, (_, namespace) in enumerate(SOURCE_NAMESPACE_RULES)
}
TILE_TOKEN_RE = re.compile(r"z(?:45|46)_e\d+_n\d+", re.IGNORECASE)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--inputs", required=True, nargs="+", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument(
        "--mask-reference",
        type=Path,
        help=(
            "Raster whose first-band validity mask defines the common master-stack "
            "footprint. Defaults to the canonical first product after input sorting."
        ),
    )
    parser.add_argument(
        "--expected-band-count",
        type=int,
        default=EXPECTED_MASTER_BANDS,
        help="Fail unless the assembled stack has this many bands (default: 183).",
    )
    parser.add_argument(
        "--keep-scaled-integers",
        action="store_true",
        help=(
            "Retain source numeric scales and original band names. The output "
            "container remains Float32 so all source types can coexist."
        ),
    )
    return parser.parse_args()


def decode_factor(name: str) -> Tuple[float, str]:
    """Return divisor and physical band name for any project scale token."""
    for pattern, factor, replacement in SCALE_PATTERNS:
        match = pattern.search(name)
        if match:
            physical_name = name[: match.start()] + replacement + name[match.end() :]
            physical_name = re.sub(r"__+", "_", physical_name).strip("_")
            return factor, physical_name
    return 1.0, name


def check_reference(dataset: rasterio.io.DatasetReader, label: str) -> None:
    xres, yres = dataset.res
    if not np.isclose(abs(xres), TARGET_RESOLUTION_M, atol=0.01) or not np.isclose(
        abs(yres), TARGET_RESOLUTION_M, atol=0.01
    ):
        raise ValueError(f"{label} is not on a 10 m grid: resolution={dataset.res}")
    if dataset.crs is None or not dataset.crs.is_projected:
        raise ValueError(f"{label} must use a projected CRS")


def assert_aligned(
    dataset: rasterio.io.DatasetReader,
    reference: rasterio.io.DatasetReader,
    label: str,
) -> None:
    check_reference(dataset, label)
    if dataset.crs != reference.crs:
        raise ValueError(f"{label}: CRS differs from reference")
    if not np.allclose(
        tuple(dataset.transform),
        tuple(reference.transform),
        atol=TRANSFORM_TOLERANCE,
        rtol=0.0,
    ):
        raise ValueError(f"{label}: transform differs from reference")
    if dataset.width != reference.width or dataset.height != reference.height:
        raise ValueError(f"{label}: raster dimensions differ from reference")


def source_namespace(path: Path) -> str:
    """Return a stable product namespace that never contains a tile ID."""
    lower = path.stem.lower()
    for token, namespace in SOURCE_NAMESPACE_RULES:
        if token in lower:
            return namespace
    fallback = TILE_TOKEN_RE.sub("", lower)
    fallback = re.sub(r"[^a-z0-9]+", "_", fallback).strip("_")
    return fallback or "source"


def main() -> None:
    args = parse_args()
    if not args.inputs:
        raise ValueError("At least one input raster is required")

    resolved_inputs = [path.expanduser().resolve() for path in args.inputs]
    if len(set(resolved_inputs)) != len(resolved_inputs):
        raise ValueError("Duplicate input raster paths are not allowed")
    for path in resolved_inputs:
        if not path.exists():
            raise FileNotFoundError(path)

    # Canonicalize input order so every tile receives the same band order even
    # when callers supply product paths in a different sequence.
    resolved_inputs = sorted(
        resolved_inputs,
        key=lambda path: (
            SOURCE_NAMESPACE_RANK.get(source_namespace(path), len(SOURCE_NAMESPACE_RANK)),
            source_namespace(path),
            path.name.lower(),
        ),
    )
    # Without an explicit mask reference, use the canonical first product rather
    # than the caller's original first argument. This keeps both schema and mask
    # semantics reproducible under input reordering.
    mask_reference_path = (
        args.mask_reference.expanduser().resolve()
        if args.mask_reference is not None
        else resolved_inputs[0]
    )
    protected_inputs = set(resolved_inputs + [mask_reference_path])
    output_path = args.output.expanduser().resolve()
    manifest_path = (args.manifest or args.output.with_suffix(".json")).expanduser().resolve()
    if output_path in protected_inputs:
        raise ValueError("Output raster must not overwrite an input or mask-reference raster")
    if manifest_path == output_path or manifest_path in protected_inputs:
        raise ValueError("Manifest path must differ from all raster input/output paths")

    metadata: List[dict] = []
    band_plan: List[Tuple[Path, int, str, float, Optional[float]]] = []
    candidates: List[Tuple[Path, int, str, str, float, Optional[float], str]] = []

    with rasterio.open(resolved_inputs[0]) as reference:
        check_reference(reference, str(resolved_inputs[0]))
        reference_profile = reference.profile.copy()
        for path in resolved_inputs:
            with rasterio.open(path) as source:
                assert_aligned(source, reference, str(path))
                source_descriptions = list(source.descriptions)
                missing_descriptions = [
                    index + 1
                    for index, description in enumerate(source_descriptions)
                    if not description
                ]
                if missing_descriptions:
                    raise ValueError(
                        f"{path}: missing band descriptions at indices "
                        + ", ".join(map(str, missing_descriptions))
                    )
                duplicate_descriptions = sorted(
                    {
                        description
                        for description in source_descriptions
                        if source_descriptions.count(description) > 1
                    }
                )
                if duplicate_descriptions:
                    raise ValueError(
                        f"{path}: duplicate band descriptions: "
                        + ", ".join(duplicate_descriptions)
                    )
                namespace = source_namespace(path)
                for band_index in range(1, source.count + 1):
                    raw_name = source_descriptions[band_index - 1]
                    factor, physical_name = decode_factor(raw_name)
                    if args.keep_scaled_integers:
                        factor = 1.0
                        physical_name = raw_name
                    candidates.append(
                        (
                            path, band_index, raw_name, physical_name, factor,
                            source.nodata, namespace,
                        )
                    )

        physical_name_counts = Counter(candidate[3] for candidate in candidates)
        used_output_names: set[str] = set()
        for path, band_index, raw_name, physical_name, factor, nodata, namespace in candidates:
            output_name = (
                f"{namespace}__{physical_name}"
                if physical_name_counts[physical_name] > 1
                else physical_name
            )
            if output_name in used_output_names:
                raise ValueError(
                    "Stable master-band namespace collision for "
                    f"{output_name!r}. Remove duplicate product inputs."
                )
            used_output_names.add(output_name)
            band_plan.append((path, band_index, output_name, factor, nodata))
            metadata.append(
                {
                    "output_band": len(band_plan),
                    "output_name": output_name,
                    "source_namespace": namespace,
                    "source_file": str(path),
                    "source_band": band_index,
                    "source_name": raw_name,
                    "decode_divisor": factor,
                }
            )

        if not band_plan:
            raise ValueError("No bands found in the supplied input rasters")
        if args.expected_band_count > 0 and len(band_plan) != args.expected_band_count:
            raise ValueError(
                f"Master stack has {len(band_plan)} bands; expected "
                f"{args.expected_band_count}. Check for missing or extra inputs."
            )

        if not mask_reference_path.exists():
            raise FileNotFoundError(mask_reference_path)
        with rasterio.open(mask_reference_path) as mask_source:
            assert_aligned(mask_source, reference, str(mask_reference_path))
            common_valid_mask = mask_source.read_masks(1) > 0
            mask_values = mask_source.read(1)
            if mask_source.nodata is not None and np.isfinite(mask_source.nodata):
                common_valid_mask &= mask_values != mask_source.nodata
            common_valid_mask &= np.isfinite(mask_values)
        if not np.any(common_valid_mask):
            raise ValueError("The common mask reference contains no valid pixels")

        output_profile = reference_profile.copy()
        output_profile.update(
            driver="GTiff",
            dtype="float32",
            count=len(band_plan),
            nodata=NODATA_F32,
            compress="DEFLATE",
            predictor=3,
            tiled=True,
            blockxsize=256,
            blockysize=256,
            BIGTIFF="YES",
        )

        args.output.parent.mkdir(parents=True, exist_ok=True)
        with rasterio.open(args.output, "w", **output_profile) as output:
            output.update_tags(
                project="Bangladesh_RF_v4",
                output_resolution_m="10",
                scaling=(
                    "decoded to physical values"
                    if not args.keep_scaled_integers
                    else "source numeric scales retained in Float32 container"
                ),
            )
            for output_index, (path, source_index, name, factor, nodata) in enumerate(
                band_plan, start=1
            ):
                with rasterio.open(path) as source:
                    data = source.read(source_index).astype(np.float32)
                    valid = np.isfinite(data) & common_valid_mask
                    if nodata is not None and np.isfinite(nodata):
                        valid &= data != nodata
                    decoded = np.full(data.shape, NODATA_F32, dtype=np.float32)
                    decoded[valid] = data[valid] / factor
                    output.write(decoded, output_index)
                    output.set_band_description(output_index, name)

    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest = {
        "project": "Bangladesh_RF_v4",
        "output": str(args.output),
        "resolution_m": TARGET_RESOLUTION_M,
        "expected_band_count": args.expected_band_count,
        "common_mask_reference": str(mask_reference_path),
        "input_files": [str(path) for path in resolved_inputs],
        "band_count": len(metadata),
        "decoded": not args.keep_scaled_integers,
        "bands": metadata,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Wrote {args.output} with {len(metadata)} bands")
    print(f"Wrote {manifest_path}")


if __name__ == "__main__":
    main()
