/*
02_gee_export_rf_tile.js

Exports one Bangladesh RF-environment tile at a uniform 10 m output resolution.

Source-resolution policy:
  - Open Buildings polygons/temporal rasters are aggregated to 10 m.
  - Dynamic World, Sentinel-1, Sentinel-2, GHSL and WorldCover remain 10 m.
  - Copernicus DEM terrain derivatives are calculated at 30 m and then aligned
    to the 10 m tile grid. This does not create new terrain detail.

Compact outputs:
  A. building_masks_10m_u8
  B. building_core_10m_u16
  C. building_morph_10m_u16
  D. clutter_classes_10m_u8
  E. clutter_continuous_10m_i16
  F. terrain_10m_i16
*/

// --------------------------- CONFIGURATION ---------------------------
// Specify your target tile ID directly (e.g., 'Z46_E0023_N0263' for Central Dhaka) to export instantly without browser lag
var TARGET_TILE_ID = 'Z46_E0023_N0263';
var TILE_INDEX = 0;
var TILE_SIZE_M = 10000;
var OUTPUT_SCALE_M = 10;
var OUTPUT_CRS_TRANSFORM = [10, 0, 0, 0, -10, 0];
var BUILDING_WORK_SCALE_M = 4;
var BUILDING_CRS_TRANSFORM = [4, 0, 0, 0, -4, 0];

var CORE_YEAR = 2023;
var UPDATE_YEAR = 2024;
var BUILDING_CONF_LOW = 0.70;
var BUILDING_CONF_HIGH = 0.75;
var TEMPORAL_PRESENCE_THRESHOLD = 0.25;
var CLOUD_SCORE_THRESHOLD = 0.60;
var PROCESS_BUFFER_M = 500;
var WATER_DISTANCE_MAX_M = 30000;

var EXPORT_BUILDING_MASKS_10M_U8 = true;
var EXPORT_BUILDING_CORE_10M_U16 = true;
var EXPORT_BUILDING_MORPH_10M_U16 = true;
var EXPORT_CLUTTER_CLASSES_10M_U8 = true;
var EXPORT_CLUTTER_CONTINUOUS_10M_I16 = true;
var EXPORT_TERRAIN_10M_I16 = true;

var EXPORT_TO_GCS = false;
var GCS_BUCKET = 'REPLACE_WITH_YOUR_BUCKET';
// Target Drive Folder URL: https://drive.google.com/drive/folders/1z5q4twUeCr4x0G56aLfIVHUKJ2st3OhK
var DRIVE_FOLDER = 'Bangladesh_RF_v4';

var bangladesh = ee.FeatureCollection('FAO/GAUL/2015/level0')
  .filter(ee.Filter.eq('ADM0_NAME', 'Bangladesh'))
  .geometry();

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
  // Fallback to metric grid
  function makeMetricGrid(region, crs, cellSizeM, zoneName) {
    var cellProjection = ee.Projection(crs, [cellSizeM, 0, 0, 0, -cellSizeM, 0]);
    var cells = region.coveringGrid(cellProjection);
    return cells.map(function(feature) {
      var geometry = feature.geometry().transform(crs, 1);
      var centroid = geometry.centroid(1);
      var coordinates = centroid.coordinates();
      var eIdx = ee.Number(coordinates.get(0)).divide(cellSizeM).floor();
      var nIdx = ee.Number(coordinates.get(1)).divide(cellSizeM).floor();
      var tId = ee.String(zoneName).cat('_E').cat(eIdx.format('%04d')).cat('_N').cat(nIdx.format('%04d'));
      return ee.Feature(geometry).set({ tile_id: tId, zone: zoneName, tile_crs: crs });
    });
  }
  var grid = makeMetricGrid(westRegion, 'EPSG:32645', TILE_SIZE_M, 'Z45')
    .merge(makeMetricGrid(eastRegion, 'EPSG:32646', TILE_SIZE_M, 'Z46'));
  var tile = ee.Feature(grid.toList(1, TILE_INDEX).get(0));
  tileGeom = tile.geometry();
  tileId = TILE_INDEX.toString();
  tileCrs = 'EPSG:32646';
  tileZone = 'Z46';
}

var validRegion = tileGeom;
var processingGeom = tileGeom.buffer(PROCESS_BUFFER_M);
// Distance-to-water is capped at 30 km, so coastal/ocean targets must be
// requested over the full search radius rather than the 500 m general halo.
var waterSearchGeom = tileGeom.buffer(WATER_DISTANCE_MAX_M + OUTPUT_SCALE_M);
var proj4 = ee.Projection(tileCrs, BUILDING_CRS_TRANSFORM);
var proj10 = ee.Projection(tileCrs, OUTPUT_CRS_TRANSFORM);
var proj30 = ee.Projection(tileCrs, [30, 0, 0, 0, -30, 0]);

print('Selected tile ID', tileId);
print('Output CRS', tileCrs);
print('Output scale (m)', OUTPUT_SCALE_M);

// --------------------------- HELPERS ---------------------------
function circleKernel(radiusM) {
  return ee.Kernel.circle({
    radius: radiusM,
    units: 'meters',
    normalize: false
  });
}

function localMean(image, radiusM, name) {
  return image.reduceNeighborhood({
    reducer: ee.Reducer.mean(),
    kernel: circleKernel(radiusM),
    skipMasked: true
  }).rename(name);
}

function localSum(image, radiusM, name) {
  return image.reduceNeighborhood({
    reducer: ee.Reducer.sum(),
    kernel: circleKernel(radiusM),
    skipMasked: true
  }).rename(name);
}

function localP90(image, radiusM, name) {
  return image.reduceNeighborhood({
    reducer: ee.Reducer.percentile([90]),
    kernel: circleKernel(radiusM),
    skipMasked: true
  }).rename(name);
}

function localStdDev(image, radiusM, name) {
  return image.reduceNeighborhood({
    reducer: ee.Reducer.stdDev(),
    kernel: circleKernel(radiusM),
    skipMasked: true
  }).rename(name);
}

function localMin(image, radiusM, name) {
  return image.reduceNeighborhood({
    reducer: ee.Reducer.min(),
    kernel: circleKernel(radiusM),
    skipMasked: true
  }).rename(name);
}

function localMax(image, radiusM, name) {
  return image.reduceNeighborhood({
    reducer: ee.Reducer.max(),
    kernel: circleKernel(radiusM),
    skipMasked: true
  }).rename(name);
}

function aggregate4To10(image, reducer, name) {
  return image
    .setDefaultProjection(proj4)
    .reduceResolution({
      reducer: reducer,
      bestEffort: false,
      maxPixels: 64
    })
    .reproject(proj10)
    .rename(name)
    .clip(processingGeom);
}

function aggregateNativeTo10(image, reducer, name) {
  return image.reduceResolution({
      reducer: reducer,
      bestEffort: false,
      maxPixels: 4096
    })
    .reproject(proj10)
    .rename(name)
    .clip(processingGeom);
}

function alignContinuous10(image, name) {
  return image.resample('bilinear').reproject(proj10).rename(name);
}

// Preserve extensive per-cell area quantities when changing projection. Convert
// square metres per source cell to a built fraction, aggregate that fraction by
// overlap-weighted mean, then multiply by the 100 m2 target-cell area.
function alignExtensiveArea10(image, name) {
  var sourceProjection = image.projection();
  var sourcePixelArea = ee.Image.pixelArea().reproject(sourceProjection);
  var sourceFraction = image.toFloat().divide(sourcePixelArea);
  var targetFraction = sourceFraction.reduceResolution({
    reducer: ee.Reducer.mean(),
    bestEffort: false,
    maxPixels: 64
  }).reproject(proj10);
  var targetPixelArea = ee.Image.pixelArea().reproject(proj10);
  return targetFraction.multiply(targetPixelArea).rename(name);
}

function alignCategorical10(image, name) {
  return image.reproject(proj10).rename(name);
}

function alignComputedTerrain10(image, name) {
  return image.resample('bilinear').reproject(proj10).rename(name);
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

function getClearS2Collection(start, end) {
  var cloudScore = ee.ImageCollection(
    'GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED'
  );

  return ee.ImageCollection('COPERNICUS/S2_SR_HARMONIZED')
    .filterBounds(processingGeom)
    .filterDate(start, end)
    .filter(ee.Filter.lt('CLOUDY_PIXEL_PERCENTAGE', 85))
    .linkCollection(cloudScore, ['cs_cdf'])
    .map(function(image) {
      var scl = image.select('SCL');
      var sclGood = scl.neq(1)
        .and(scl.neq(3))
        .and(scl.neq(8))
        .and(scl.neq(9))
        .and(scl.neq(10))
        .and(scl.neq(11));
      var clear = image.select('cs_cdf').gte(CLOUD_SCORE_THRESHOLD);
      return image.updateMask(sclGood.and(clear))
        .divide(10000)
        .resample('bilinear');
    });
}

function dynamicWorldComposite(year) {
  var start = ee.Date.fromYMD(year, 1, 1);
  var end = start.advance(1, 'year');
  var bands = [
    'water', 'trees', 'grass', 'flooded_vegetation', 'crops',
    'shrub_and_scrub', 'built', 'bare', 'snow_and_ice'
  ];
  var dwColl = ee.ImageCollection('GOOGLE/DYNAMICWORLD/V1')
    .filterBounds(processingGeom)
    .filterDate(start, end);
  var probabilities = dwColl.select(bands)
    .map(function(image) {
      return image.resample('bilinear');
    })
    .median()
    .unmask(0);
  var label = dwColl.select('label')
    .mode()
    .unmask(0)
    .rename('dw_label_' + year)
    .toByte();
  return probabilities.addBands(label);
}

function driveSafePrefix(prefix) {
  return prefix.replace(/\//g, '_');
}

function exportTypedImage(
  image, description, prefix, region, crs, scale, noData
) {
  var prepared = image.clip(validRegion).unmask(noData, false);
  var formatOptions = {cloudOptimized: true, noData: noData};

  if (EXPORT_TO_GCS) {
    Export.image.toCloudStorage({
      image: prepared,
      description: description,
      bucket: GCS_BUCKET,
      fileNamePrefix: prefix,
      region: region,
      crs: crs,
      crsTransform: [scale, 0, 0, 0, -scale, 0],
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
      region: region,
      crs: crs,
      crsTransform: [scale, 0, 0, 0, -scale, 0],
      maxPixels: 1e13,
      fileFormat: 'GeoTIFF',
      formatOptions: formatOptions
    });
  }
}

function scaleUInt16(image, multiplier, name, maximum) {
  var upper = maximum === undefined ? 65534 : maximum;
  return image.multiply(multiplier).round().clamp(0, upper)
    .rename(name).toUint16();
}

function scaleInt16(image, multiplier, name, minimum, maximum) {
  var lower = minimum === undefined ? -32767 : minimum;
  var upper = maximum === undefined ? 32767 : maximum;
  return image.multiply(multiplier).round().clamp(lower, upper)
    .rename(name).toInt16();
}

function countToDensityPerHa(countImage, radiusM, name) {
  // Divide by the exact discrete 10 m kernel support represented in the sum,
  // rather than the continuous pi*r^2 approximation (noticeable at 20 m).
  var neighborhoodAreaM2 = ee.Image.pixelArea()
    .reproject(proj10)
    .reduceNeighborhood({
      reducer: ee.Reducer.sum(),
      kernel: circleKernel(radiusM),
      skipMasked: true
    });
  return countImage.divide(neighborhoodAreaM2)
    .multiply(10000)
    .rename(name)
    .toFloat();
}

// --------------------------- BUILDINGS: 10 m OUTPUT ---------------------------
var openBuildings = ee.FeatureCollection(
  'GOOGLE/Research/open-buildings/v3/polygons'
).filterBounds(processingGeom);

var buildings70 = openBuildings.filter(
  ee.Filter.gte('confidence', BUILDING_CONF_LOW)
);
var buildings75 = openBuildings.filter(
  ee.Filter.gte('confidence', BUILDING_CONF_HIGH)
);

var footprint70_4m = ee.Image.constant(0).byte()
  .setDefaultProjection(proj4)
  .paint(buildings70, 1)
  .rename('bldg_mask_conf070_4m')
  .reproject(proj4)
  .clip(processingGeom);
var footprint75_4m = ee.Image.constant(0).byte()
  .setDefaultProjection(proj4)
  .paint(buildings75, 1)
  .rename('bldg_mask_conf075_4m')
  .reproject(proj4)
  .clip(processingGeom);

var footprint70 = aggregate4To10(
  footprint70_4m.toFloat(), ee.Reducer.max(), 'bldg_mask_conf070'
).toByte();
var footprint75 = aggregate4To10(
  footprint75_4m.toFloat(), ee.Reducer.max(), 'bldg_mask_conf075'
).toByte();
var footprintCoverage10 = aggregate4To10(
  footprint70_4m.toFloat(), ee.Reducer.mean(), 'bldg_coverage_cell_10m'
).toFloat();

var temporalRawCollection = ee.ImageCollection(
  'GOOGLE/Research/open-buildings-temporal/v1'
).filterBounds(processingGeom)
  .filterDate(
    ee.Date.fromYMD(CORE_YEAR, 1, 1),
    ee.Date.fromYMD(CORE_YEAR + 1, 1, 1)
  );

// Presence and height are continuous model outputs, so mark each source tile
// for bilinear resampling before mosaicking. Fractional count is extensive and
// must not be bilinearly interpolated before summation.
var temporalContinuousCollection = temporalRawCollection.map(function(image) {
  return image.select(['building_presence', 'building_height'])
    .resample('bilinear');
});
var continuousNativeProjection = ee.Image(
  temporalContinuousCollection.first()
).select('building_presence').projection();
var temporalContinuous = temporalContinuousCollection.mosaic()
  .setDefaultProjection(continuousNativeProjection)
  .clip(processingGeom);

var countNativeProjection = ee.Image(temporalRawCollection.first())
  .select('building_fractional_count').projection();
var fractionalCountNative = temporalRawCollection
  .select('building_fractional_count')
  .mosaic()
  .setDefaultProjection(countNativeProjection)
  .toFloat()
  .clip(processingGeom);

var presence4 = temporalContinuous.select('building_presence')
  .toFloat().reproject(proj4);
var height4 = temporalContinuous.select('building_height')
  .toFloat().reproject(proj4);

var presenceMean10 = aggregate4To10(
  presence4, ee.Reducer.mean(), 'bldg_presence_mean_' + CORE_YEAR
);
var presenceMax10 = aggregate4To10(
  presence4, ee.Reducer.max(), 'bldg_presence_max_' + CORE_YEAR
);
var fractionalCount10 = aggregateNativeTo10(
  fractionalCountNative,
  ee.Reducer.sum(),
  'bldg_fractional_count_' + CORE_YEAR
);

var heightValid4 = footprint70_4m.eq(1)
  .and(presence4.gte(TEMPORAL_PRESENCE_THRESHOLD))
  .and(height4.gt(1));
var heightValid10 = aggregate4To10(
  heightValid4.toFloat(), ee.Reducer.max(), 'bldg_height_valid_' + CORE_YEAR
).toByte();
var heightMean10 = aggregate4To10(
  height4.updateMask(heightValid4),
  ee.Reducer.mean(),
  'bldg_height_mean_cell_m_' + CORE_YEAR
).unmask(0);
var heightMax10 = aggregate4To10(
  height4.updateMask(heightValid4),
  ee.Reducer.max(),
  'bldg_height_max_cell_m_' + CORE_YEAR
).unmask(0);
var heightFootprintMean10 = heightMean10.multiply(footprintCoverage10)
  .rename('bldg_height_x_coverage_cell_' + CORE_YEAR);

var centroidCount10 = buildings70.map(function(feature) {
  return ee.Feature(feature.geometry().centroid(1), {one: 1});
}).reduceToImage(['one'], ee.Reducer.sum())
  .unmask(0)
  .toFloat()
  .setDefaultProjection(proj10)
  .reproject(proj10)
  .rename('bldg_centroid_count_cell_10m')
  .clip(processingGeom);

var coverage20 = localMean(footprintCoverage10, 20, 'bldg_coverage_20m');
var coverage50 = localMean(footprintCoverage10, 50, 'bldg_coverage_50m');
var coverage100 = localMean(footprintCoverage10, 100, 'bldg_coverage_100m');
var coverage250 = localMean(footprintCoverage10, 250, 'bldg_coverage_250m');

var count20 = localSum(centroidCount10, 20, 'bldg_count_20m');
var count50 = localSum(centroidCount10, 50, 'bldg_count_50m');
var count100 = localSum(centroidCount10, 100, 'bldg_count_100m');
var count250 = localSum(centroidCount10, 250, 'bldg_count_250m');

var density20 = countToDensityPerHa(count20, 20, 'bldg_density_per_ha_20m');
var density50 = countToDensityPerHa(count50, 50, 'bldg_density_per_ha_50m');
var density100 = countToDensityPerHa(count100, 100, 'bldg_density_per_ha_100m');
var density250 = countToDensityPerHa(count250, 250, 'bldg_density_per_ha_250m');

var temporalCount20 = localSum(
  fractionalCount10, 20, 'temporal_bldg_count_20m'
);
var temporalCount50 = localSum(
  fractionalCount10, 50, 'temporal_bldg_count_50m'
);
var temporalCount100 = localSum(
  fractionalCount10, 100, 'temporal_bldg_count_100m'
);
var temporalCount250 = localSum(
  fractionalCount10, 250, 'temporal_bldg_count_250m'
);

var heightForNeighborhood = heightMean10.updateMask(heightValid10.eq(1));
var neighborhoodHeightMean50 = localMean(
  heightForNeighborhood, 50, 'bldg_height_mean_50m'
).unmask(0);
var neighborhoodHeightP9050 = localP90(
  heightForNeighborhood, 50, 'bldg_height_p90_50m'
).unmask(0);
var neighborhoodHeightStd50 = localStdDev(
  heightForNeighborhood, 50, 'bldg_height_std_50m'
).unmask(0);
var buildingVolumeProxy50 = localMean(
  heightFootprintMean10.unmask(0), 50, 'bldg_volume_proxy_50m'
).unmask(0);
var urbanCanyonProxy50 = coverage50.multiply(neighborhoodHeightP9050)
  .rename('urban_canyon_proxy_50m');

var buildingMasks10mU8 = footprint70.toUint8()
  .addBands(footprint75.toUint8())
  .addBands(heightValid10.toUint8());

var buildingCore10mU16 = scaleUInt16(
    footprintCoverage10, 10000, 'bldg_coverage_cell_10m_x10000'
  )
  .addBands(scaleUInt16(
    presenceMean10, 10000, 'bldg_presence_mean_' + CORE_YEAR + '_x10000'
  ))
  .addBands(scaleUInt16(
    presenceMax10, 10000, 'bldg_presence_max_' + CORE_YEAR + '_x10000'
  ))
  .addBands(scaleUInt16(
    fractionalCount10, 100,
    'bldg_fractional_count_' + CORE_YEAR + '_x100'
  ))
  .addBands(scaleUInt16(
    heightMean10, 10, 'bldg_height_mean_cell_dm_' + CORE_YEAR
  ))
  .addBands(scaleUInt16(
    heightMax10, 10, 'bldg_height_max_cell_dm_' + CORE_YEAR
  ))
  .addBands(scaleUInt16(
    heightFootprintMean10, 10,
    'bldg_height_x_coverage_cell_dm_' + CORE_YEAR
  ))
  .addBands(scaleUInt16(
    centroidCount10, 1, 'bldg_centroid_count_cell_10m'
  ));

var buildingMorph10mU16 = scaleUInt16(
    coverage20, 10000, 'bldg_coverage_20m_x10000'
  )
  .addBands(scaleUInt16(
    coverage50, 10000, 'bldg_coverage_50m_x10000'
  ))
  .addBands(scaleUInt16(
    coverage100, 10000, 'bldg_coverage_100m_x10000'
  ))
  .addBands(scaleUInt16(
    coverage250, 10000, 'bldg_coverage_250m_x10000'
  ))
  .addBands(scaleUInt16(count20, 1, 'bldg_count_20m'))
  .addBands(scaleUInt16(count50, 1, 'bldg_count_50m'))
  .addBands(scaleUInt16(count100, 1, 'bldg_count_100m'))
  .addBands(scaleUInt16(count250, 1, 'bldg_count_250m'))
  .addBands(scaleUInt16(
    density20, 10, 'bldg_density_per_ha_20m_x10'
  ))
  .addBands(scaleUInt16(
    density50, 10, 'bldg_density_per_ha_50m_x10'
  ))
  .addBands(scaleUInt16(
    density100, 10, 'bldg_density_per_ha_100m_x10'
  ))
  .addBands(scaleUInt16(
    density250, 10, 'bldg_density_per_ha_250m_x10'
  ))
  .addBands(scaleUInt16(
    temporalCount20, 10, 'temporal_bldg_count_20m_x10'
  ))
  .addBands(scaleUInt16(
    temporalCount50, 10, 'temporal_bldg_count_50m_x10'
  ))
  .addBands(scaleUInt16(
    temporalCount100, 10, 'temporal_bldg_count_100m_x10'
  ))
  .addBands(scaleUInt16(
    temporalCount250, 10, 'temporal_bldg_count_250m_x10'
  ))
  .addBands(scaleUInt16(
    neighborhoodHeightMean50, 10, 'bldg_height_mean_50m_dm'
  ))
  .addBands(scaleUInt16(
    neighborhoodHeightP9050, 10, 'bldg_height_p90_50m_dm'
  ))
  .addBands(scaleUInt16(
    neighborhoodHeightStd50, 10, 'bldg_height_std_50m_dm'
  ))
  .addBands(scaleUInt16(
    buildingVolumeProxy50, 10, 'bldg_volume_proxy_50m_x10'
  ))
  .addBands(scaleUInt16(
    urbanCanyonProxy50, 10, 'urban_canyon_proxy_50m_x10'
  ));

// --------------------------- CLUTTER / HYDROLOGY / SETTLEMENT ---------------------------
var dwCore = dynamicWorldComposite(CORE_YEAR);
var dwUpdate = dynamicWorldComposite(UPDATE_YEAR);
var dwCoreLabel = dwCore.select('dw_label_' + CORE_YEAR);
var dwUpdateLabel = dwUpdate.select('dw_label_' + UPDATE_YEAR);

var rfClutterClass = dwCoreLabel.remap(
  [0, 1, 2, 3, 4, 5, 6, 7, 8],
  [0, 4, 1, 2, 1, 2, 5, 0, 0]
).rename('rf_clutter_class').toByte();

var worldCover = ee.ImageCollection('ESA/WorldCover/v200')
  .first().select('Map').reproject(proj10);
var worldCoverBuilt = worldCover.eq(50)
  .rename('worldcover_built_2021').toByte();

var ghslCharacteristics = ee.Image(
  'JRC/GHSL/P2023A/GHS_BUILT_C/2018'
).select('built_characteristics').reproject(proj10)
  .rename('ghsl_built_characteristics_2018');
var ghslRoad = ghslCharacteristics.eq(5)
  .rename('ghsl_road_surface_fallback_2018').toByte();
var ghslBuiltSurface = alignExtensiveArea10(
  ee.Image('JRC/GHSL/P2023A/GHS_BUILT_S_10m/2018')
    .select('built_surface'),
  'ghsl_built_surface_m2_2018'
);
var ghslNonResidential = ee.Image(
  'JRC/GHSL/P2023A/GHS_BUILT_S_10m/2018'
).select('built_surface_nres').reproject(proj10)
  .rename('ghsl_nonresidential_2018').toByte();

var surfaceWater = ee.Image('JRC/GSW1_4/GlobalSurfaceWater');
var waterOccurrence = alignContinuous10(
  surfaceWater.select('occurrence').unmask(0), 'surface_water_occurrence_pct'
);
var waterSeasonality = alignContinuous10(
  surfaceWater.select('seasonality').unmask(0), 'surface_water_seasonality_months'
);
// JRC Global Surface Water excludes ocean pixels. Build a dedicated Dynamic
// World water composite over the complete 30 km search halo so distance-to-
// water recognizes the Bay of Bengal even when the nearest ocean pixel lies
// well beyond the general 500 m processing halo.
var dwWaterForDistance = ee.ImageCollection('GOOGLE/DYNAMICWORLD/V1')
  .filterBounds(waterSearchGeom)
  .filterDate(
    ee.Date.fromYMD(CORE_YEAR, 1, 1),
    ee.Date.fromYMD(CORE_YEAR + 1, 1, 1)
  )
  .select('water')
  .map(function(image) { return image.resample('bilinear'); })
  .median()
  .reproject(proj10)
  .rename('dw_water_for_distance');
var waterTarget = waterOccurrence.gte(10)
  .or(waterSeasonality.gt(0))
  .or(dwWaterForDistance.gte(0.50))
  .rename('water_target').toByte();
var distanceToWater = waterTarget.fastDistanceTransform(3000)
  .sqrt()
  .multiply(10)
  .unmask(WATER_DISTANCE_MAX_M)
  .clamp(0, WATER_DISTANCE_MAX_M)
  .rename('distance_to_water_m');

var s2Core = getClearS2Collection(
  ee.Date.fromYMD(CORE_YEAR, 1, 1),
  ee.Date.fromYMD(CORE_YEAR + 1, 1, 1)
).median();

var ndvi = normalizedRatio(
  s2Core.select('B8'), s2Core.select('B4'), 's2_ndvi_' + CORE_YEAR
);
var ndbi = normalizedRatio(
  s2Core.select('B11'), s2Core.select('B8'), 's2_ndbi_' + CORE_YEAR
);
var ndmi = normalizedRatio(
  s2Core.select('B8'), s2Core.select('B11'), 's2_ndmi_' + CORE_YEAR
);
var mndwi = normalizedRatio(
  s2Core.select('B3'), s2Core.select('B11'), 's2_mndwi_' + CORE_YEAR
);
var bsiNumerator = s2Core.select('B11').add(s2Core.select('B4'))
  .subtract(s2Core.select('B8').add(s2Core.select('B2')));
var bsiDenominator = s2Core.select('B11').add(s2Core.select('B4'))
  .add(s2Core.select('B8')).add(s2Core.select('B2'));
var bsi = safeDivide(bsiNumerator, bsiDenominator)
  .clamp(-2, 2).rename('s2_bsi_' + CORE_YEAR);
var eviNumerator = s2Core.select('B8').subtract(s2Core.select('B4'))
  .multiply(2.5);
var eviDenominator = s2Core.select('B8')
  .add(s2Core.select('B4').multiply(6))
  .subtract(s2Core.select('B2').multiply(7.5))
  .add(1);
var evi = safeDivide(eviNumerator, eviDenominator)
  .clamp(-2, 2).rename('s2_evi_' + CORE_YEAR);

var s2Update = getClearS2Collection(
  ee.Date.fromYMD(UPDATE_YEAR, 1, 1),
  ee.Date.fromYMD(UPDATE_YEAR + 1, 1, 1)
).median();
var ndbiUpdate = normalizedRatio(
  s2Update.select('B11'), s2Update.select('B8'),
  's2_ndbi_' + UPDATE_YEAR
);

var s1 = ee.ImageCollection('COPERNICUS/S1_GRD')
  .filterBounds(processingGeom)
  .filterDate(
    ee.Date.fromYMD(CORE_YEAR, 1, 1),
    ee.Date.fromYMD(CORE_YEAR + 1, 1, 1)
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

var s1Vv = s1.select('VV').rename('s1_vv_db_' + CORE_YEAR);
var s1Vh = s1.select('VH').rename('s1_vh_db_' + CORE_YEAR);
var s1Diff = s1Vv.subtract(s1Vh)
  .rename('s1_vv_minus_vh_db_' + CORE_YEAR);
var s1VvLinear = ee.Image.constant(10).pow(s1Vv.divide(10));
var s1VhLinear = ee.Image.constant(10).pow(s1Vh.divide(10));
var s1Rvi = s1VhLinear.multiply(4)
  .divide(s1VvLinear.add(s1VhLinear).max(1e-6))
  .rename('s1_rvi_' + CORE_YEAR);
var s1VhVvRatio = s1VhLinear.divide(s1VvLinear.max(1e-6))
  .rename('s1_vh_vv_ratio_' + CORE_YEAR);

var newBuiltCandidate = dwUpdate.select('built').gt(0.60)
  .and(dwCore.select('built').lt(0.40))
  .and(ndbiUpdate.gt(0))
  .and(footprint70.not())
  .rename('new_built_candidate_' + UPDATE_YEAR + '_vs_' + CORE_YEAR)
  .toByte();

var clutterClasses10mU8 = dwCoreLabel.toUint8()
  .addBands(dwUpdateLabel.toUint8())
  .addBands(rfClutterClass.toUint8())
  .addBands(worldCoverBuilt.toUint8())
  .addBands(ghslCharacteristics.clamp(0, 255).toUint8())
  .addBands(ghslRoad.toUint8())
  .addBands(ghslNonResidential.toUint8())
  .addBands(waterOccurrence.round().clamp(0, 100).toUint8())
  .addBands(waterSeasonality.round().clamp(0, 12).toUint8())
  .addBands(newBuiltCandidate.toUint8());

var clutterContinuous10mI16 = scaleInt16(
    dwCore.select('water'), 10000, 'dw_water_p_' + CORE_YEAR + '_x10000'
  )
  .addBands(scaleInt16(
    dwCore.select('trees'), 10000, 'dw_trees_p_' + CORE_YEAR + '_x10000'
  ))
  .addBands(scaleInt16(
    dwCore.select('grass'), 10000, 'dw_grass_p_' + CORE_YEAR + '_x10000'
  ))
  .addBands(scaleInt16(
    dwCore.select('flooded_vegetation'), 10000,
    'dw_flooded_vegetation_p_' + CORE_YEAR + '_x10000'
  ))
  .addBands(scaleInt16(
    dwCore.select('crops'), 10000, 'dw_crops_p_' + CORE_YEAR + '_x10000'
  ))
  .addBands(scaleInt16(
    dwCore.select('shrub_and_scrub'), 10000,
    'dw_shrub_p_' + CORE_YEAR + '_x10000'
  ))
  .addBands(scaleInt16(
    dwCore.select('built'), 10000, 'dw_built_p_' + CORE_YEAR + '_x10000'
  ))
  .addBands(scaleInt16(
    dwCore.select('bare'), 10000, 'dw_bare_p_' + CORE_YEAR + '_x10000'
  ))
  .addBands(scaleInt16(
    dwUpdate.select('built'), 10000,
    'dw_built_p_' + UPDATE_YEAR + '_x10000'
  ))
  .addBands(scaleInt16(
    ndvi, 10000, 's2_ndvi_' + CORE_YEAR + '_x10000', -20000, 20000
  ))
  .addBands(scaleInt16(
    ndbi, 10000, 's2_ndbi_' + CORE_YEAR + '_x10000', -20000, 20000
  ))
  .addBands(scaleInt16(
    ndmi, 10000, 's2_ndmi_' + CORE_YEAR + '_x10000', -20000, 20000
  ))
  .addBands(scaleInt16(
    mndwi, 10000, 's2_mndwi_' + CORE_YEAR + '_x10000', -20000, 20000
  ))
  .addBands(scaleInt16(
    bsi, 10000, 's2_bsi_' + CORE_YEAR + '_x10000', -20000, 20000
  ))
  .addBands(scaleInt16(
    evi, 10000, 's2_evi_' + CORE_YEAR + '_x10000', -20000, 20000
  ))
  .addBands(scaleInt16(
    s1Vv, 100, 's1_vv_db_' + CORE_YEAR + '_x100', -10000, 5000
  ))
  .addBands(scaleInt16(
    s1Vh, 100, 's1_vh_db_' + CORE_YEAR + '_x100', -10000, 5000
  ))
  .addBands(scaleInt16(
    s1Diff, 100, 's1_vv_minus_vh_db_' + CORE_YEAR + '_x100',
    -10000, 10000
  ))
  .addBands(scaleInt16(
    s1Rvi, 5000, 's1_rvi_' + CORE_YEAR + '_x5000', 0, 20000
  ))
  .addBands(scaleInt16(
    s1VhVvRatio, 5000,
    's1_vh_vv_ratio_' + CORE_YEAR + '_x5000', 0, 30000
  ))
  .addBands(scaleInt16(
    ghslBuiltSurface, 100, 'ghsl_built_surface_m2_2018_x100', 0, 10000
  ))
  .addBands(scaleInt16(
    distanceToWater, 1, 'distance_to_water_m', 0, 30000
  ));

// --------------------------- TERRAIN: SOURCE 30 m, OUTPUT 10 m ---------------------------
var demCollection = ee.ImageCollection('COPERNICUS/DEM/GLO30_2024_1')
  .filterBounds(processingGeom)
  .select('DEM')
  .map(function(image) { return image.resample('bilinear'); });
var demNativeProjection = ee.Image(demCollection.first()).projection();
var copernicusDsm = demCollection.mosaic()
  .setDefaultProjection(demNativeProjection)
  .rename('copernicus_dsm_m_src30m')
  .clip(processingGeom);
var dsm30 = copernicusDsm.reproject(proj30);
var terrainProducts30 = ee.Terrain.products(dsm30);
var slope30 = terrainProducts30.select('slope').rename('slope_deg_src30m');
var aspectRaw30 = terrainProducts30.select('aspect');
var terrainDirectionValid30 = slope30.gte(0.1);
// Aspect is undefined on nearly flat terrain. Keep aspect masked there and set
// northness/eastness to neutral zero instead of falsely encoding north-facing.
var aspect30 = aspectRaw30.updateMask(terrainDirectionValid30)
  .rename('aspect_deg_src30m');
var hillshade30 = terrainProducts30.select('hillshade').rename('hillshade_src30m');
var aspectRadians30 = aspectRaw30.multiply(Math.PI).divide(180);
var northness30 = aspectRadians30.cos()
  .where(terrainDirectionValid30.not(), 0)
  .rename('terrain_northness_src30m');
var eastness30 = aspectRadians30.sin()
  .where(terrainDirectionValid30.not(), 0)
  .rename('terrain_eastness_src30m');
var terrainMean250_30 = localMean(dsm30, 250, 'terrain_mean_elev_250m_src30m');
var terrainTpi250_30 = dsm30.subtract(terrainMean250_30)
  .rename('terrain_tpi_250m_src30m');
var terrainRoughness250_30 = localStdDev(
  dsm30, 250, 'terrain_roughness_std_250m_src30m'
);
var terrainMin250_30 = localMin(dsm30, 250, 'terrain_min_elev_250m_src30m');
var terrainMax250_30 = localMax(dsm30, 250, 'terrain_max_elev_250m_src30m');
var terrainRelief250_30 = terrainMax250_30.subtract(terrainMin250_30)
  .rename('terrain_relief_250m_src30m');

// Source DEM tiles were marked for bilinear resampling before mosaicking.
// Reproject the mosaic directly; do not call resample() on the composite.
var elevation10 = copernicusDsm.reproject(proj10)
  .rename('copernicus_dsm_m_src30m');
var slope10 = alignComputedTerrain10(slope30, 'slope_deg_src30m');
var aspect10 = alignCategorical10(aspect30, 'aspect_deg_src30m');
var northness10 = alignComputedTerrain10(northness30, 'terrain_northness_src30m');
var eastness10 = alignComputedTerrain10(eastness30, 'terrain_eastness_src30m');
var hillshade10 = alignComputedTerrain10(hillshade30, 'hillshade_src30m');
var terrainMean250_10 = alignComputedTerrain10(
  terrainMean250_30, 'terrain_mean_elev_250m_src30m'
);
var terrainTpi250_10 = alignComputedTerrain10(
  terrainTpi250_30, 'terrain_tpi_250m_src30m'
);
var terrainRoughness250_10 = alignComputedTerrain10(
  terrainRoughness250_30, 'terrain_roughness_std_250m_src30m'
);
var terrainRelief250_10 = alignComputedTerrain10(
  terrainRelief250_30, 'terrain_relief_250m_src30m'
);

var terrain10mI16 = scaleInt16(
    elevation10, 1, 'copernicus_dsm_m_src30m'
  )
  .addBands(scaleInt16(
    slope10, 100, 'slope_cdeg_src30m', 0, 9000
  ))
  .addBands(scaleInt16(
    aspect10, 10, 'aspect_ddeg_src30m', 0, 3600
  ))
  .addBands(scaleInt16(
    northness10, 10000, 'terrain_northness_src30m_x10000',
    -10000, 10000
  ))
  .addBands(scaleInt16(
    eastness10, 10000, 'terrain_eastness_src30m_x10000',
    -10000, 10000
  ))
  .addBands(scaleInt16(
    hillshade10, 1, 'hillshade_src30m', 0, 255
  ))
  .addBands(scaleInt16(
    terrainMean250_10, 1, 'terrain_mean_elev_250m_m_src30m'
  ))
  .addBands(scaleInt16(
    terrainTpi250_10, 1, 'terrain_tpi_250m_m_src30m'
  ))
  .addBands(scaleInt16(
    terrainRoughness250_10, 10,
    'terrain_roughness_std_250m_dm_src30m', 0, 32767
  ))
  .addBands(scaleInt16(
    terrainRelief250_10, 10,
    'terrain_relief_250m_dm_src30m', 0, 32767
  ));

// --------------------------- EXPORTS ---------------------------
print('Building masks types', buildingMasks10mU8.bandTypes());
print('Building core types', buildingCore10mU16.bandTypes());
print('Building morphology types', buildingMorph10mU16.bandTypes());
print('Clutter classes types', clutterClasses10mU8.bandTypes());
print('Clutter continuous types', clutterContinuous10mI16.bandTypes());
print('Terrain types', terrain10mI16.bandTypes());

if (EXPORT_BUILDING_MASKS_10M_U8) {
  exportTypedImage(
    buildingMasks10mU8,
    'BD_RF_BUILDING_MASKS_10M_U8_' + tileId,
    'building_masks_10m/' + tileId,
    tileGeom, tileCrs, OUTPUT_SCALE_M, 255
  );
}

if (EXPORT_BUILDING_CORE_10M_U16) {
  exportTypedImage(
    buildingCore10mU16,
    'BD_RF_BUILDING_CORE_10M_U16_' + tileId,
    'building_core_10m/' + tileId,
    tileGeom, tileCrs, OUTPUT_SCALE_M, 65535
  );
}

if (EXPORT_BUILDING_MORPH_10M_U16) {
  exportTypedImage(
    buildingMorph10mU16,
    'BD_RF_BUILDING_MORPH_10M_U16_' + tileId,
    'building_morph_10m/' + tileId,
    tileGeom, tileCrs, OUTPUT_SCALE_M, 65535
  );
}

if (EXPORT_CLUTTER_CLASSES_10M_U8) {
  exportTypedImage(
    clutterClasses10mU8,
    'BD_RF_CLUTTER_CLASSES_10M_U8_' + tileId,
    'clutter_classes_10m/' + tileId,
    tileGeom, tileCrs, OUTPUT_SCALE_M, 255
  );
}

if (EXPORT_CLUTTER_CONTINUOUS_10M_I16) {
  exportTypedImage(
    clutterContinuous10mI16,
    'BD_RF_CLUTTER_CONTINUOUS_10M_I16_' + tileId,
    'clutter_continuous_10m/' + tileId,
    tileGeom, tileCrs, OUTPUT_SCALE_M, -32768
  );
}

if (EXPORT_TERRAIN_10M_I16) {
  exportTypedImage(
    terrain10mI16,
    'BD_RF_TERRAIN_10M_I16_' + tileId,
    'terrain_10m/' + tileId,
    tileGeom, tileCrs, OUTPUT_SCALE_M, -32768
  );
}

// --------------------------- MAP QA ---------------------------
Map.centerObject(tileGeom, 12);
Map.addLayer(
  ee.FeatureCollection([ee.Feature(processingGeom)]).style({
    color: '00ffff', fillColor: '00000000', width: 1
  }), {}, 'Processing halo', false
);
Map.addLayer(
  ee.FeatureCollection([ee.Feature(tileGeom)]).style({
    color: 'ffff00', fillColor: '00000000', width: 2
  }), {}, 'Selected tile'
);
Map.addLayer(
  footprint70.selfMask(), {palette: ['ff0000']},
  'Building footprint presence 10 m', true
);
Map.addLayer(
  footprintCoverage10, {min: 0, max: 1, palette: ['ffffff', 'ff0000']},
  'Building cell coverage 10 m', false
);
Map.addLayer(
  heightMean10.updateMask(heightValid10),
  {min: 2, max: 40, palette: ['ffffcc', 'fd8d3c', '800026']},
  'Building height mean 10 m', false
);
Map.addLayer(
  rfClutterClass,
  {min: 0, max: 5, palette: [
    '4c78a8', 'a6d854', '66c2a5', 'bdbdbd', '238b45', 'd73027'
  ]},
  'RF clutter class', false
);
Map.addLayer(
  elevation10,
  {min: 0, max: 100, palette: ['0b4f6c', 'f4d35e', '8c2f39']},
  'Terrain aligned to 10 m', false
);
