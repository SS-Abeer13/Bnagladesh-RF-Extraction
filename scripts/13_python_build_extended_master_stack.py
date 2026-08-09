#!/usr/bin/env python3
"""Build the optional extended 10 m master from the 183-band core plus auxiliaries."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import rasterio

NODATA_F32 = -9999.0
EXPECTED_CORE_BANDS = 183
EXPECTED_COMPLETE_EXTENDED_BANDS = 221

PRODUCTS: List[Tuple[str, str, int]] = [
    ("aux_vegetation", "aux_vegetation", 9),
    ("aux_hydrology_continuous", "aux_hydrology_continuous", 11),
    ("aux_hydrology_classes", "aux_hydrology_classes", 2),
    ("aux_settlement_continuous", "aux_settlement_continuous", 8),
    ("aux_settlement_classes", "aux_settlement_classes", 1),
    ("road_aux", "road_aux", 7),
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--core-master", required=True, type=Path)
    for argument, _, _ in PRODUCTS:
        parser.add_argument(f"--{argument.replace('_', '-')}", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument(
        "--require-complete",
        action="store_true",
        help="Require every restored auxiliary product and exactly 221 bands.",
    )
    return parser.parse_args()


def identical_grid(dataset: rasterio.io.DatasetReader, reference: rasterio.io.DatasetReader) -> bool:
    return (
        dataset.crs == reference.crs
        and dataset.width == reference.width
        and dataset.height == reference.height
        and np.allclose(tuple(dataset.transform), tuple(reference.transform), atol=1e-8, rtol=0.0)
    )


def valid_mask(array: np.ndarray, nodata: Optional[float]) -> np.ndarray:
    mask = np.isfinite(array)
    if nodata is not None and np.isfinite(nodata):
        mask &= array != nodata
    return mask


def unique_name(name: str, namespace: str, used: set[str]) -> str:
    candidate = name
    if candidate in used:
        candidate = f"{namespace}__{name}"
    counter = 2
    while candidate in used:
        candidate = f"{namespace}__{name}_{counter}"
        counter += 1
    used.add(candidate)
    return candidate


def main() -> None:
    args = parse_args()
    core_path = args.core_master.expanduser().resolve()
    output_path = args.output.expanduser().resolve()
    manifest_path = (args.manifest or args.output.with_suffix(".json")).expanduser().resolve()

    aux_inputs: List[Tuple[str, Path, int]] = []
    missing: List[str] = []
    for argument, namespace, expected_count in PRODUCTS:
        value = getattr(args, argument)
        if value is None:
            missing.append(argument)
        else:
            aux_inputs.append((namespace, value.expanduser().resolve(), expected_count))
    if args.require_complete and missing:
        raise ValueError("Missing required auxiliary products: " + ", ".join(missing))

    all_inputs = [core_path, *(path for _, path, _ in aux_inputs)]
    if len(set(all_inputs)) != len(all_inputs):
        raise ValueError("Duplicate input raster paths are not allowed")
    if output_path in all_inputs or manifest_path in all_inputs or output_path == manifest_path:
        raise ValueError("Output and manifest paths must differ from every input")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    records: List[Dict[str, object]] = []
    used_names: set[str] = set()

    with rasterio.open(core_path) as core:
        if core.count != EXPECTED_CORE_BANDS:
            raise ValueError(
                f"Core master contains {core.count} bands; expected {EXPECTED_CORE_BANDS}"
            )
        core_descriptions = [description or f"core_band_{i}" for i, description in enumerate(core.descriptions, 1)]
        if len(set(core_descriptions)) != len(core_descriptions):
            raise ValueError("Core master contains duplicate band descriptions")
        core_mask = core.dataset_mask() > 0
        arrays: List[np.ndarray] = []
        names: List[str] = []
        for index, description in enumerate(core_descriptions, 1):
            data = core.read(index).astype(np.float32)
            mask = valid_mask(data, core.nodata) & core_mask
            output = np.full(data.shape, NODATA_F32, dtype=np.float32)
            output[mask] = data[mask]
            arrays.append(output)
            names.append(unique_name(description, "core", used_names))
        records.append({"product": "core_master", "path": str(core_path), "bands": core.count})

        for namespace, path, expected_count in aux_inputs:
            with rasterio.open(path) as source:
                if not identical_grid(source, core):
                    raise ValueError(f"{namespace} grid does not match the core master: {path}")
                if source.count != expected_count:
                    raise ValueError(
                        f"{namespace} has {source.count} bands; expected {expected_count}: {path}"
                    )
                descriptions = [
                    description or f"band_{index}"
                    for index, description in enumerate(source.descriptions, 1)
                ]
                if len(set(descriptions)) != len(descriptions):
                    raise ValueError(f"{namespace} contains duplicate band descriptions")
                for index, description in enumerate(descriptions, 1):
                    data = source.read(index).astype(np.float32)
                    mask = valid_mask(data, source.nodata) & core_mask
                    output = np.full(data.shape, NODATA_F32, dtype=np.float32)
                    output[mask] = data[mask]
                    arrays.append(output)
                    names.append(unique_name(description, namespace, used_names))
                records.append({"product": namespace, "path": str(path), "bands": source.count})

        if args.require_complete and len(arrays) != EXPECTED_COMPLETE_EXTENDED_BANDS:
            raise ValueError(
                f"Complete extended master has {len(arrays)} bands; "
                f"expected {EXPECTED_COMPLETE_EXTENDED_BANDS}"
            )

        profile = core.profile.copy()
        profile.update(
            count=len(arrays),
            dtype="float32",
            nodata=NODATA_F32,
            compress="DEFLATE",
            predictor=3,
            tiled=True,
            blockxsize=256,
            blockysize=256,
            BIGTIFF="YES",
        )
        with rasterio.open(output_path, "w", **profile) as destination:
            for index, (array, name) in enumerate(zip(arrays, names), 1):
                destination.write(array, index)
                destination.set_band_description(index, name)
            destination.update_tags(
                project="Bangladesh_RF_v4",
                product="extended_master_stack",
                core_band_count=str(EXPECTED_CORE_BANDS),
                complete_extended_band_count=str(EXPECTED_COMPLETE_EXTENDED_BANDS),
                supplied_band_count=str(len(arrays)),
            )

    manifest = {
        "project": "Bangladesh_RF_v4",
        "product": "extended_master_stack",
        "output": str(output_path),
        "band_count": len(names),
        "complete": len(names) == EXPECTED_COMPLETE_EXTENDED_BANDS,
        "products": records,
        "band_descriptions": names,
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Wrote {output_path}")
    print(f"Bands: {len(names)}")
    print(f"Wrote {manifest_path}")


if __name__ == "__main__":
    main()
