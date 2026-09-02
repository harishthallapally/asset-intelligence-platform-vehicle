# Databricks notebook source
# MAGIC %md
# MAGIC # Step 1 — Ingest Sample CSVs to Delta (Bronze Layer)
# MAGIC
# MAGIC Run this notebook in Databricks after uploading the sample CSVs to DBFS or a Unity Catalog volume.
# MAGIC
# MAGIC **Widgets**
# MAGIC - `source_path`: path to folder containing the 5 CSV files
# MAGIC - `catalog`: Unity Catalog name (default: asset_intelligence)
# MAGIC - `schema`: schema name (default: poc)

# COMMAND ----------

dbutils.widgets.text("source_path", "/Volumes/asset_intelligence/poc/raw", "Source CSV folder")
dbutils.widgets.text("catalog", "asset_intelligence", "Catalog")
dbutils.widgets.text("schema", "poc", "Schema")

source_path = dbutils.widgets.get("source_path")
catalog = dbutils.widgets.get("catalog")
schema = dbutils.widgets.get("schema")

tables = [
    "station_dock_master",
    "swap_records",
    "charger_data",
    "battery_data",
    "peripheral_data",
]

# COMMAND ----------

spark.sql(f"CREATE CATALOG IF NOT EXISTS {catalog}")
spark.sql(f"CREATE SCHEMA IF NOT EXISTS {catalog}.{schema}")

for table in tables:
    csv_path = f"{source_path}/{table}.csv"
    bronze_table = f"{catalog}.{schema}.bronze_{table}"

    df = (
        spark.read.option("header", True)
        .option("inferSchema", True)
        .csv(csv_path)
    )

    # Parse known timestamp columns
    timestamp_cols = {
        "swap_records": ["timestamp_start", "timestamp_end"],
        "charger_data": ["timestamp"],
        "battery_data": ["timestamp", "last_charge_timestamp", "last_swap_timestamp"],
        "peripheral_data": ["timestamp"],
    }.get(table, [])

    for col in timestamp_cols:
        if col in df.columns:
            df = df.withColumn(col, df[col].cast("timestamp"))

    df.write.format("delta").mode("overwrite").saveAsTable(bronze_table)
    print(f"Loaded {bronze_table} from {csv_path}")

# COMMAND ----------

# Build silver asset master (charger/dock = monitorable asset)
spark.sql(f"""
CREATE OR REPLACE TABLE {catalog}.{schema}.silver_asset_master AS
-- asset_id combines station_id + dock_id so IDs stay globally unique across
-- multiple stations (dock_id alone, e.g. "D05", only unique within one station).
SELECT
  CONCAT('QIS-', REGEXP_EXTRACT(station_id, '(\\d+)$', 1), '-', REGEXP_EXTRACT(dock_id, '(\\d+)$', 1)) AS asset_id,
  station_id,
  dock_id,
  charger_id,
  -- Common asset model (Phase 1 addendum §4): asset_type is the FAMILY,
  -- the old flat 'QIS_DOCK' value is now the sub-type. Mirrors
  -- build_asset_master() in ai/ingestion/pipeline.py.
  'QIS' AS asset_type,
  'QIS_DOCK' AS asset_sub_type,
  station_id AS location,
  'ACTIVE' AS status,
  row_number,
  dock_position,
  dock_status AS operational_status
FROM {catalog}.{schema}.bronze_station_dock_master
""")

display(spark.table(f"{catalog}.{schema}.silver_asset_master"))
