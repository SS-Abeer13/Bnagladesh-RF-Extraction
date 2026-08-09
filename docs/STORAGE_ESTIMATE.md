# Storage estimate

Assumption: 1,800 full 10 km × 10 km tiles, each containing 1,000,000 pixels.

## Core workflow

| Component | Raw estimate |
|---|---:|
| Compact final inputs | 615.6 GB |
| 24-band morphology intermediate | 86.4 GB |
| 183-band Float32 core masters | 1,317.6 GB |
| Total | approximately 2.02 TB |

Plan for 3 TB working storage, or 4 TB when retaining flattened Drive exports and backup copies.

## Restored extended workflow

| Component | Raw estimate |
|---|---:|
| Core compact inputs | 615.6 GB |
| Morphology intermediate | 86.4 GB |
| Restored auxiliary rasters | 237.6 GB |
| 221-band Float32 extended masters | 1,591.2 GB |
| Total when extended master replaces core master | approximately 2.53 TB |

Plan for 4 TB working storage, or 5 TB with Drive duplicates and backup.

If both 183-band core masters and 221-band extended masters are retained, the raw total is approximately 3.85 TB. Plan for 5 TB working storage or 6 TB with duplicates and backup.

Additional allowances:

- Geofabrik archive plus extracted GeoPackage: approximately 2.2 GB.
- Building polygons: variable and excluded from estimates.
- Logs and manifests: negligible compared with rasters.
- Temporary GeoTIFFs and failed reruns can be substantial.

Use the exact grid count:

```bash
python scripts/11_python_estimate_storage.py --tiles EXACT_COUNT
python scripts/11_python_estimate_storage.py --tiles EXACT_COUNT --include-auxiliary --include-extended-master
python scripts/11_python_estimate_storage.py --tiles EXACT_COUNT --include-auxiliary --include-extended-master --retain-core-master
```
