/*
05_gee_canopy_height_model.js

Builds a 10 m canopy-height prediction for one Bangladesh tile using a
Random Forest regression model trained from quality-filtered GEDI L2A rh98
footprints and Sentinel-1, Sentinel-2, Dynamic World, and terrain predictors.

Important: GEDI footprints are approximately 25 m. The 10 m output is a modelled
surface aligned to the project grid; it is not a direct 10 m canopy measurement.
*/

// --------------------------- CONFIGURATION ---------------------------
var TILE_INDEX = 0;
var TILE_SIZE_M = 10000;
var OUTPUT_SCALE_M = 10;
var OUTPUT_CRS_TRANSFORM = [10, 0, 0, 0, -10, 0];
var MODEL_YEAR = 2023;
var TRAINING_YEAR = 2022;
// Train on a complete pre-hibernation year so GEDI labels and annual predictor
// composites describe the same period. Apply that trained relationship to the
// 2023 predictor composite. GEDI Version 2 has no observations from 17 March
// 2023 through 27 April 2024 because the instrument was in hibernation.
var GEDI_LABEL_START = ee.Date.fromYMD(TRAINING_YEAR, 1, 1);
var GEDI_LABEL_END = ee.Date.fromYMD(TRAINING_YEAR + 1, 1, 1);
var MIN_TRAINING_SAMPLES = 500;
var CLOUD_SCORE_THRESHOLD = 0.60;
var TRAINING_SAMPLE_COUNT = 25000;
var RF_TREES = 150;
var RF_SEED = 42;
var PROCESS_BUFFER_M = 500;
var USE_NATIONAL_TRAINING = true;
var LOCAL_TRAINING_BUFFER_M = 150000;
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
var proj10 = ee.Projection(tileCrs, OUTPUT_CRS_TRANSFORM);
var processingGeom = tileGeom.buffer(
  PROCESS_BUFFER_M, 1, ee.Projection(tileCrs)
);
var localTrainingRegion = tileGeom.buffer(
  LOCAL_TRAINING_BUFFER_M, 1, ee.Projection(tileCrs)
).intersection(bangladesh, 1);
var trainingRegion = USE_NATIONAL_TRAINING ? bangladesh : localTrainingRegion;

// --------------------------- HELPERS ---------------------------
function clearS2(region, year) {
  var cloudScore = ee.ImageCollection(
    'GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED'
  );
  return ee.ImageCollection('COPERNICUS/S2_SR_HARMONIZED')
    .filterBounds(region)
    .filterDate(
      ee.Date.fromYMD(year, 1, 1),
      ee.Date.fromYMD(year + 1, 1, 1)
    )
    .filter(ee.Filter.lt('CLOUDY_PIXEL_PERCENTAGE', 85))
    .linkCollection(cloudScore, ['cs_cdf'])
    .map(function(image) {
      var scl = image.select('SCL');
      var good = scl.neq(1).and(scl.neq(3)).and(scl.neq(8))
        .and(scl.neq(9)).and(scl.neq(10)).and(scl.neq(11));
      return image.updateMask(
        good.and(image.select('cs_cdf').gte(CLOUD_SCORE_THRESHOLD))
      ).divide(10000).resample('bilinear');
    });
}

function safeDivide(numerator, denominator) {
  var epsilon = 1e-6;
  var sign = denominator.gte(0).multiply(2).subtract(1);
  var safeDenominator = denominator.where(
    denominator.abs().lt(epsilon), sign.multiply(epsilon)
  );
  return numerator.divide(safeDenominator);
}

function normalizedRatio(first, second, name) {
  return safeDivide(first.subtract(second), first.add(second))
    .clamp(-2, 2)
    .rename(name);
}

function buildPredictors(region, year) {
  var s2 = clearS2(region, year).median();
  var ndvi = normalizedRatio(s2.select('B8'), s2.select('B4'), 'ndvi');
  var ndmi = normalizedRatio(s2.select('B8'), s2.select('B11'), 'ndmi');
  var eviNumerator = s2.select('B8').subtract(s2.select('B4'))
    .multiply(2.5);
  var eviDenominator = s2.select('B8')
    .add(s2.select('B4').multiply(6))
    .subtract(s2.select('B2').multiply(7.5))
    .add(1);
  var evi = safeDivide(eviNumerator, eviDenominator)
    .clamp(-2, 2)
    .rename('evi');

  var s1 = ee.ImageCollection('COPERNICUS/S1_GRD')
    .filterBounds(region)
    .filterDate(
      ee.Date.fromYMD(year, 1, 1),
      ee.Date.fromYMD(year + 1, 1, 1)
    )
    .filter(ee.Filter.eq('instrumentMode', 'IW'))
    .filter(ee.Filter.eq('resolution_meters', 10))
    .filter(ee.Filter.listContains(
      'transmitterReceiverPolarisation', 'VV'
    ))
    .filter(ee.Filter.listContains(
      'transmitterReceiverPolarisation', 'VH'
    ))
    .select(['VV', 'VH'])
    .map(function(image) {
      return image.resample('bilinear');
    })
    .median();
  var vv = s1.select('VV').rename('s1_vv_db');
  var vh = s1.select('VH').rename('s1_vh_db');
  var vvMinusVh = vv.subtract(vh).rename('s1_vv_minus_vh_db');
  var vvLinear = ee.Image.constant(10).pow(vv.divide(10));
  var vhLinear = ee.Image.constant(10).pow(vh.divide(10));
  var rvi = vhLinear.multiply(4)
    .divide(vvLinear.add(vhLinear).max(1e-6))
    .rename('s1_rvi');

  var dw = ee.ImageCollection('GOOGLE/DYNAMICWORLD/V1')
    .filterBounds(region)
    .filterDate(
      ee.Date.fromYMD(year, 1, 1),
      ee.Date.fromYMD(year + 1, 1, 1)
    )
    .select(['trees', 'grass', 'crops', 'shrub_and_scrub', 'built'])
    .map(function(image) {
      return image.resample('bilinear');
    })
    .median();

  var demCollection = ee.ImageCollection('COPERNICUS/DEM/GLO30_2024_1')
    .filterBounds(region).select('DEM')
    .map(function(image) { return image.resample('bilinear'); });
  var demProjection = ee.Image(demCollection.first()).projection();
  var dem = demCollection.mosaic().setDefaultProjection(demProjection)
    .rename('elevation_m');
  var slope = ee.Terrain.slope(dem).resample('bilinear')
    .rename('slope_deg');

  return s2.select([
      'B2', 'B3', 'B4', 'B5', 'B6', 'B7', 'B8', 'B8A', 'B11', 'B12'
    ], [
      's2_blue', 's2_green', 's2_red', 's2_re1', 's2_re2', 's2_re3',
      's2_nir', 's2_nir_narrow', 's2_swir1', 's2_swir2'
    ])
    .addBands(ndvi)
    .addBands(ndmi)
    .addBands(evi)
    .addBands(vv)
    .addBands(vh)
    .addBands(vvMinusVh)
    .addBands(rvi)
    .addBands(dw.select('trees').rename('tree_probability'))
    .addBands(dw.select('grass').rename('grass_probability'))
    .addBands(dw.select('crops').rename('crop_probability'))
    .addBands(dw.select('shrub_and_scrub').rename('shrub_probability'))
    .addBands(dw.select('built').rename('built_probability'))
    .addBands(dem)
    .addBands(slope);
}

function localMean(image, radiusM, name) {
  return image.reduceNeighborhood({
    reducer: ee.Reducer.mean(),
    kernel: ee.Kernel.circle({radius: radiusM, units: 'meters'}),
    skipMasked: true
  }).rename(name);
}

function localStd(image, radiusM, name) {
  return image.reduceNeighborhood({
    reducer: ee.Reducer.stdDev(),
    kernel: ee.Kernel.circle({radius: radiusM, units: 'meters'}),
    skipMasked: true
  }).rename(name);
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

// --------------------------- TRAINING DATA ---------------------------
var predictors = buildPredictors(trainingRegion, TRAINING_YEAR);
var predictorBands = predictors.bandNames();

function maskGedi(image) {
  return image.updateMask(image.select('quality_flag').eq(1))
    .updateMask(image.select('degrade_flag').eq(0))
    .updateMask(image.select('sensitivity').gte(0.90))
    .updateMask(image.select('rh98').gt(0))
    .updateMask(image.select('rh98').lt(80));
}

var gediCollection = ee.ImageCollection(
  'LARSE/GEDI/GEDI02_A_002_MONTHLY'
).filterBounds(trainingRegion)
  .filterDate(GEDI_LABEL_START, GEDI_LABEL_END)
  .map(maskGedi)
  .select('rh98');
var gediImageCount = gediCollection.size().getInfo();
if (gediImageCount === 0) {
  throw new Error(
    'No GEDI images remain after date, region, and quality filtering. '
    + 'Use national training or expand the configured GEDI label window.'
  );
}
print('GEDI training year', TRAINING_YEAR);
print('Canopy prediction year', MODEL_YEAR);
print('GEDI monthly images used', gediImageCount);
var gediNativeProjection = ee.Image(gediCollection.first()).projection();
var gediRh98 = gediCollection.mosaic()
  .setDefaultProjection(gediNativeProjection)
  .rename('rh98');

var trainingImage = predictors.addBands(gediRh98)
  .updateMask(gediRh98.mask());
var training = trainingImage.sample({
  region: trainingRegion,
  scale: 25,
  numPixels: TRAINING_SAMPLE_COUNT,
  seed: RF_SEED,
  dropNulls: true,
  tileScale: 8,
  geometries: false
}).filter(ee.Filter.gt('rh98', 0)).filter(ee.Filter.lt('rh98', 80));

var trainingSampleCount = training.size().getInfo();
if (trainingSampleCount < MIN_TRAINING_SAMPLES) {
  throw new Error(
    'Only ' + trainingSampleCount + ' valid GEDI training samples were found; '
    + 'at least ' + MIN_TRAINING_SAMPLES + ' are required.'
  );
}
print('Canopy model training sample count', trainingSampleCount);
print('Canopy model predictor bands', predictorBands);

var canopyRegressor = ee.Classifier.smileRandomForest(
  RF_TREES,
  null,
  5,
  0.65,
  null,
  RF_SEED
).setOutputMode('REGRESSION').train({
  features: training,
  classProperty: 'rh98',
  inputProperties: predictorBands
});

print('Canopy model information', canopyRegressor.explain());

// --------------------------- TILE PREDICTION ---------------------------
var tilePredictors = buildPredictors(processingGeom, MODEL_YEAR)
  .reproject(proj10)
  .clip(processingGeom);
var rawCanopyHeight = tilePredictors.classify(canopyRegressor)
  .rename('canopy_height_pred_m')
  .clamp(0, 60)
  .reproject(proj10);
var treeProbability = tilePredictors.select('tree_probability')
  .rename('tree_probability');
var canopySupport = treeProbability.gte(0.10)
  .and(tilePredictors.select('ndvi').gte(0.15));
var canopyHeight = rawCanopyHeight.where(canopySupport.not(), 0)
  .rename('canopy_height_pred_m');
var vegetationProbability = tilePredictors.select('tree_probability')
  .add(tilePredictors.select('grass_probability'))
  .add(tilePredictors.select('crop_probability'))
  .add(tilePredictors.select('shrub_probability'))
  .clamp(0, 1)
  .rename('vegetation_probability');
var canopyPresence = canopyHeight.gte(2).and(treeProbability.gte(0.20))
  .rename('canopy_presence').toByte();
var treeDominant = treeProbability.gte(0.50)
  .rename('tree_dominant').toByte();
var canopyMean50 = localMean(canopyHeight, 50, 'canopy_height_mean_50m');
var canopyMean100 = localMean(canopyHeight, 100, 'canopy_height_mean_100m');
var canopyStd50 = localStd(canopyHeight, 50, 'canopy_height_std_50m');
var canopyObstruction = canopyHeight.divide(30).clamp(0, 1)
  .multiply(treeProbability)
  .rename('canopy_obstruction_proxy_0_1');
var vegetationIndex = tilePredictors.select('ndvi').multiply(0.50)
  .add(tilePredictors.select('evi').multiply(0.25))
  .add(vegetationProbability.multiply(0.25))
  .clamp(-1, 1)
  .rename('vegetation_indicator');

var canopyContinuous10mI16 = scaleInt16(
    canopyHeight, 10, 'canopy_height_pred_dm', 0, 600
  )
  .addBands(scaleInt16(
    canopyMean50, 10, 'canopy_height_mean_50m_dm', 0, 600
  ))
  .addBands(scaleInt16(
    canopyMean100, 10, 'canopy_height_mean_100m_dm', 0, 600
  ))
  .addBands(scaleInt16(
    canopyStd50, 10, 'canopy_height_std_50m_dm', 0, 600
  ))
  .addBands(scaleInt16(
    treeProbability, 10000, 'tree_probability_x10000', 0, 10000
  ))
  .addBands(scaleInt16(
    vegetationProbability, 10000,
    'vegetation_probability_x10000', 0, 10000
  ))
  .addBands(scaleInt16(
    canopyObstruction, 10000,
    'canopy_obstruction_proxy_x10000', 0, 10000
  ))
  .addBands(scaleInt16(
    vegetationIndex, 10000,
    'vegetation_indicator_x10000', -10000, 10000
  ));

var canopyClasses10mU8 = canopyPresence.addBands(treeDominant);

exportImage(
  canopyContinuous10mI16,
  'BD_RF_CANOPY_CONTINUOUS_10M_I16_' + tileId,
  'canopy_10m/canopy_continuous_' + MODEL_YEAR + '_' + tileId,
  -32768
);
exportImage(
  canopyClasses10mU8,
  'BD_RF_CANOPY_CLASSES_10M_U8_' + tileId,
  'canopy_10m/canopy_classes_' + MODEL_YEAR + '_' + tileId,
  255
);

Map.centerObject(tile, 12);
Map.addLayer(
  canopyHeight.updateMask(canopyPresence),
  {min: 0, max: 35, palette: ['fff7bc', '7fcdbb', '00441b']},
  'Predicted canopy height 10 m', true
);
Map.addLayer(
  treeProbability,
  {min: 0, max: 1, palette: ['ffffff', '006d2c']},
  'Tree probability', false
);
