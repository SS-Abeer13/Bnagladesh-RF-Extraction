/*
06_gee_export_auxiliary_context_10m.js

Optional auxiliary context restored from the earlier mixed-resolution workflow
and ported to the exact Bangladesh_RF_v4 10 m tile contract.

Outputs per tile:
  1. aux_vegetation_10m_f32             9 bands
  2. aux_hydrology_continuous_10m_f32  11 bands
  3. aux_hydrology_classes_10m_i16      2 bands
  4. aux_settlement_continuous_10m_f32  8 bands
  5. aux_settlement_classes_10m_i16     1 band

These products are optional. They do not alter the fixed 183-band core master.
Coarser native sources are aligned to 10 m for stacking; alignment does not
create genuine 10 m source detail.
*/

// --------------------------- CONFIGURATION ---------------------------
var TILE_INDEX = 0;
var TILE_SIZE_M = 10000;
var OUTPUT_SCALE_M = 10;
var OUTPUT_CRS_TRANSFORM = [10, 0, 0, 0, -10, 0];
var CORE_YEAR = 2023;
var GEDI_REFERENCE_YEAR = 2022;
var SHORT_VEG_YEAR = 2023;
var MAX_WATER_DISTANCE_M = 30000;
var PROCESS_BUFFER_M = MAX_WATER_DISTANCE_M + 1500;
var DRIVE_FOLDER = 'Bangladesh_RF_v4';
var EXPORT_TO_GCS = false;
var GCS_BUCKET = 'REPLACE_WITH_YOUR_BUCKET';

var EXPORT_VEGETATION = true;
var EXPORT_HYDROLOGY_CONTINUOUS = true;
var EXPORT_HYDROLOGY_CLASSES = true;
var EXPORT_SETTLEMENT_CONTINUOUS = true;
var EXPORT_SETTLEMENT_CLASSES = true;

var bangladesh = ee.FeatureCollection('FAO/GAUL/2015/level0')
  .filter(ee.Filter.eq('ADM0_NAME', 'Bangladesh'))
  .geometry();

// --------------------------- TILE GRID ---------------------------
function makeMetricGrid(region, crs, cellSizeM, zoneName) {
  var cellProjection = ee.Projection(
    crs, [cellSizeM, 0, 0, 0, -cellSizeM, 0]
  );
  return region.coveringGrid(cellProjection).map(function(feature) {
    var geometry = feature.geometry().transform(crs, 1);
    var centroid = geometry.centroid(1);
    var coordinates = centroid.coordinates();
    var eIndex = ee.Number(coordinates.get(0)).divide(cellSizeM).floor();
    var nIndex = ee.Number(coordinates.get(1)).divide(cellSizeM).floor();
    var tileId = ee.String(zoneName)
      .cat('_E').cat(eIndex.format('%04d'))
      .cat('_N').cat(nIndex.format('%04d'));
    return ee.Feature(geometry).set({
      tile_id: tileId,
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
var proj10 = ee.Projection(tileCrs, OUTPUT_CRS_TRANSFORM);
var processingGeom = tileGeom.buffer(
  PROCESS_BUFFER_M, 1, ee.Projection(tileCrs)
);

// --------------------------- HELPERS ---------------------------
function circleKernel(radiusM) {
  return ee.Kernel.circle({radius: radiusM, units: 'meters'});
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

function sourceTo10Bilinear(image) {
  return image.resample('bilinear').reproject(proj10).clip(processingGeom);
}

function sourceTo10Nearest(image) {
  return image.reproject(proj10).clip(processingGeom);
}

function extensiveTo10(image) {
  // Convert a per-source-cell total to density, interpolate density, then
  // multiply by target-cell area. This is contextual downscaling, not new
  // 10 m observation detail.
  var nativeProjection = image.projection();
  var sourceArea = ee.Image.pixelArea().reproject(nativeProjection);
  var targetArea = ee.Image.pixelArea().reproject(proj10);
  return image.toFloat().divide(sourceArea)
    .resample('bilinear').reproject(proj10)
    .multiply(targetArea).clip(processingGeom);
}

function safeDivide(numerator, denominator) {
  var epsilon = 1e-6;
  var safeDenominator = denominator.where(
    denominator.abs().lt(epsilon), denominator.gte(0).multiply(2).subtract(1).multiply(epsilon)
  );
  return numerator.divide(safeDenominator);
}

// --------------------------- VEGETATION REFERENCE ---------------------------
var shortVegCollection = ee.ImageCollection(
  'projects/global-pasture-watch/assets/gsvh-30m/v1/short-veg-height_m'
).filterDate(
  ee.Date.fromYMD(SHORT_VEG_YEAR, 1, 1),
  ee.Date.fromYMD(SHORT_VEG_YEAR + 1, 1, 1)
);
var shortVegNative = ee.Image(shortVegCollection.first()).select('height')
  .multiply(0.1).rename('short_vegetation_height_m_' + SHORT_VEG_YEAR);
var shortVeg10 = sourceTo10Bilinear(shortVegNative);

function maskGedi(image) {
  return image
    .updateMask(image.select('quality_flag').eq(1))
    .updateMask(image.select('degrade_flag').eq(0))
    .updateMask(image.select('sensitivity').gte(0.90))
    .updateMask(image.select('rh98').gte(0))
    .updateMask(image.select('rh98').lte(80));
}

var gediCollection = ee.ImageCollection('LARSE/GEDI/GEDI02_A_002_MONTHLY')
  .filterBounds(processingGeom)
  .filterDate(
    ee.Date.fromYMD(GEDI_REFERENCE_YEAR, 1, 1),
    ee.Date.fromYMD(GEDI_REFERENCE_YEAR + 1, 1, 1)
  )
  .map(maskGedi)
  .select('rh98');
var gediProjection = ee.Image(gediCollection.first()).projection();
var gediMedianNative = gediCollection.median()
  .setDefaultProjection(gediProjection)
  .rename('gedi_rh98_median_m_' + GEDI_REFERENCE_YEAR);
var gediP90Native = gediCollection.reduce(ee.Reducer.percentile([90]))
  .setDefaultProjection(gediProjection)
  .rename('gedi_rh98_p90_m_' + GEDI_REFERENCE_YEAR);
var gediCountNative = gediCollection.count()
  .setDefaultProjection(gediProjection)
  .rename('gedi_valid_observation_count_' + GEDI_REFERENCE_YEAR);
var gediCount1kmNative = gediCountNative.unmask(0).reduceNeighborhood({
  reducer: ee.Reducer.sum(),
  kernel: circleKernel(1000),
  skipMasked: false
}).rename('gedi_valid_count_1km_' + GEDI_REFERENCE_YEAR);

var dwCollection = ee.ImageCollection('GOOGLE/DYNAMICWORLD/V1')
  .filterBounds(processingGeom)
  .filterDate(
    ee.Date.fromYMD(CORE_YEAR, 1, 1),
    ee.Date.fromYMD(CORE_YEAR + 1, 1, 1)
  )
  .map(function(image) {
    return image.select(['trees', 'grass', 'crops', 'shrub_and_scrub'])
      .resample('bilinear');
  });
var dwProjection = ee.Image(dwCollection.first()).projection();
var annualDw = dwCollection.median().setDefaultProjection(dwProjection)
  .reproject(proj10).clip(processingGeom);

var vegetationReference = shortVeg10
  .addBands(sourceTo10Nearest(gediMedianNative))
  .addBands(sourceTo10Nearest(gediP90Native))
  .addBands(sourceTo10Nearest(gediCountNative))
  .addBands(sourceTo10Nearest(gediCount1kmNative))
  .addBands(annualDw.select('trees').rename('annual_tree_probability_' + CORE_YEAR))
  .addBands(annualDw.select('grass').rename('annual_grass_probability_' + CORE_YEAR))
  .addBands(annualDw.select('crops').rename('annual_crop_probability_' + CORE_YEAR))
  .addBands(annualDw.select('shrub_and_scrub').rename('annual_shrub_probability_' + CORE_YEAR))
  .toFloat();

// --------------------------- HYDROLOGY ---------------------------
var merit = ee.Image('MERIT/Hydro/v1_0_1').clip(processingGeom);
var meritElevation10 = sourceTo10Bilinear(
  merit.select('elv').rename('merit_elevation_m')
);
var meritHand10 = sourceTo10Bilinear(
  merit.select('hnd').rename('merit_hnd_m')
);
var meritUpstream10 = sourceTo10Bilinear(
  merit.select('upa').rename('merit_upstream_area_km2')
);
var meritLogUpstream10 = meritUpstream10.add(1).log10()
  .rename('merit_log10_upstream_area_plus1');
var meritRiverWidth10 = sourceTo10Bilinear(
  merit.select('wth').rename('merit_river_width_m')
);
var meritPermanentWater10 = sourceTo10Nearest(
  merit.select('wat').rename('merit_permanent_water_code')
).toInt16();
var meritFlowDirection10 = sourceTo10Nearest(
  merit.select('dir').rename('merit_flow_direction_code')
).toInt16();

var surfaceWater = ee.Image('JRC/GSW1_4/GlobalSurfaceWater');
var occurrence = sourceTo10Bilinear(
  surfaceWater.select('occurrence').rename('surface_water_occurrence_pct')
);
var seasonality = sourceTo10Bilinear(
  surfaceWater.select('seasonality').rename('surface_water_seasonality_months')
);
var permanentWaterMask10 = occurrence.gte(75).or(seasonality.gte(10))
  .unmask(0).toByte().reproject(proj10);
var distanceToPersistentWater = permanentWaterMask10.distance(
  ee.Kernel.euclidean(MAX_WATER_DISTANCE_M, 'meters'), false
).unmask(MAX_WATER_DISTANCE_M).clamp(0, MAX_WATER_DISTANCE_M)
  .rename('distance_to_persistent_water_m');

var demCollection = ee.ImageCollection('COPERNICUS/DEM/GLO30_2024_1')
  .filterBounds(processingGeom).select('DEM')
  .map(function(image) { return image.resample('bilinear'); });
var demProjection = ee.Image(demCollection.first()).projection();
var dem30 = demCollection.mosaic().setDefaultProjection(demProjection);
var slope30 = ee.Terrain.slope(dem30).rename('copernicus_slope_deg');
var meanSlope90 = slope30.reduceNeighborhood({
  reducer: ee.Reducer.mean(),
  kernel: circleKernel(90),
  skipMasked: true
}).rename('mean_slope_90m_deg');
var relief1km = dem30.reduceNeighborhood({
  reducer: ee.Reducer.max(),
  kernel: circleKernel(1000),
  skipMasked: true
}).subtract(dem30.reduceNeighborhood({
  reducer: ee.Reducer.min(),
  kernel: circleKernel(1000),
  skipMasked: true
})).rename('terrain_relief_1km_m');
var slope10 = sourceTo10Bilinear(slope30);
var meanSlope90_10 = sourceTo10Bilinear(meanSlope90);
var relief1km10 = sourceTo10Bilinear(relief1km);

var monsoonDw = ee.ImageCollection('GOOGLE/DYNAMICWORLD/V1')
  .filterBounds(processingGeom)
  .filterDate(
    ee.Date.fromYMD(CORE_YEAR, 6, 1),
    ee.Date.fromYMD(CORE_YEAR, 10, 1)
  )
  .map(function(image) {
    return image.select(['water', 'flooded_vegetation']).resample('bilinear');
  });
var monsoonProjection = ee.Image(monsoonDw.first()).projection();
var monsoon = monsoonDw.median().setDefaultProjection(monsoonProjection)
  .reproject(proj10).clip(processingGeom);
var lowHandScore = ee.Image.constant(1)
  .subtract(meritHand10.divide(20).clamp(0, 1));
var waterOccurrenceScore = occurrence.divide(100).clamp(0, 1);
var lowSlopeScore = ee.Image.constant(1)
  .subtract(slope10.divide(8).clamp(0, 1));
var floodSusceptibility = lowHandScore.multiply(0.35)
  .add(waterOccurrenceScore.multiply(0.25))
  .add(monsoon.select('water').multiply(0.20))
  .add(monsoon.select('flooded_vegetation').multiply(0.10))
  .add(lowSlopeScore.multiply(0.10))
  .multiply(100).clamp(0, 100)
  .rename('flood_susceptibility_proxy_0_100');

var hydrologyContinuous = meritElevation10
  .addBands(meritHand10)
  .addBands(meritUpstream10)
  .addBands(meritLogUpstream10)
  .addBands(meritRiverWidth10)
  .addBands(distanceToPersistentWater)
  .addBands(occurrence)
  .addBands(seasonality)
  .addBands(meanSlope90_10)
  .addBands(relief1km10)
  .addBands(floodSusceptibility)
  .toFloat();
var hydrologyClasses = meritPermanentWater10
  .addBands(meritFlowDirection10)
  .toInt16();

// --------------------------- SETTLEMENT CONTEXT ---------------------------
var ghslHeight = ee.Image('JRC/GHSL/P2023A/GHS_BUILT_H/2018')
  .select('built_height').rename('ghsl_avg_building_height_m_2018');
var ghslVolume = ee.Image('JRC/GHSL/P2023A/GHS_BUILT_V/2020');
var ghslPopulation = ee.Image('JRC/GHSL/P2023A/GHS_POP/2020')
  .select('population_count');
var ghslBuiltSurface = ee.Image('JRC/GHSL/P2023A/GHS_BUILT_S/2020');
var ghslUrbanization = ee.Image('JRC/GHSL/P2023A/GHS_SMOD_V2-0/2020')
  .select('smod_code').rename('ghsl_degree_urbanization_code_2020');

var volumeTotal10 = extensiveTo10(ghslVolume.select('built_volume_total'))
  .rename('ghsl_building_volume_total_m3_per_10m_cell_2020');
var volumeNres10 = extensiveTo10(ghslVolume.select('built_volume_nres'))
  .rename('ghsl_building_volume_nres_m3_per_10m_cell_2020');
var population10 = extensiveTo10(ghslPopulation)
  .rename('ghsl_population_count_per_10m_cell_2020');
var builtSurface10 = extensiveTo10(ghslBuiltSurface.select('built_surface'))
  .rename('ghsl_built_surface_m2_per_10m_cell_2020');
var builtSurfaceNres10 = extensiveTo10(ghslBuiltSurface.select('built_surface_nres'))
  .rename('ghsl_built_surface_nres_m2_per_10m_cell_2020');
var nresVolumeFraction = safeDivide(volumeNres10, volumeTotal10.max(1e-6))
  .clamp(0, 1).rename('ghsl_nonresidential_volume_fraction_2020');
var builtSurfaceFraction = builtSurface10.divide(OUTPUT_SCALE_M * OUTPUT_SCALE_M)
  .clamp(0, 1).rename('ghsl_built_surface_fraction_2020');

var settlementContinuous = sourceTo10Bilinear(ghslHeight)
  .addBands(volumeTotal10)
  .addBands(volumeNres10)
  .addBands(population10)
  .addBands(builtSurface10)
  .addBands(builtSurfaceNres10)
  .addBands(nresVolumeFraction)
  .addBands(builtSurfaceFraction)
  .toFloat();
var settlementClasses = sourceTo10Nearest(ghslUrbanization).toInt16();

// --------------------------- EXPORTS ---------------------------
print('Tile', tileId, tileCrs);
print('Aux vegetation bands', vegetationReference.bandNames());
print('Aux hydrology continuous bands', hydrologyContinuous.bandNames());
print('Aux settlement continuous bands', settlementContinuous.bandNames());

if (EXPORT_VEGETATION) {
  exportImage(
    vegetationReference,
    'aux_vegetation_10m_' + tileId,
    'aux_vegetation_10m/' + tileId,
    -9999
  );
}
if (EXPORT_HYDROLOGY_CONTINUOUS) {
  exportImage(
    hydrologyContinuous,
    'aux_hydrology_continuous_10m_' + tileId,
    'aux_hydrology_continuous_10m/' + tileId,
    -9999
  );
}
if (EXPORT_HYDROLOGY_CLASSES) {
  exportImage(
    hydrologyClasses,
    'aux_hydrology_classes_10m_' + tileId,
    'aux_hydrology_classes_10m/' + tileId,
    -32768
  );
}
if (EXPORT_SETTLEMENT_CONTINUOUS) {
  exportImage(
    settlementContinuous,
    'aux_settlement_continuous_10m_' + tileId,
    'aux_settlement_continuous_10m/' + tileId,
    -9999
  );
}
if (EXPORT_SETTLEMENT_CLASSES) {
  exportImage(
    settlementClasses,
    'aux_settlement_classes_10m_' + tileId,
    'aux_settlement_classes_10m/' + tileId,
    -32768
  );
}

Map.centerObject(tile, 11);
Map.addLayer(
  ee.FeatureCollection([tile]).style({color: 'yellow', fillColor: '00000000', width: 2}),
  {}, 'Tile'
);
Map.addLayer(floodSusceptibility.clip(tileGeom), {min: 0, max: 100}, 'Flood proxy', false);
Map.addLayer(population10.clip(tileGeom), {min: 0, max: 20}, 'Population per 10 m cell', false);
