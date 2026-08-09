/*
01_gee_generate_tile_grid.js

Creates a Bangladesh-wide 10 km export-tile grid split at 90 degrees E:
  - EPSG:32645 west of 90 E
  - EPSG:32646 east of 90 E

All raster scripts in this project export on a uniform 10 m output grid.
The tile size is independent of raster resolution and remains 10 km.
*/

// --------------------------- CONFIGURATION ---------------------------
var TILE_SIZE_M = 10000;
var OUTPUT_SCALE_M = 10;
var OUTPUT_CRS_TRANSFORM = [10, 0, 0, 0, -10, 0];
// Target Drive Folder URL: https://drive.google.com/drive/folders/1z5q4twUeCr4x0G56aLfIVHUKJ2st3OhK
var DRIVE_FOLDER = 'Bangladesh_RF_v4';
var EXPORT_GRID_GEOJSON = true;
var EXPORT_GRID_CSV = true;

// Replace this fallback with an official Bangladesh boundary asset if available.
var bangladesh = ee.FeatureCollection('FAO/GAUL/2015/level0')
  .filter(ee.Filter.eq('ADM0_NAME', 'Bangladesh'))
  .geometry();

// --------------------------- GRID GENERATOR ---------------------------
function makeMetricGrid(region, crs, cellSizeM, zoneName) {
  var cellProjection = ee.Projection(
    crs, [cellSizeM, 0, 0, 0, -cellSizeM, 0]
  );

  // coveringGrid creates complete projection-aligned rectangles. Area filters
  // remove cells that only touch a zone or country boundary at a line/point.
  var cells = region.coveringGrid(cellProjection);

  return cells.map(function(feature) {
    var geometry = feature.geometry().transform(crs, 1);
    var centroid = geometry.centroid(1);
    var coordinates = centroid.coordinates();
    var eIndex = ee.Number(coordinates.get(0)).divide(cellSizeM).floor();
    var nIndex = ee.Number(coordinates.get(1)).divide(cellSizeM).floor();
    var tileId = ee.String(zoneName)
      .cat('_E').cat(eIndex.format('%04d'))
      .cat('_N').cat(nIndex.format('%04d'));
    var zoneAreaM2 = geometry.intersection(region, 1).area(1);
    var bdAreaM2 = geometry.intersection(bangladesh, 1).area(1);

    return ee.Feature(geometry).set({
      tile_id: tileId,
      zone: zoneName,
      tile_crs: crs,
      tile_size_m: cellSizeM,
      output_scale_m: OUTPUT_SCALE_M,
      pixel_width: cellSizeM / OUTPUT_SCALE_M,
      pixel_height: cellSizeM / OUTPUT_SCALE_M,
      zone_intersection_m2: zoneAreaM2,
      bd_intersection_m2: bdAreaM2
    });
  })
    .filter(ee.Filter.gt('zone_intersection_m2', 1))
    .filter(ee.Filter.gt('bd_intersection_m2', 1));
}

var westRegion = bangladesh.intersection(
  ee.Geometry.Rectangle([87.5, 20.0, 90.0, 27.5], null, false), 1
);
var eastRegion = bangladesh.intersection(
  ee.Geometry.Rectangle([90.0, 20.0, 93.5, 27.5], null, false), 1
);

var grid = makeMetricGrid(westRegion, 'EPSG:32645', TILE_SIZE_M, 'Z45')
  .merge(makeMetricGrid(eastRegion, 'EPSG:32646', TILE_SIZE_M, 'Z46'))
  .sort('tile_id');

print('Bangladesh 10 km tile count', grid.size());
print('First 10 tiles', grid.limit(10));

if (EXPORT_GRID_GEOJSON) {
  Export.table.toDrive({
    collection: grid,
    description: 'BD_RF_10M_TILE_GRID_GEOJSON',
    folder: DRIVE_FOLDER,
    fileNamePrefix: 'grid_bd_rf_10m_tiles',
    fileFormat: 'GeoJSON'
  });
}

if (EXPORT_GRID_CSV) {
  Export.table.toDrive({
    collection: grid,
    description: 'BD_RF_10M_TILE_GRID_CSV',
    folder: DRIVE_FOLDER,
    fileNamePrefix: 'grid_bd_rf_10m_tiles',
    fileFormat: 'CSV',
    selectors: [
      'tile_id', 'zone', 'tile_crs', 'tile_size_m', 'output_scale_m',
      'pixel_width', 'pixel_height', 'zone_intersection_m2',
      'bd_intersection_m2', '.geo'
    ]
  });
}

Map.centerObject(bangladesh, 7);
Map.addLayer(
  ee.FeatureCollection([ee.Feature(bangladesh)]).style({
    color: 'ffffff', fillColor: '00000000', width: 2
  }),
  {},
  'Bangladesh boundary'
);
Map.addLayer(
  grid.style({color: 'ffcc00', fillColor: '00000000', width: 1}),
  {},
  '10 km UTM tile grid'
);
