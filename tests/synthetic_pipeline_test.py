#!/usr/bin/env python3
"""Offline synthetic integration test for Bangladesh RF v4."""

from __future__ import annotations
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import rasterio
from pyproj import CRS
from rasterio.transform import from_origin, Affine
from shapely.geometry import LineString, box

ROOT=Path(__file__).resolve().parents[1]
TEST=ROOT/'tests'/'_synthetic_output'
if TEST.exists(): shutil.rmtree(TEST)
TEST.mkdir(parents=True)

def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    m=importlib.util.module_from_spec(spec); assert spec.loader; spec.loader.exec_module(m); return m
m06=load('m06',ROOT/'scripts/06_python_derive_autonomous_morphology.py')
m07=load('m07',ROOT/'scripts/07_python_fetch_osm_roads.py')
m08=load('m08',ROOT/'scripts/08_python_build_master_stack.py')
m09=load('m09',ROOT/'scripts/09_python_validate_10m.py')
m13=load('m13',ROOT/'scripts/13_python_build_extended_master_stack.py')

# Unit decoder tests.
a=np.array([[1000]],dtype=np.float32)
assert np.isclose(m06.decode_scaled(a,'bldg_height_mean_cell_dm_2023')[0,0],100.0)
assert np.isclose(m06.decode_scaled(a,'terrain_slope_cdeg_src30m')[0,0],10.0)
assert m08.decode_factor('bldg_height_mean_cell_dm_2023') == (10.0,'bldg_height_mean_cell_m_2023')
assert m08.decode_factor('terrain_slope_cdeg_src30m') == (100.0,'terrain_slope_deg_src30m')
assert m08.decode_factor('ndvi_dry_2023_x10000') == (10000.0,'ndvi_dry_2023')
assert int(m06.circular_kernel(50.0).sum()) == 81
assert int(m06.circular_kernel(100.0).sum()) == 317
assert not hasattr(m06, 'robust_unit')
probe=np.zeros((11,11),dtype=np.float32); probe[0,0]=1.0
probe_valid=np.ones((11,11),dtype=bool)
probe_mean,_=m06.masked_circular_mean(probe,probe_valid,50.0)
assert np.isclose(probe_mean[5,5],0.0), probe_mean[5,5]

# Validator sparse-band names must cover both scaled source and decoded master names.
for sparse_name in [
    'road_width_dm', 'road_width_m', 'road_orientation_ddeg',
    'road_orientation_deg', 'building_orientation_ddeg',
    'building_orientation_deg', 'building_orientation_cos2_x10000',
    'building_orientation_cos2', 'aspect_ddeg_src30m',
    'aspect_deg_src30m', 'tile__road_orientation_deg', 'road_layer',
    'gedi_rh98_median_m_2022', 'gedi_valid_observation_count_2022'
]:
    assert m09.optional_empty_band(sparse_name), sparse_name

# Exact grid/OSM raster tests.
tile_id='Z46_E0050_N0260'; crs=CRS.from_epsg(32646)
tile_geom=box(500000,2600000,510000,2610000)
grid_tile=gpd.GeoDataFrame(
    {'tile_id':[tile_id], 'tile_crs':['EPSG:32646'], 'geometry':[tile_geom]},
    geometry='geometry', crs=crs
)
contract_crs, contract_geom=m07.exact_tile_contract(tile_id, grid_tile)
assert contract_crs==crs and contract_geom.equals(tile_geom)
bad_grid=grid_tile.copy()
bad_grid.geometry=[box(500010,2600000,510010,2610000)]
try:
    m07.exact_tile_contract(tile_id,bad_grid)
    raise AssertionError('Misaligned grid geometry was not rejected')
except ValueError as error:
    assert 'exact 10 km contract' in str(error)
# Geographic serialization can introduce sub-metre UTM round-trip noise.
# Accept that noise while still rejecting a one-pixel (10 m) shift.
roundtrip_grid=TEST/'roundtrip_grid.geojson'
noisy=gpd.GeoDataFrame(
    {'tile_id':[tile_id], 'tile_crs':['EPSG:32646']},
    geometry=[box(500000.5,2600000.5,510000.5,2610000.5)],
    crs=crs,
).to_crs('EPSG:4326')
noisy.to_file(roundtrip_grid,driver='GeoJSON')
noisy_loaded=m07.load_tile(roundtrip_grid,tile_id)
accepted_crs,accepted_geometry=m07.exact_tile_contract(tile_id,noisy_loaded)
assert accepted_crs==crs
assert accepted_geometry.bounds==(500000.0,2600000.0,510000.0,2610000.0)
roads=gpd.GeoDataFrame({
    'osm_id':[1], 'highway':['primary'], 'road_class':[6], 'width_m':[14.0],
    'lanes':[4.0], 'surface':['asphalt'], 'name':['test'], 'bridge':[None],
    'tunnel':[None], 'oneway':['yes'], 'layer':[1.0],
    'geometry':[LineString([(498000,2605000),(512000,2605000)])]
},geometry='geometry',crs=crs)
road_tif=TEST/f'{tile_id}_roads_10m.tif'
road_aux_tif=TEST/f'{tile_id}_road_aux_10m.tif'
m07.rasterize_roads(roads,crs,tile_geom,road_tif,road_aux_tif,5000)
with rasterio.open(road_tif) as ds:
    assert ds.width==1000 and ds.height==1000 and ds.count==5
    assert ds.crs.to_epsg()==32646
    assert tuple(ds.transform)==tuple(from_origin(500000,2610000,10,10))
    assert ds.descriptions==('road_mask','road_class','road_width_dm','road_orientation_ddeg','road_distance_m')
    mask=ds.read(1); orientation=ds.read(4); dist=ds.read(5)
    assert mask.max()==1 and dist.min()==0 and dist.max()<=5000
    assert np.all(orientation[mask==0]==-32768)
    assert np.any(orientation[mask==1]!=-32768)
with rasterio.open(road_aux_tif) as ds:
    assert ds.count==7
    assert ds.descriptions==('road_centerline_mask','road_centerline_distance_m','road_edge_distance_m','road_bridge_mask','road_tunnel_mask','road_oneway_mask','road_layer')
    assert ds.read(1).max()==1
    assert ds.read(6).max()==1
    assert np.any(ds.read(7)!=-32768)

# Geofabrik layer normalization using a local synthetic GeoPackage.
geofabrik_gpkg=TEST/'synthetic_geofabrik.gpkg'
geofabrik_frame=gpd.GeoDataFrame({
    'osm_id':[11], 'fclass':['primary'], 'width':['12'], 'lanes':['3'],
    'surface':['asphalt'], 'name':['GF road'], 'bridge':['yes'],
    'tunnel':['no'], 'oneway':['yes'], 'layer':['2'],
    'geometry':[LineString([(499000,2605000),(511000,2605000)])]
},geometry='geometry',crs=crs)
geofabrik_frame.to_file(geofabrik_gpkg,layer='roads',driver='GPKG')
gf_roads=m07.geofabrik_roads(geofabrik_gpkg,tile_geom.buffer(5000),crs)
assert len(gf_roads)==1
assert int(gf_roads.iloc[0]['road_class'])==6
assert np.isclose(float(gf_roads.iloc[0]['width_m']),12.0)
assert np.isclose(float(gf_roads.iloc[0]['layer']),2.0)

empty=gpd.GeoDataFrame(columns=roads.columns,geometry='geometry',crs=crs)
empty_tif=TEST/f'empty_{tile_id}_roads_10m.tif'
empty_aux_tif=TEST/f'empty_{tile_id}_road_aux_10m.tif'
m07.rasterize_roads(empty,crs,tile_geom,empty_tif,empty_aux_tif,5000)
with rasterio.open(empty_tif) as ds:
    assert np.all(ds.read(4)==-32768)
    assert np.all(ds.read(5)==5000)
with rasterio.open(empty_aux_tif) as ds:
    assert np.all(ds.read(1)==0)
    assert np.all(ds.read(2)==5000)
    assert np.all(ds.read(7)==-32768)
empty_validation=m09.validate(empty_tif,True,True)
assert empty_validation['status']=='PASS', empty_validation
assert any('conditionally undefined' in w for w in empty_validation['warnings'])

# Strict validator pass and shifted-grid failure.
pass_rec=m09.validate(road_tif,True,True)
assert pass_rec['status']=='PASS', pass_rec
shifted=TEST/f'shifted_{tile_id}.tif'
with rasterio.open(road_tif) as src:
    prof=src.profile.copy(); prof.update(count=1,transform=Affine(10,0,500005,0,-10,2610000))
    with rasterio.open(shifted,'w',**prof) as dst:
        dst.write(src.read(1),1); dst.set_band_description(1,'road_mask')
shift_rec=m09.validate(shifted,True,False)
assert shift_rec['status']=='FAIL' and any('origin' in e or 'bounds' in e for e in shift_rec['errors'])

# Small exact-alignment morphology inputs.
h=w=100; transform=from_origin(500000,2601000,10,10)
def write_raster(path,dtype,nodata,names,arrays):
    profile=dict(driver='GTiff',width=w,height=h,count=len(names),dtype=dtype,crs=crs,transform=transform,nodata=nodata,compress='DEFLATE',tiled=True,blockxsize=32,blockysize=32)
    with rasterio.open(path,'w',**profile) as ds:
        for i,(name,arr) in enumerate(zip(names,arrays),1):
            ds.write(arr.astype(dtype),i); ds.set_band_description(i,name)

valid=np.ones((h,w),bool); valid[:5,:]=False
coverage=np.zeros((h,w),np.uint16); coverage[30:70,30:70]=6000; coverage[~valid]=65535
height=np.zeros((h,w),np.uint16); height[30:70,30:70]=120; height[~valid]=65535
core_names=['bldg_coverage_cell_10m_x10000','bldg_height_mean_cell_dm_2023']
core=TEST/'building_core.tif'; write_raster(core,'uint16',65535,core_names,[coverage,height])
base_names=['rf_obstruction_proxy_x10000','rf_openness_proxy_x10000','tree_probability_x10000','vegetation_probability_x10000','wet_probability_x10000','terrain_slope_cdeg_src30m','building_distance_m','building_inside_distance_m']
base_arrays=[]
for val in [3000,7000,2000,4000,1000,500,123,77]:
    arr=np.full((h,w),val,np.int16); arr[~valid]=-32768; base_arrays.append(arr)
base=TEST/'morphology_base.tif'; write_raster(base,'int16',-32768,base_names,base_arrays)
base_validation=m09.validate(base,False,False)
assert base_validation['status']=='FAIL' and any('expected 24' in e for e in base_validation['errors'])
morph_names=[
    'bldg_coverage_50m_x10000',
    'bldg_coverage_100m_x10000',
    'bldg_height_mean_50m_dm',
    'bldg_height_std_50m_dm',
]
morph_arrays=[]
for val in [8000,7000,250,30]:
    arr=np.full((h,w),val,np.uint16); arr[~valid]=65535; morph_arrays.append(arr)
building_morph=TEST/'building_morph.tif'; write_raster(
    building_morph,'uint16',65535,morph_names,morph_arrays
)
can_names=['canopy_height_pred_dm']; can_arr=np.full((h,w),80,np.int16); can_arr[~valid]=-32768
canopy=TEST/'canopy.tif'; write_raster(canopy,'int16',-32768,can_names,[can_arr])
# small roads aligned
road_names=['road_mask','road_class','road_width_dm','road_orientation_ddeg','road_distance_m']
road_arrays=[np.zeros((h,w),np.int16),np.zeros((h,w),np.int16),np.zeros((h,w),np.int16),np.zeros((h,w),np.int16),np.full((h,w),5000,np.int16)]
road_small=TEST/'roads_small.tif'; write_raster(road_small,'int16',-32768,road_names,road_arrays)

morph=TEST/'morph_out.tif'
subprocess.run([
    sys.executable,
    str(ROOT/'scripts/06_python_derive_autonomous_morphology.py'),
    '--building-core',str(core),
    '--morphology-base',str(base),
    '--building-morph',str(building_morph),
    '--roads',str(road_small),
    '--canopy',str(canopy),
    '--output',str(morph),
],check=True)
with rasterio.open(morph) as ds:
    assert ds.count==17 and ds.descriptions[7]=='local_building_coverage_100m_x10000'
    bands={n:i+1 for i,n in enumerate(ds.descriptions)}
    # Halo-aware GEE morphology overrides the tile-only fallback values.
    local_h=ds.read(bands['local_building_height_mean_50m_dm'])
    vals=local_h[(local_h!=-32768)&(local_h>0)]
    assert vals.size and np.median(vals)==250, np.median(vals)
    local_cov=ds.read(bands['local_building_coverage_50m_x10000'])
    assert np.median(local_cov[local_cov!=-32768])==8000
    assert np.all(local_h[:5,:]==-32768)
    building_distance=ds.read(bands['building_distance_m'])
    assert np.median(building_distance[building_distance!=-32768])==123
    inside_distance=ds.read(bands['building_inside_distance_m'])
    assert np.median(inside_distance[inside_distance!=-32768])==77
    orientation=ds.read(bands['building_orientation_ddeg'])
    edge=ds.read(bands['building_edge_strength_x10000'])
    assert np.all(orientation[(edge!=-32768)&(edge<=150)]==-32768)
    # The left/right edges of the square building run north-south, so the
    # tangent orientation must be approximately 90 degrees (900 deci-degrees),
    # not the 0-degree scalar-gradient normal.
    vertical_edge = orientation[45:55, 29:31]
    vertical_edge = vertical_edge[vertical_edge != -32768]
    assert vertical_edge.size and np.median(vertical_edge) == 900, np.median(vertical_edge)
    assert np.all(ds.read(bands['road_width_dm'])[valid]==-32768)


# No-building local fallback must use the 5 km cap, not distance to array edges.
empty_cov=np.zeros((h,w),np.uint16); empty_cov[~valid]=65535
empty_core=TEST/'empty_building_core.tif'
write_raster(empty_core,'uint16',65535,core_names,[empty_cov,np.where(valid,0,65535)])
minimal_base_names=['rf_obstruction_proxy_x10000','rf_openness_proxy_x10000']
minimal_base_arrays=[]
for val in [0,10000]:
    arr=np.full((h,w),val,np.int16); arr[~valid]=-32768; minimal_base_arrays.append(arr)
minimal_base=TEST/'minimal_morphology_base.tif'
write_raster(minimal_base,'int16',-32768,minimal_base_names,minimal_base_arrays)
empty_morph=TEST/'empty_building_morph.tif'
subprocess.run([
    sys.executable,str(ROOT/'scripts/06_python_derive_autonomous_morphology.py'),
    '--building-core',str(empty_core),'--morphology-base',str(minimal_base),
    '--output',str(empty_morph)
],check=True)
with rasterio.open(empty_morph) as ds:
    bm={n:i+1 for i,n in enumerate(ds.descriptions)}
    free=ds.read(bm['building_distance_m'])
    inside=ds.read(bm['building_inside_distance_m'])
    assert np.all(free[valid]==5000)
    assert np.all(inside[valid]==0)

# Pixels outside the Bangladesh validity mask must not act as open-space targets
# for the local inside-building distance transform.
coast_cov=np.zeros((h,w),np.uint16)
coast_cov[5:15,20:80]=8000
coast_cov[~valid]=65535
coast_height=np.zeros((h,w),np.uint16)
coast_height[5:15,20:80]=150
coast_height[~valid]=65535
coast_core=TEST/'coastal_building_core.tif'
write_raster(coast_core,'uint16',65535,core_names,[coast_cov,coast_height])
coast_morph=TEST/'coastal_morphology.tif'
subprocess.run([
    sys.executable,str(ROOT/'scripts/06_python_derive_autonomous_morphology.py'),
    '--building-core',str(coast_core),'--morphology-base',str(minimal_base),
    '--output',str(coast_morph)
],check=True)
with rasterio.open(coast_morph) as ds:
    bm={n:i+1 for i,n in enumerate(ds.descriptions)}
    inside=ds.read(bm['building_inside_distance_m'])
    # Row 5 is 100 m from the first valid non-building row (15), not 10 m from
    # the invalid row above the Bangladesh mask.
    assert inside[5,50] == 100, inside[5,50]

# Morphology must reject optional rasters that are not on the exact same grid.
shifted_small=TEST/'shifted_roads_small.tif'
with rasterio.open(road_small) as src:
    prof=src.profile.copy(); prof.update(transform=Affine(10,0,500005,0,-10,2601000))
    with rasterio.open(shifted_small,'w',**prof) as dst:
        for idx in range(1,src.count+1):
            dst.write(src.read(idx),idx); dst.set_band_description(idx,src.descriptions[idx-1])
misaligned=subprocess.run([
    sys.executable,str(ROOT/'scripts/06_python_derive_autonomous_morphology.py'),
    '--building-core',str(core),'--morphology-base',str(base),
    '--roads',str(shifted_small),'--output',str(TEST/'bad_morph.tif')
],capture_output=True,text=True)
assert misaligned.returncode!=0 and 'roads grid is not identical' in (misaligned.stderr+misaligned.stdout)

# Master stack decoder and duplicate-input rejection.
master=TEST/'master.tif'
subprocess.run([
    sys.executable,str(ROOT/'scripts/08_python_build_master_stack.py'),
    '--inputs',str(core),str(base),
    '--mask-reference',str(core),'--expected-band-count','10',
    '--output',str(master)
],check=True)
with rasterio.open(master) as ds:
    bm={n:i+1 for i,n in enumerate(ds.descriptions)}
    assert 'bldg_height_mean_cell_m_2023' in bm
    assert 'terrain_slope_deg_src30m' in bm
    assert np.isclose(ds.read(bm['bldg_height_mean_cell_m_2023'])[50,50],12.0)
    assert np.isclose(ds.read(bm['terrain_slope_deg_src30m'])[50,50],5.0)
    assert np.all(ds.read(bm['terrain_slope_deg_src30m'])[:5,:]==-9999.0)
proc=subprocess.run([
    sys.executable,str(ROOT/'scripts/08_python_build_master_stack.py'),
    '--inputs',str(core),str(core),'--expected-band-count','4',
    '--output',str(TEST/'dup.tif')
],capture_output=True,text=True)
assert proc.returncode!=0 and 'Duplicate input' in (proc.stderr+proc.stdout)

# Duplicate decoded names must use stable product namespaces, never tile IDs,
# and master-band order must be independent of CLI input order.
road_named=TEST/f'small_{tile_id}_roads_10m.tif'
morph_named=TEST/f'small_{tile_id}_morphology_10m.tif'
shutil.copy2(road_small,road_named)
shutil.copy2(morph,morph_named)
namespace_master_a=TEST/'namespace_master_a.tif'
namespace_master_b=TEST/'namespace_master_b.tif'
for supplied,output in [
    ([road_named,morph_named],namespace_master_a),
    ([morph_named,road_named],namespace_master_b),
]:
    subprocess.run([
        sys.executable,str(ROOT/'scripts/08_python_build_master_stack.py'),
        '--inputs',*[str(path) for path in supplied],
        '--expected-band-count','22',
        '--output',str(output),
        '--manifest',str(output.with_suffix('.json'))
    ],check=True)
for output in (namespace_master_a,namespace_master_b):
    manifest=json.loads(output.with_suffix('.json').read_text())
    assert Path(manifest['common_mask_reference']).name==road_named.name
with rasterio.open(namespace_master_a) as first, rasterio.open(namespace_master_b) as second:
    assert first.descriptions == second.descriptions
    descriptions=list(first.descriptions)
    assert 'osm_roads__road_width_m' in descriptions
    assert 'derived_morphology__road_width_m' in descriptions
    assert 'osm_roads__road_orientation_deg' in descriptions
    assert 'derived_morphology__road_orientation_deg' in descriptions
    assert not any(tile_id.lower() in name.lower() for name in descriptions)

# Master inputs must have complete and internally unique band descriptions.
missing_desc=TEST/'missing_description.tif'
profile=dict(driver='GTiff',width=w,height=h,count=1,dtype='int16',crs=crs,transform=transform,nodata=-32768,compress='DEFLATE',tiled=True,blockxsize=32,blockysize=32)
with rasterio.open(missing_desc,'w',**profile) as ds:
    ds.write(np.zeros((h,w),dtype=np.int16),1)
missing_proc=subprocess.run([
    sys.executable,str(ROOT/'scripts/08_python_build_master_stack.py'),
    '--inputs',str(missing_desc),'--expected-band-count','1',
    '--output',str(TEST/'missing_description_master.tif')
],capture_output=True,text=True)
assert missing_proc.returncode!=0 and 'missing band descriptions' in (missing_proc.stderr+missing_proc.stdout)

duplicate_desc=TEST/'duplicate_description.tif'
profile2=profile.copy(); profile2['count']=2
with rasterio.open(duplicate_desc,'w',**profile2) as ds:
    ds.write(np.zeros((h,w),dtype=np.int16),1); ds.set_band_description(1,'duplicate')
    ds.write(np.ones((h,w),dtype=np.int16),2); ds.set_band_description(2,'duplicate')
duplicate_desc_proc=subprocess.run([
    sys.executable,str(ROOT/'scripts/08_python_build_master_stack.py'),
    '--inputs',str(duplicate_desc),'--expected-band-count','2',
    '--output',str(TEST/'duplicate_description_master.tif')
],capture_output=True,text=True)
assert duplicate_desc_proc.returncode!=0 and 'duplicate band descriptions' in (duplicate_desc_proc.stderr+duplicate_desc_proc.stdout)

incomplete=subprocess.run([
    sys.executable,str(ROOT/'scripts/08_python_build_master_stack.py'),
    '--inputs',str(core),str(base),'--expected-band-count','183',
    '--output',str(TEST/'incomplete.tif')
],capture_output=True,text=True)
assert incomplete.returncode!=0 and 'expected 183' in (incomplete.stderr+incomplete.stdout)
master_overwrite=subprocess.run([
    sys.executable,str(ROOT/'scripts/08_python_build_master_stack.py'),
    '--inputs',str(core),str(base),'--expected-band-count','10',
    '--output',str(core)
],capture_output=True,text=True)
assert master_overwrite.returncode!=0 and 'must not overwrite' in (master_overwrite.stderr+master_overwrite.stdout)
morph_overwrite=subprocess.run([
    sys.executable,str(ROOT/'scripts/06_python_derive_autonomous_morphology.py'),
    '--building-core',str(core),'--morphology-base',str(base),
    '--output',str(core)
],capture_output=True,text=True)
assert morph_overwrite.returncode!=0 and 'must not overwrite' in (morph_overwrite.stderr+morph_overwrite.stdout)
morph_duplicate=subprocess.run([
    sys.executable,str(ROOT/'scripts/06_python_derive_autonomous_morphology.py'),
    '--building-core',str(core),'--morphology-base',str(base),
    '--roads',str(core),'--output',str(TEST/'duplicate_morphology_input.tif')
],capture_output=True,text=True)
assert morph_duplicate.returncode!=0 and 'Duplicate input raster paths' in (morph_duplicate.stderr+morph_duplicate.stdout)

# Case-insensitive raster discovery.
upper=TEST/'UPPER.TIF'
shutil.copy2(road_tif,upper)
assert upper in m09.discover([TEST])

# Organizer test including current grid name.
org=TEST/'organizer'; source=org/'source'; project=org/'project'; source.mkdir(parents=True); project.mkdir()
(source/'grid_bd_rf_10m_tiles.geojson').write_text('{}')
(source/'grid_bd_rf_10m_tiles.json').write_text('{}')
(source/f'building_core_10m_{tile_id}.tif').write_bytes(b'x')
(source/f'aux_vegetation_10m_{tile_id}.tif').write_bytes(b'x')
(source/f'building_polygons_{tile_id}.geojson').write_text('{}')
subprocess.run([sys.executable,str(ROOT/'scripts/10_python_organize_drive_exports.py'),'--source',str(source),'--project-root',str(project)],check=True)
assert (project/'gee_exports/grid/grid_bd_rf_10m_tiles.geojson').exists()
assert (project/'gee_exports/grid/grid_bd_rf_10m_tiles.json').exists()
assert (project/f'gee_exports/building_core_10m/building_core_10m_{tile_id}.tif').exists()
assert (project/f'gee_exports/aux_vegetation_10m/aux_vegetation_10m_{tile_id}.tif').exists()
assert (project/f'gee_exports/building_polygons/building_polygons_{tile_id}.geojson').exists()
organizer_same_dir=project/'gee_exports/building_core_10m'
organizer_same=subprocess.run([
    sys.executable,str(ROOT/'scripts/10_python_organize_drive_exports.py'),
    '--source',str(organizer_same_dir),'--project-root',str(project)
],capture_output=True,text=True)
assert organizer_same.returncode!=0 and 'same file' in (organizer_same.stderr+organizer_same.stdout)



# Complete 221-band extended-master assembly.
core183=TEST/f'rf_master_10m_{tile_id}.tif'
core_names_183=[f'core_band_{i:03d}' for i in range(1,184)]
core_profile=dict(driver='GTiff',width=w,height=h,count=183,dtype='float32',crs=crs,transform=transform,nodata=-9999.0,compress='DEFLATE',tiled=True,blockxsize=32,blockysize=32)
with rasterio.open(core183,'w',**core_profile) as ds:
    for i,name in enumerate(core_names_183,1):
        arr=np.full((h,w),float(i),dtype=np.float32); arr[~valid]=-9999.0
        ds.write(arr,i); ds.set_band_description(i,name)

def write_aux(path,count,dtype,nodata,prefix):
    names=[f'{prefix}_{i:02d}' for i in range(1,count+1)]
    arrays=[]
    for i in range(count):
        arr=np.full((h,w),i+1,dtype=np.float32); arr[~valid]=nodata
        arrays.append(arr)
    write_raster(path,dtype,nodata,names,arrays)

aux_veg=TEST/f'aux_vegetation_10m_{tile_id}.tif'; write_aux(aux_veg,9,'float32',-9999.0,'auxveg')
aux_hc=TEST/f'aux_hydrology_continuous_10m_{tile_id}.tif'; write_aux(aux_hc,11,'float32',-9999.0,'auxhyd')
aux_hk=TEST/f'aux_hydrology_classes_10m_{tile_id}.tif'; write_aux(aux_hk,2,'int16',-32768,'auxhydclass')
aux_sc=TEST/f'aux_settlement_continuous_10m_{tile_id}.tif'; write_aux(aux_sc,8,'float32',-9999.0,'auxset')
aux_sk=TEST/f'aux_settlement_classes_10m_{tile_id}.tif'; write_aux(aux_sk,1,'int16',-32768,'auxsetclass')
road_aux_small=TEST/f'{tile_id}_road_aux_10m_small.tif'; write_aux(road_aux_small,7,'int16',-32768,'roadaux')
extended=TEST/f'rf_extended_master_10m_{tile_id}.tif'
subprocess.run([
    sys.executable,str(ROOT/'scripts/13_python_build_extended_master_stack.py'),
    '--core-master',str(core183),
    '--aux-vegetation',str(aux_veg),
    '--aux-hydrology-continuous',str(aux_hc),
    '--aux-hydrology-classes',str(aux_hk),
    '--aux-settlement-continuous',str(aux_sc),
    '--aux-settlement-classes',str(aux_sk),
    '--road-aux',str(road_aux_small),
    '--output',str(extended),'--require-complete'
],check=True)
with rasterio.open(extended) as ds:
    assert ds.count==221
    assert ds.descriptions[0]=='core_band_001'
    assert ds.descriptions[-1]=='roadaux_07'
extended_validation=m09.validate(extended,False,False)
assert extended_validation['status']=='PASS', extended_validation

# Selected-tile building polygon enrichment.
buildings_file=TEST/'buildings.geojson'
buildings_gdf=gpd.GeoDataFrame(
    {'building_id':['b1']},
    geometry=[box(500100,2600100,500140,2600140)],
    crs=crs,
)
buildings_gdf.to_file(buildings_file,driver='GeoJSON')
enriched_file=TEST/'buildings_enriched.gpkg'
subprocess.run([
    sys.executable,str(ROOT/'scripts/12_python_enrich_building_polygons.py'),
    '--buildings',str(buildings_file),'--output',str(enriched_file),
    '--context-raster',str(road_tif)
],check=True)
enriched=gpd.read_file(enriched_file)
assert 'shape_compactness_4piA_P2' in enriched.columns
assert 'road_distance_m' in enriched.columns
assert np.isclose(float(enriched.loc[0,'shape_area_m2']),1600.0)

# Static GEE scientific-contract checks not executable offline.
script02=(ROOT/'gee/02_gee_export_rf_tile.js').read_text()
script04=(ROOT/'gee/04_gee_export_autonomous_metrics.js').read_text()
script05=(ROOT/'gee/05_gee_canopy_height_model.js').read_text()
assert 'terrainDirectionValid30 = slope30.gte(0.1)' in script02
assert ".where(terrainDirectionValid30.not(), 0)" in script02
assert "function aggregateNativeTo10" in script02
assert "var neighborhoodAreaM2 = ee.Image.pixelArea()" in script02
assert ".multiply(10000)" in script02
assert "fractionalCountNative" in script02
assert "aggregateNativeTo10(\n  fractionalCountNative" in script02
assert "fractionalCount4" not in script02
assert "temporal_bldg_count_250m_x10" in script02
assert "temporal_bldg_count_250m_x100" not in script02
assert "var waterSearchGeom = tileGeom.buffer(" in script02
assert "WATER_DISTANCE_MAX_M + OUTPUT_SCALE_M" in script02
assert ".filterBounds(waterSearchGeom)" in script02
assert "dwWaterForDistance.gte(0.50)" in script02
assert "function alignExtensiveArea10" in script02
assert "sourcePixelArea = ee.Image.pixelArea().reproject(sourceProjection)" in script02
assert "sourceFraction.reduceResolution" in script02
assert "select('built_surface').resample('bilinear')" not in script02
assert "var hillshade10 = alignComputedTerrain10" in script02
assert "var elevation10 = copernicusDsm.reproject(proj10)" in script02
assert "alignComputedTerrain10(dsm30" not in script02
assert "function alignComputedTerrain10(image, name) {\n  return image.resample('bilinear')" in script02
assert "building_inside_distance_m" in script04
assert ".divide(OUTPUT_SCALE_M)" in script04
assert "buildingGradient.select('y').multiply(-1).divide(OUTPUT_SCALE_M)" in script04
assert "var vegetationGradY = treeGradient.select('y')" in script04
assert "meaningfulBuildingEdge.toFloat()" in script04
assert "gradY.atan2(gradX).add(Math.PI / 2)" in script04
assert 'var TRAINING_YEAR = 2022;' in script05
assert 'var GEDI_LABEL_START = ee.Date.fromYMD(TRAINING_YEAR, 1, 1);' in script05
assert 'var GEDI_LABEL_END = ee.Date.fromYMD(TRAINING_YEAR + 1, 1, 1);' in script05
assert 'buildPredictors(trainingRegion, TRAINING_YEAR)' in script05
assert 'buildPredictors(processingGeom, MODEL_YEAR)' in script05
assert "MIN_TRAINING_SAMPLES" in script05
script06=(ROOT/'scripts/06_python_derive_autonomous_morphology.py').read_text()
assert 'local_height_50m / 30.0' in script06
assert 'canopy_height / 30.0' in script06
assert 'nanpercentile' not in script06
script07=(ROOT/'scripts/07_python_fetch_osm_roads.py').read_text()
assert 'distance_max_m) + ROAD_GEOMETRY_MARGIN_M' in script07
assert 'bangladesh-latest-free.gpkg.zip' in script07
assert '--output-aux-raster' in script07
script_aux=(ROOT/'gee/06_gee_export_auxiliary_context_10m.js').read_text()
assert "MERIT/Hydro/v1_0_1" in script_aux
assert "JRC/GHSL/P2023A/GHS_POP/2020" in script_aux
assert "short-veg-height_m" in script_aux
assert "aux_settlement_classes_10m" in script_aux
script_buildings=(ROOT/'gee/07_gee_export_building_polygons.js').read_text()
assert 'compactness_4piA_P2' in script_buildings
assert 'Export.table.toDrive' in script_buildings

# Notebook/project references.
nb=json.load(open(ROOT/'colab/Bangladesh_RF_10m_pipeline.ipynb'))
text=''.join(''.join(c.get('source',[])) for c in nb['cells'])
assert 'grid_bd_rf_10m_tiles.geojson' in text
assert "path.suffix.lower() in {'.tif', '.tiff'}" in text
assert '--building-morph' in text
assert all(c.get('id') for c in nb['cells'])
for label in ['BUILDING_MASKS','BUILDING_CORE','BUILDING_MORPH','CLUTTER_CLASSES','CLUTTER_CONTINUOUS','TERRAIN','SEASONAL_CONTINUOUS','SEASONAL_CLASSES','CANOPY_CONTINUOUS','CANOPY_CLASSES','ROAD_RASTER','MORPH_OUT']:
    assert label in text

summary={
 'decoder_circular_kernel_and_fixed_scaling_unit_tests':'PASS','osm_exact_grid':'PASS','empty_road_distance_and_orientation_nodata':'PASS',
 'strict_validator_and_optional_empty_bands':'PASS','shifted_grid_rejected':'PASS','morphology_nodata_units_halo_and_empty_fallback':'PASS','misaligned_optional_rejected':'PASS',
 'halo_inside_distance_orientation_and_coast_mask':'PASS','terrain_flat_direction_neutrality_contract':'PASS','building_count_conservation_and_edge_tangent_contract':'PASS','canopy_temporally_matched_training_contract':'PASS','master_decode_common_mask_and_stable_schema':'PASS','duplicate_input_and_band_description_rejected':'PASS',
 'incomplete_master_and_destructive_output_rejected':'PASS','osm_grid_contract':'PASS','geofabrik_local_extract_normalization':'PASS',
 'uppercase_discovery':'PASS','organizer_json_auxiliary_and_same_file_guard':'PASS','restored_auxiliary_contracts':'PASS','extended_221_band_master':'PASS','building_polygon_enrichment':'PASS','notebook_references':'PASS'
}
(TEST/'functional_test_results.json').write_text(json.dumps(summary,indent=2))
print(json.dumps(summary,indent=2))
