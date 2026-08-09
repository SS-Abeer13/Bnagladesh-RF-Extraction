/*
03_gee_export_seasonal_10m.js

Exports Bangladesh seasonal RF-environment features at a uniform 10 m grid.
Seasons:
  dry:          December of previous year through February
  premonsoon:   March through May
  monsoon:      June through September
  postmonsoon:  October through November
*/

// --------------------------- CONFIGURATION ---------------------------
var TARGET_TILE_ID = 'Z46_E0023_N0263';
var TILE_INDEX = 0;
var TILE_SIZE_M = 10000;
var OUTPUT_SCALE_M = 10;
var OUTPUT_CRS_TRANSFORM = [10, 0, 0, 0, -10, 0];
var SEASON_YEAR = 2023;
var CLOUD_SCORE_THRESHOLD = 0.55;
var PROCESS_BUFFER_M = 300;
var DRIVE_FOLDER = 'Bangladesh_RF_v4';
var EXPORT_TO_GCS = false;
var GCS_BUCKET = 'REPLACE_WITH_YOUR_BUCKET';

var EXPORT_SEASONAL_CONTINUOUS_10M_I16 = true;
var EXPORT_SEASONAL_CLASSES_10M_U8 = true;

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

// --------------------------- FAST TILE RESOLUTION ---------------------------
var tileId, tileCrs, tileZone, tileGeom;

if (typeof TARGET_TILE_ID === 'string' && TARGET_TILE_ID.length > 0) {
  tileId = TARGET_TILE_ID;
  var parts = tileId.split('_');
  tileZone = parts[0];
  tileCrs = (tileZone === 'Z45') ? 'EPSG:32645' : 'EPSG:32646';
  var eIndex = parseInt(parts[1].replace('E', ''), 10);
  var nIndex = parseInt(parts[2].replace('N', ''), 10);
  var xMin = eIndex * TILE_SIZE_M;
  var yMin = nIndex * TILE_SIZE_M;
  var xMax = xMin + TILE_SIZE_M;
  var yMax = yMin + TILE_SIZE_M;
  tileGeom = ee.Geometry.Polygon(
    [[[xMin, yMin], [xMax, yMin], [xMax, yMax], [xMin, yMax], [xMin, yMin]]],
    tileCrs,
    false
  );
} else {
  tileId = 'Z46_E0023_N0263';
  tileCrs = 'EPSG:32646';
  tileZone = 'Z46';
  tileGeom = ee.Geometry.Polygon([[[230000, 2630000], [240000, 2630000], [240000, 2640000], [230000, 2640000], [230000, 2630000]]], tileCrs, false);
}

var validRegion = tileGeom.intersection(
  tileZone === 'Z45' ? westRegion : eastRegion, 1
);
var processingGeom = tileGeom.buffer(
  PROCESS_BUFFER_M, 1, ee.Projection(tileCrs)
);
var proj10 = ee.Projection(tileCrs, OUTPUT_CRS_TRANSFORM);

print('Selected tile ID', tileId);

// --------------------------- HELPERS ---------------------------
function getClearS2(start, end) {
  var cloudScore = ee.ImageCollection(
    'GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED'
  );
  return ee.ImageCollection('COPERNICUS/S2_SR_HARMONIZED')
    .filterBounds(processingGeom)
    .filterDate(start, end)
    .filter(ee.Filter.lt('CLOUDY_PIXEL_PERCENTAGE', 90))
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

function getS1(start, end) {
  return ee.ImageCollection('COPERNICUS/S1_GRD')
    .filterBounds(processingGeom)
    .filterDate(start, end)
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
    });
}

function getDynamicWorld(start, end) {
  return ee.ImageCollection('GOOGLE/DYNAMICWORLD/V1')
    .filterBounds(processingGeom)
    .filterDate(start, end)
    .select([
      'water', 'trees', 'grass', 'flooded_vegetation', 'crops',
      'shrub_and_scrub', 'built', 'bare'
    ])
    .map(function(image) {
      return image.resample('bilinear');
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

function addS2Indices(image, suffix) {
  var ndvi = normalizedRatio(
    image.select('B8'), image.select('B4'), 'ndvi_' + suffix
  );
  var ndbi = normalizedRatio(
    image.select('B11'), image.select('B8'), 'ndbi_' + suffix
  );
  var ndmi = normalizedRatio(
    image.select('B8'), image.select('B11'), 'ndmi_' + suffix
  );
  var mndwi = normalizedRatio(
    image.select('B3'), image.select('B11'), 'mndwi_' + suffix
  );
  var bsiNumerator = image.select('B11').add(image.select('B4'))
    .subtract(image.select('B8').add(image.select('B2')));
  var bsiDenominator = image.select('B11').add(image.select('B4'))
    .add(image.select('B8')).add(image.select('B2'));
  var bsi = safeDivide(bsiNumerator, bsiDenominator)
    .clamp(-2, 2).rename('bsi_' + suffix);
  var eviNumerator = image.select('B8').subtract(image.select('B4'))
    .multiply(2.5);
  var eviDenominator = image.select('B8')
    .add(image.select('B4').multiply(6))
    .subtract(image.select('B2').multiply(7.5))
    .add(1);
  var evi = safeDivide(eviNumerator, eviDenominator)
    .clamp(-2, 2).rename('evi_' + suffix);
  return ndvi.addBands(ndbi).addBands(ndmi).addBands(mndwi)
    .addBands(bsi).addBands(evi);
}

function addS1Metrics(image, suffix) {
  var vv = image.select('VV').rename('vv_db_' + suffix);
  var vh = image.select('VH').rename('vh_db_' + suffix);
  var diff = vv.subtract(vh).rename('vv_minus_vh_db_' + suffix);
  var vvLinear = ee.Image.constant(10).pow(vv.divide(10));
  var vhLinear = ee.Image.constant(10).pow(vh.divide(10));
  var rvi = vhLinear.multiply(4)
    .divide(vvLinear.add(vhLinear).max(1e-6))
    .rename('rvi_' + suffix);
  var ratio = vhLinear.divide(vvLinear.max(1e-6))
    .rename('vh_vv_ratio_' + suffix);
  return vv.addBands(vh).addBands(diff).addBands(rvi).addBands(ratio);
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

var seasonDefs = [
  {
    name: 'dry',
    start: ee.Date.fromYMD(SEASON_YEAR - 1, 12, 1),
    end: ee.Date.fromYMD(SEASON_YEAR, 3, 1)
  },
  {
    name: 'premonsoon',
    start: ee.Date.fromYMD(SEASON_YEAR, 3, 1),
    end: ee.Date.fromYMD(SEASON_YEAR, 6, 1)
  },
  {
    name: 'monsoon',
    start: ee.Date.fromYMD(SEASON_YEAR, 6, 1),
    end: ee.Date.fromYMD(SEASON_YEAR, 10, 1)
  },
  {
    name: 'postmonsoon',
    start: ee.Date.fromYMD(SEASON_YEAR, 10, 1),
    end: ee.Date.fromYMD(SEASON_YEAR, 12, 1)
  }
];

var seasonalContinuous10mI16 = null;
var classesU8 = null;
var seasonImages = {};

seasonDefs.forEach(function(definition) {
  var suffix = definition.name + '_' + SEASON_YEAR;
  var s2 = getClearS2(definition.start, definition.end)
    .median().reproject(proj10);
  var s2Metrics = addS2Indices(s2, suffix);

  var s1 = getS1(definition.start, definition.end)
    .median().reproject(proj10);
  var s1Metrics = addS1Metrics(s1, suffix);

  var dw = getDynamicWorld(definition.start, definition.end)
    .median().reproject(proj10);
  var dwMetrics = dw.select('water').rename('dw_water_p_' + suffix)
    .addBands(dw.select('trees').rename('dw_trees_p_' + suffix))
    .addBands(dw.select('flooded_vegetation')
      .rename('dw_flooded_vegetation_p_' + suffix))
    .addBands(dw.select('crops').rename('dw_crops_p_' + suffix))
    .addBands(dw.select('built').rename('dw_built_p_' + suffix));

  var waterClass = dw.select('water').gte(0.50)
    .or(s2Metrics.select('mndwi_' + suffix).gt(0.10))
    .rename('seasonal_water_' + suffix)
    .toByte();
  var floodVegetationClass = dw.select('flooded_vegetation').gte(0.40)
    .rename('seasonal_flooded_vegetation_' + suffix)
    .toByte();

  var seasonScaled = scaleInt16(
      s2Metrics.select('ndvi_' + suffix), 10000,
      'ndvi_' + suffix + '_x10000', -20000, 20000
    )
    .addBands(scaleInt16(
      s2Metrics.select('ndbi_' + suffix), 10000,
      'ndbi_' + suffix + '_x10000', -20000, 20000
    ))
    .addBands(scaleInt16(
      s2Metrics.select('ndmi_' + suffix), 10000,
      'ndmi_' + suffix + '_x10000', -20000, 20000
    ))
    .addBands(scaleInt16(
      s2Metrics.select('mndwi_' + suffix), 10000,
      'mndwi_' + suffix + '_x10000', -20000, 20000
    ))
    .addBands(scaleInt16(
      s2Metrics.select('bsi_' + suffix), 10000,
      'bsi_' + suffix + '_x10000', -20000, 20000
    ))
    .addBands(scaleInt16(
      s2Metrics.select('evi_' + suffix), 10000,
      'evi_' + suffix + '_x10000', -20000, 20000
    ))
    .addBands(scaleInt16(
      s1Metrics.select('vv_db_' + suffix), 100,
      'vv_db_' + suffix + '_x100', -10000, 5000
    ))
    .addBands(scaleInt16(
      s1Metrics.select('vh_db_' + suffix), 100,
      'vh_db_' + suffix + '_x100', -10000, 5000
    ))
    .addBands(scaleInt16(
      s1Metrics.select('vv_minus_vh_db_' + suffix), 100,
      'vv_minus_vh_db_' + suffix + '_x100', -10000, 10000
    ))
    .addBands(scaleInt16(
      s1Metrics.select('rvi_' + suffix), 5000,
      'rvi_' + suffix + '_x5000', 0, 20000
    ))
    .addBands(scaleInt16(
      s1Metrics.select('vh_vv_ratio_' + suffix), 5000,
      'vh_vv_ratio_' + suffix + '_x5000', 0, 30000
    ))
    .addBands(scaleInt16(
      dwMetrics.select('dw_water_p_' + suffix), 10000,
      'dw_water_p_' + suffix + '_x10000', 0, 10000
    ))
    .addBands(scaleInt16(
      dwMetrics.select('dw_trees_p_' + suffix), 10000,
      'dw_trees_p_' + suffix + '_x10000', 0, 10000
    ))
    .addBands(scaleInt16(
      dwMetrics.select('dw_flooded_vegetation_p_' + suffix), 10000,
      'dw_flooded_vegetation_p_' + suffix + '_x10000', 0, 10000
    ))
    .addBands(scaleInt16(
      dwMetrics.select('dw_crops_p_' + suffix), 10000,
      'dw_crops_p_' + suffix + '_x10000', 0, 10000
    ))
    .addBands(scaleInt16(
      dwMetrics.select('dw_built_p_' + suffix), 10000,
      'dw_built_p_' + suffix + '_x10000', 0, 10000
    ));

  seasonalContinuous10mI16 = seasonalContinuous10mI16 === null ?
    seasonScaled : seasonalContinuous10mI16.addBands(seasonScaled);
  var seasonClasses = waterClass.addBands(floodVegetationClass);
  classesU8 = classesU8 === null ? seasonClasses :
    classesU8.addBands(seasonClasses);

  seasonImages[definition.name] = {
    s2: s2Metrics,
    s1: s1Metrics,
    dw: dwMetrics,
    water: waterClass
  };
});

var drySuffix = 'dry_' + SEASON_YEAR;
var monsoonSuffix = 'monsoon_' + SEASON_YEAR;
var ndviSeasonAmplitude = seasonImages.monsoon.s2
  .select('ndvi_' + monsoonSuffix)
  .subtract(seasonImages.dry.s2.select('ndvi_' + drySuffix))
  .rename('ndvi_monsoon_minus_dry_' + SEASON_YEAR);
var ndmiSeasonAmplitude = seasonImages.monsoon.s2
  .select('ndmi_' + monsoonSuffix)
  .subtract(seasonImages.dry.s2.select('ndmi_' + drySuffix))
  .rename('ndmi_monsoon_minus_dry_' + SEASON_YEAR);
var mndwiSeasonAmplitude = seasonImages.monsoon.s2
  .select('mndwi_' + monsoonSuffix)
  .subtract(seasonImages.dry.s2.select('mndwi_' + drySuffix))
  .rename('mndwi_monsoon_minus_dry_' + SEASON_YEAR);
var dwWaterAmplitude = seasonImages.monsoon.dw
  .select('dw_water_p_' + monsoonSuffix)
  .subtract(seasonImages.dry.dw.select('dw_water_p_' + drySuffix))
  .rename('dw_water_monsoon_minus_dry_' + SEASON_YEAR);
var floodExpansion = seasonImages.monsoon.water
  .and(seasonImages.dry.water.not())
  .rename('monsoon_water_expansion_' + SEASON_YEAR)
  .toByte();

seasonalContinuous10mI16 = seasonalContinuous10mI16
  .addBands(scaleInt16(
    ndviSeasonAmplitude, 10000,
    'ndvi_monsoon_minus_dry_' + SEASON_YEAR + '_x10000',
    -20000, 20000
  ))
  .addBands(scaleInt16(
    ndmiSeasonAmplitude, 10000,
    'ndmi_monsoon_minus_dry_' + SEASON_YEAR + '_x10000',
    -20000, 20000
  ))
  .addBands(scaleInt16(
    mndwiSeasonAmplitude, 10000,
    'mndwi_monsoon_minus_dry_' + SEASON_YEAR + '_x10000',
    -20000, 20000
  ))
  .addBands(scaleInt16(
    dwWaterAmplitude, 10000,
    'dw_water_monsoon_minus_dry_' + SEASON_YEAR + '_x10000',
    -10000, 10000
  ));
classesU8 = classesU8.addBands(floodExpansion);

print('Seasonal continuous bands', seasonalContinuous10mI16.bandNames());
print('Seasonal class bands', classesU8.bandNames());

if (EXPORT_SEASONAL_CONTINUOUS_10M_I16) {
  exportImage(
    seasonalContinuous10mI16,
    'BD_RF_SEASONAL_CONTINUOUS_10M_I16_' + tileId,
    'seasonal_10m/seasonal_continuous_' + SEASON_YEAR + '_' + tileId,
    -32768
  );
}

if (EXPORT_SEASONAL_CLASSES_10M_U8) {
  exportImage(
    classesU8.toUint8(),
    'BD_RF_SEASONAL_CLASSES_10M_U8_' + tileId,
    'seasonal_10m/seasonal_classes_' + SEASON_YEAR + '_' + tileId,
    255
  );
}

Map.centerObject(tile, 12);
Map.addLayer(
  seasonImages.dry.s2.select('ndvi_' + drySuffix),
  {min: -0.2, max: 0.9, palette: ['7f3b08', 'f7f7f7', '1b7837']},
  'Dry NDVI', false
);
Map.addLayer(
  seasonImages.monsoon.water.selfMask(),
  {palette: ['0066ff']},
  'Monsoon water', true
);
Map.addLayer(
  floodExpansion.selfMask(),
  {palette: ['00ffff']},
  'Monsoon water expansion', false
);
