/*
04_gee_export_autonomous_metrics.js

Exports 10 m morphology and environmental-context layers used by the Python
morphology stage. These are descriptive RF-environment predictors, not dB loss.
*/

// --------------------------- CONFIGURATION ---------------------------
var TILE_INDEX = 0;
var TILE_SIZE_M = 10000;
var OUTPUT_SCALE_M = 10;
var OUTPUT_CRS_TRANSFORM = [10, 0, 0, 0, -10, 0];
var BUILDING_WORK_SCALE_M = 4;
var CORE_YEAR = 2023;
var BUILDING_CONFIDENCE = 0.70;
var MAX_DISTANCE_M = 5000;
var PROCESS_BUFFER_M = MAX_DISTANCE_M + 500;
var DRIVE_FOLDER = 'Bangladesh_RF_v4';
var EXPORT_TO_GCS = false;
var GCS_BUCKET = 'REPLACE_WITH_YOUR_BUCKET';

var bangladesh = ee.FeatureCollection('FAO/GAUL/2015/level0')
  .filter(ee.Filter.eq('ADM0_NAME', 'Bangladesh'))
  .geometry();

// --------------------------- TILE GRID ---------------------------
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
var proj4 = ee.Projection(
  tileCrs, [BUILDING_WORK_SCALE_M, 0, 0, 0, -BUILDING_WORK_SCALE_M, 0]
);
var proj10 = ee.Projection(tileCrs, OUTPUT_CRS_TRANSFORM);
var proj30 = ee.Projection(tileCrs, [30, 0, 0, 0, -30, 0]);
var processingGeom = tileGeom.buffer(
  PROCESS_BUFFER_M, 1, ee.Projection(tileCrs)
);

// --------------------------- HELPERS ---------------------------
function circleKernel(radiusM) {
  return ee.Kernel.circle({radius: radiusM, units: 'meters'});
}

function localMean(image, radiusM, name) {
  return image.reduceNeighborhood({
    reducer: ee.Reducer.mean(),
    kernel: circleKernel(radiusM),
    skipMasked: true
  }).rename(name);
}

function localStd(image, radiusM, name) {
  return image.reduceNeighborhood({
    reducer: ee.Reducer.stdDev(),
    kernel: circleKernel(radiusM),
    skipMasked: true
  }).rename(name);
}

function aggregate4To10(image, reducer, name) {
  return image.setDefaultProjection(proj4).reduceResolution({
    reducer: reducer,
    bestEffort: false,
    maxPixels: 64
  }).reproject(proj10).rename(name).clip(processingGeom);
}

function scaleInt16(image, multiplier, name, minimum, maximum) {
  return image.multiply(multiplier).round().clamp(minimum, maximum)
    .rename(name).toInt16();
}

function driveSafePrefix(prefix) {
  return prefix.replace(/\//g, '_');
}

function exportImage(image, description, prefix, noData) {
  var prepared = image.clip(validRegion).unmask(noData, false);
  var formatOptions = {cloudOptimized: true, noData: noData};
  if (EXPORT_TO_GCS) {
    Export.image.toCloudStorage({
      image: prepared,
      description: description,
      bucket: GCS_BUCKET,
      fileNamePrefix: prefix,
      region: tileGeom,
      crs: tileCrs,
      crsTransform: OUTPUT_CRS_TRANSFORM,
      maxPixels: 1e13,
      fileFormat: 'GeoTIFF',
      formatOptions: formatOptions,
      skipEmptyTiles: true
    });
  } else {
    Export.image.toDrive({
      image: prepared,
      description: description,
      folder: DRIVE_FOLDER,
      fileNamePrefix: driveSafePrefix(prefix),
      region: tileGeom,
      crs: tileCrs,
      crsTransform: OUTPUT_CRS_TRANSFORM,
      maxPixels: 1e13,
      fileFormat: 'GeoTIFF',
      formatOptions: formatOptions
    });
  }
}

// --------------------------- BUILDING MORPHOLOGY BASE ---------------------------
var buildings = ee.FeatureCollection(
  'GOOGLE/Research/open-buildings/v3/polygons'
).filterBounds(processingGeom)
  .filter(ee.Filter.gte('confidence', BUILDING_CONFIDENCE));

var footprint4 = ee.Image.constant(0).byte()
  .setDefaultProjection(proj4)
  .paint(buildings, 1)
  .reproject(proj4)
  .clip(processingGeom);
var footprintCoverage = aggregate4To10(
  footprint4.toFloat(), ee.Reducer.mean(), 'building_coverage_cell'
);
var footprintPresence = aggregate4To10(
  footprint4.toFloat(), ee.Reducer.max(), 'building_presence_cell'
).toByte();

var temporalCollection = ee.ImageCollection(
  'GOOGLE/Research/open-buildings-temporal/v1'
).filterBounds(processingGeom)
  .filterDate(
    ee.Date.fromYMD(CORE_YEAR, 1, 1),
    ee.Date.fromYMD(CORE_YEAR + 1, 1, 1)
  )
  .map(function(image) {
    return image.resample('bilinear');
  });
var temporalNativeProjection = ee.Image(temporalCollection.first())
  .select('building_presence').projection();
var temporal = temporalCollection.mosaic()
  .setDefaultProjection(temporalNativeProjection)
  .clip(processingGeom);
var height4 = temporal.select('building_height').toFloat()
  .reproject(proj4);
var presence4 = temporal.select('building_presence').toFloat()
  .reproject(proj4);
var validHeight4 = footprint4.eq(1).and(presence4.gte(0.25)).and(height4.gt(1));
var heightValid10 = aggregate4To10(
  validHeight4.toFloat(), ee.Reducer.max(), 'building_height_valid_10m'
).gt(0);
var heightMean = aggregate4To10(
  height4.updateMask(validHeight4), ee.Reducer.mean(), 'building_height_mean_m'
).unmask(0);
var heightMax = aggregate4To10(
  height4.updateMask(validHeight4), ee.Reducer.max(), 'building_height_max_m'
).unmask(0);

var buildingDistance = footprintPresence.distance(
  ee.Kernel.euclidean(MAX_DISTANCE_M, 'meters'), false
).unmask(MAX_DISTANCE_M).clamp(0, MAX_DISTANCE_M)
  .rename('building_distance_m');
var buildingInsideDistance = footprintPresence.not().distance(
  ee.Kernel.euclidean(MAX_DISTANCE_M, 'meters'), false
).unmask(MAX_DISTANCE_M).clamp(0, MAX_DISTANCE_M)
  .where(footprintPresence.eq(0), 0)
  .rename('building_inside_distance_m');

// Image.gradient() returns finite differences in pixel coordinates. Divide by
// 10 m so GEE and NumPy outputs both represent coverage change per metre.
var buildingGradient = footprintCoverage.gradient();
var gradX = buildingGradient.select('x').divide(OUTPUT_SCALE_M)
  .rename('building_gradient_x');
// Earth Engine's image y coordinate follows raster row direction. Because
// the exported north-up UTM grid has a negative y pixel scale, reverse the
// sign so positive gradient_y means increasing UTM northing.
var gradY = buildingGradient.select('y').multiply(-1).divide(OUTPUT_SCALE_M)
  .rename('building_gradient_y');
var edgeMagnitude = gradX.pow(2).add(gradY.pow(2)).sqrt()
  .rename('building_edge_magnitude');
var meaningfulBuildingEdge = edgeMagnitude.gt(0.015);
// The gradient points normal to the building boundary. Rotate by 90 degrees
// to store the undirected building-edge tangent, consistent with OSM road
// orientation and urban-canyon directional analysis.
var orientation = gradY.atan2(gradX).add(Math.PI / 2);
var orientationCos2 = orientation.multiply(2).cos()
  .updateMask(meaningfulBuildingEdge)
  .rename('building_orientation_cos2');
var orientationSin2 = orientation.multiply(2).sin()
  .updateMask(meaningfulBuildingEdge)
  .rename('building_orientation_sin2');
var edgeDensity50 = localMean(
  meaningfulBuildingEdge.toFloat(), 50, 'building_edge_density_50m'
);
var coverageStd50 = localStd(
  footprintCoverage, 50, 'building_coverage_std_50m'
);
var heightStd50 = localStd(
  heightMean.updateMask(heightValid10), 50, 'building_height_std_50m'
).unmask(0);

// --------------------------- ENVIRONMENTAL MORPHOLOGY ---------------------------
var dw = ee.ImageCollection('GOOGLE/DYNAMICWORLD/V1')
  .filterBounds(processingGeom)
  .filterDate(
    ee.Date.fromYMD(CORE_YEAR, 1, 1),
    ee.Date.fromYMD(CORE_YEAR + 1, 1, 1)
  )
  .select([
    'water', 'trees', 'grass', 'flooded_vegetation', 'crops',
    'shrub_and_scrub', 'built', 'bare'
  ])
  .map(function(image) {
    return image.resample('bilinear');
  })
  .median().reproject(proj10);

var treeProbability = dw.select('trees').rename('tree_probability');
var vegetationProbability = dw.select('trees')
  .add(dw.select('grass'))
  .add(dw.select('crops'))
  .add(dw.select('shrub_and_scrub'))
  .clamp(0, 1)
  .rename('vegetation_probability');
var wetProbability = dw.select('water')
  .add(dw.select('flooded_vegetation'))
  .clamp(0, 1)
  .rename('wet_probability');
var classHeterogeneity50 = localStd(
  dw.select('built'), 50, 'built_probability_std_50m'
).add(localStd(
  treeProbability, 50, 'tree_probability_std_50m'
)).add(localStd(
  wetProbability, 50, 'wet_probability_std_50m'
)).divide(3).rename('clutter_heterogeneity_50m');

var treeGradient = treeProbability.gradient();
var vegetationGradX = treeGradient.select('x').divide(OUTPUT_SCALE_M);
var vegetationGradY = treeGradient.select('y')
  .multiply(-1).divide(OUTPUT_SCALE_M);
var vegetationEdgeMagnitude = vegetationGradX.pow(2)
  .add(vegetationGradY.pow(2)).sqrt()
  .rename('vegetation_edge_magnitude');

var ghslRoad = ee.Image('JRC/GHSL/P2023A/GHS_BUILT_C/2018')
  .select('built_characteristics').eq(5)
  .reproject(proj10).rename('ghsl_road_fallback');
var roadDistanceFallback = ghslRoad.distance(
  ee.Kernel.euclidean(MAX_DISTANCE_M, 'meters'), false
).unmask(MAX_DISTANCE_M).clamp(0, MAX_DISTANCE_M)
  .rename('ghsl_road_distance_fallback_m');

var demCollection = ee.ImageCollection('COPERNICUS/DEM/GLO30_2024_1')
  .filterBounds(processingGeom).select('DEM')
  .map(function(image) { return image.resample('bilinear'); });
var demProjection = ee.Image(demCollection.first()).projection();
var dem30 = demCollection.mosaic().setDefaultProjection(demProjection)
  .reproject(proj30);
var slope10 = ee.Terrain.slope(dem30)
  .resample('bilinear').reproject(proj10)
  .rename('terrain_slope_deg_src30m');
var terrainRoughness10 = localStd(
  dem30, 250, 'terrain_roughness_std_250m_src30m'
).resample('bilinear').reproject(proj10);

var obstructionProxy = footprintCoverage.multiply(0.25)
  .add(heightMax.divide(30).clamp(0, 1).multiply(0.30))
  .add(treeProbability.multiply(0.30))
  .add(vegetationProbability.multiply(0.10))
  .add(slope10.divide(20).clamp(0, 1).multiply(0.05))
  .clamp(0, 1)
  .rename('rf_obstruction_proxy_0_1');
var opennessProxy = ee.Image(1).subtract(obstructionProxy)
  .multiply(buildingDistance.divide(MAX_DISTANCE_M).sqrt().clamp(0, 1))
  .rename('rf_openness_proxy_0_1');
var canyonDirectionalStrength = edgeMagnitude
  .multiply(heightMax.divide(30).clamp(0, 1))
  .rename('canyon_directional_strength');

var morphologyBase10mI16 = scaleInt16(
    footprintCoverage, 10000, 'building_coverage_cell_x10000', 0, 10000
  )
  .addBands(scaleInt16(
    heightMean, 10, 'building_height_mean_dm', 0, 32767
  ))
  .addBands(scaleInt16(
    heightMax, 10, 'building_height_max_dm', 0, 32767
  ))
  .addBands(scaleInt16(
    buildingDistance, 1, 'building_distance_m', 0, MAX_DISTANCE_M
  ))
  .addBands(scaleInt16(
    buildingInsideDistance, 1, 'building_inside_distance_m',
    0, MAX_DISTANCE_M
  ))
  .addBands(scaleInt16(
    gradX, 10000, 'building_gradient_x_x10000', -20000, 20000
  ))
  .addBands(scaleInt16(
    gradY, 10000, 'building_gradient_y_x10000', -20000, 20000
  ))
  .addBands(scaleInt16(
    edgeMagnitude, 10000, 'building_edge_magnitude_x10000', 0, 32767
  ))
  .addBands(scaleInt16(
    orientationCos2, 10000, 'building_orientation_cos2_x10000',
    -10000, 10000
  ))
  .addBands(scaleInt16(
    orientationSin2, 10000, 'building_orientation_sin2_x10000',
    -10000, 10000
  ))
  .addBands(scaleInt16(
    edgeDensity50, 10000, 'building_edge_density_50m_x10000', 0, 32767
  ))
  .addBands(scaleInt16(
    coverageStd50, 10000, 'building_coverage_std_50m_x10000', 0, 10000
  ))
  .addBands(scaleInt16(
    heightStd50, 10, 'building_height_std_50m_dm', 0, 32767
  ))
  .addBands(scaleInt16(
    treeProbability, 10000, 'tree_probability_x10000', 0, 10000
  ))
  .addBands(scaleInt16(
    vegetationProbability, 10000, 'vegetation_probability_x10000', 0, 10000
  ))
  .addBands(scaleInt16(
    wetProbability, 10000, 'wet_probability_x10000', 0, 10000
  ))
  .addBands(scaleInt16(
    vegetationEdgeMagnitude, 10000,
    'vegetation_edge_magnitude_x10000', 0, 32767
  ))
  .addBands(scaleInt16(
    classHeterogeneity50, 10000,
    'clutter_heterogeneity_50m_x10000', 0, 10000
  ))
  .addBands(scaleInt16(
    roadDistanceFallback, 1, 'ghsl_road_distance_fallback_m',
    0, MAX_DISTANCE_M
  ))
  .addBands(scaleInt16(
    slope10, 100, 'terrain_slope_cdeg_src30m', 0, 9000
  ))
  .addBands(scaleInt16(
    terrainRoughness10, 10,
    'terrain_roughness_std_250m_dm_src30m', 0, 32767
  ))
  .addBands(scaleInt16(
    obstructionProxy, 10000, 'rf_obstruction_proxy_x10000', 0, 10000
  ))
  .addBands(scaleInt16(
    opennessProxy, 10000, 'rf_openness_proxy_x10000', 0, 10000
  ))
  .addBands(scaleInt16(
    canyonDirectionalStrength, 10000,
    'canyon_directional_strength_x10000', 0, 32767
  ));

print('Autonomous morphology base bands', morphologyBase10mI16.bandNames());
exportImage(
  morphologyBase10mI16,
  'BD_RF_MORPHOLOGY_BASE_10M_I16_' + tileId,
  'morphology_base_10m/' + tileId,
  -32768
);

Map.centerObject(tile, 12);
Map.addLayer(
  edgeDensity50,
  {min: 0, max: 0.25, palette: ['ffffff', 'ffcc00', 'cc0000']},
  'Building edge density 50 m', false
);
Map.addLayer(
  obstructionProxy,
  {min: 0, max: 1, palette: ['2c7bb6', 'ffffbf', 'd7191c']},
  'RF obstruction proxy', true
);
Map.addLayer(
  opennessProxy,
  {min: 0, max: 1, palette: ['542788', 'f7f7f7', '1b7837']},
  'RF openness proxy', false
);
