# -*- coding: utf-8 -*-
import arcpy
import os

arcpy.env.overwriteOutput = True

# =========================
# 参数
# =========================
out_gdb = arcpy.env.scratchGDB
print("临时gdb:", out_gdb)

out_dir= r"E:\Users\zhuawawa\Desktop\test\file"
las_folder = r"E:\Users\zhuawawa\Desktop\test\file\build.las"   # LAS文件夹
building_shp = r"E:\Users\zhuawawa\Desktop\test\file\build.shp"
cell_size = 0.5

# =========================
# 输出（全部进GDB）
# =========================
lasd = os.path.join(out_dir, "data.lasd")
dsm = os.path.join(out_gdb, "DSM")
dtm = os.path.join(out_gdb, "DTM")
ndsm = os.path.join(out_gdb, "nDSM")
building_in = os.path.join(out_gdb, "building_in")
height_table = os.path.join(out_gdb, "height_table")
building_out = os.path.join(out_gdb, "building_height")

# =========================
# Step 1 创建 LAS Dataset
# =========================
print("创建 LAS Dataset...")
arcpy.management.CreateLasDataset(
    input=las_folder,
    out_las_dataset=lasd,
)

# =========================
# Step 2 分类
# =========================
print("LAS 分类...")
arcpy.ddd.ClassifyLasGround(lasd)
arcpy.ddd.ClassifyLasBuilding(lasd)

# =========================
# Step 3 DSM（关键：MAX）
# =========================
print("生成 DSM...")

arcpy.conversion.LasDatasetToRaster(
    lasd,
    dsm,
    value_field="ELEVATION",
    # interpolation_type="BINNING MAXIMUM NATURAL_NEIGHBOR",
    sampling_type="CELLSIZE",
    sampling_value=cell_size
)





# =========================
# Step 4 DTM（地面）
# =========================
print("生成 DTM...")

ground_layer = "ground_layer"
arcpy.management.MakeLasDatasetLayer(
    lasd,
    ground_layer,
    class_code=[2]
)

arcpy.conversion.LasDatasetToRaster(
    ground_layer,
    dtm,
    value_field="ELEVATION",
    # interpolation_type="TRIANGULATION LINEAR WINDOW_SIZE 10",
    sampling_type="CELLSIZE",
    sampling_value=cell_size
)

# =========================
# Step 5 nDSM
# =========================
print("计算 nDSM...")

ndsm_raster = arcpy.sa.Minus(dsm, dtm)
ndsm_raster.save(ndsm)

# =========================
# Step 6 建筑面内缩
# =========================
print("建筑面内缩...")

arcpy.analysis.Buffer(
    building_shp,
    building_in,
    "-0.5 Meters"
)

# =========================
# Step 7 Zonal（P95）
# =========================
print("计算建筑高度（P95）...")

arcpy.sa.ZonalStatisticsAsTable(
    in_zone_data=building_in,
    zone_field="OBJECTID",
    in_value_raster=ndsm,
    out_table=height_table,
    statistics_type="PERCENTILE",
    percentile_values=[95]
)

# =========================
# Step 8 回写结果
# =========================
print("写入结果...")

arcpy.management.CopyFeatures(building_shp, building_out)

# 安全检查
if not arcpy.Exists(building_out):
    raise Exception("building_out 创建失败")

# 字段
fields = [f.name for f in arcpy.ListFields(building_out)]
if "height" not in fields:
    arcpy.management.AddField(building_out, "height", "DOUBLE")

# Join
arcpy.management.JoinField(
    building_out,
    "OBJECTID",
    height_table,
    "OBJECTID",
    ["PCT95"]
)

# 计算
arcpy.management.CalculateField(
    building_out,
    "height",
    "!PCT95!",
    "PYTHON3"
)

print("完成！输出：", building_out)