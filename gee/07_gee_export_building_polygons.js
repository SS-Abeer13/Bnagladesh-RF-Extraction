/*
07_gee_export_building_polygons.js

Optional vector export for selected tiles. Exports Open Buildings polygons with
basic geometric attributes so the Python enrichment stage can add road and
raster context. This is intentionally not enabled for automatic nationwide
export because dense urban tiles can contain very large feature counts.
*/

// --------------------------- CONFIGURATION ---------------------------
var TILE_INDEX = 0;
var TILE_SIZE_M = 10000;
var OUTPUT_SCALE_M = 10;
var CORE_YEAR = 2023;
var BUILDING_CONFIDENCE = 0.70;
var DRIVE_FOLDER = 'Bangladesh_RF_v4';
var EXPORT_FORMAT = 'GeoJSON'; // GeoJSON or CSV. GeoJSON preserves geometry.
var SAMPLE_TEMPORAL_HEIGHT = false;

var bangladesh = ee.FeatureCollection('FAO/GAUL/2015/level0')
  .filter(ee.Filter.eq('ADM0_NAME', 'Bangladesh'))
  .geometry();

function makeMetricGrid(region, crs, cellSizeM, zoneName) {
  var projection = ee.Projection(
    crs, [cellSizeM, 0, 0, 0, -cellSizeM, 0]
  );
  return region.coveringGrid(projection).map(function(feature) {
    var geometry = feature.geometry().transform(crs, 1);
    var centroid = geometry.centroid(1).coordinates();
    var eIndex = ee.Number(centroid.get(0)).divide(cellSizeM).floor();
    var nIndex = ee.Number(centroid.get(1)).divide(cellSizeM).floor();
    return ee.Feature(geometry).set({
      tile_id: ee.String(zoneName)
        .cat('_E').cat(eIndex.format('%04d'))
        .cat('_N').cat(nIndex.format('%04d')),
      zone: zoneName,
      tile_crs: crs,
      zone_intersection_m2: geometry.intersection(region, 1).area(1),
      bd_intersection_m2: geometry.intersection(bangladesh, 1).area(1)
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
var tileCount = grid.size().getInfo();
if (TILE_INDEX < 0 || TILE_INDEX >= tileCount) {
  throw new Error('TILE_INDEX outside valid range 0 to ' + (tileCount - 1));
}
var tile = ee.Feature(grid.toList(1, TILE_INDEX).get(0));
var tileGeom = tile.geometry();
var tileId = tile.get('tile_id').getInfo();
var tileCrs = tile.get('tile_crs').getInfo();
var tileZone = tile.get('zone').getInfo();
var validRegion = tileGeom.intersection(
  tileZone === 'Z45' ? westRegion : eastRegion, 1
);

var buildings = ee.FeatureCollection('GOOGLE/Research/open-buildings/v3/polygons')
  .filterBounds(validRegion)
  .filter(ee.Filter.gte('confidence', BUILDING_CONFIDENCE))
  .map(function(feature) {
    var clipped = feature.geometry().intersection(validRegion, 0.5);
    var metric = clipped.transform(tileCrs, 0.5);
    var area = metric.area(0.5);
    var perimeter = metric.perimeter(0.5);
    var compactness = ee.Number(4).multiply(Math.PI).multiply(area)
      .divide(ee.Number(perimeter).pow(2).max(1e-6));
    var centroid = metric.centroid(0.5).coordinates();
    return ee.Feature(clipped).copyProperties(feature)
      .set({
        building_id: feature.id(),
        tile_id: tileId,
        tile_crs: tileCrs,
        area_m2: area,
        perimeter_m: perimeter,
        compactness_4piA_P2: compactness,
        centroid_easting_m: centroid.get(0),
        centroid_northing_m: centroid.get(1)
      });
  })
  .filter(ee.Filter.gt('area_m2', 1));

if (SAMPLE_TEMPORAL_HEIGHT) {
  var temporalCollection = ee.ImageCollection(
    'GOOGLE/Research/open-buildings-temporal/v1'
  ).filterBounds(validRegion)
    .filterDate(
      ee.Date.fromYMD(CORE_YEAR, 1, 1),
      ee.Date.fromYMD(CORE_YEAR + 1, 1, 1)
    );
  var temporalProjection = ee.Image(temporalCollection.first())
    .select('building_height').projection();
  var height = temporalCollection.mosaic()
    .setDefaultProjection(temporalProjection)
    .select('building_height')
    .rename('temporal_height_m_' + CORE_YEAR);
  buildings = height.reduceRegions({
    collection: buildings,
    reducer: ee.Reducer.mean().setOutputs(['temporal_height_mean_m_' + CORE_YEAR]),
    scale: 4,
    crs: tileCrs,
    tileScale: 4
  });
}

print('Tile', tileId, tileCrs);
print('Building polygon count', buildings.size());
print('First building', buildings.first());

Export.table.toDrive({
  collection: buildings,
  description: 'building_polygons_' + tileId,
  folder: DRIVE_FOLDER,
  fileNamePrefix: 'building_polygons_' + tileId,
  fileFormat: EXPORT_FORMAT
});

Map.centerObject(tile, 12);
Map.addLayer(
  ee.FeatureCollection([tile]).style({color: 'yellow', fillColor: '00000000', width: 2}),
  {}, 'Tile'
);
Map.addLayer(buildings.style({color: 'cyan', fillColor: '00000000', width: 1}), {}, 'Buildings');
