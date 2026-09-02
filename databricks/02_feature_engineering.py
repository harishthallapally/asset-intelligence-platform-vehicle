# Databricks notebook source
# MAGIC %md
# MAGIC # Step 2 — Feature Engineering (Silver Layer)
# MAGIC
# MAGIC Requires Step 1 bronze tables. Run locally first is NOT required — this is the
# MAGIC cloud equivalent once CSVs are uploaded to a volume.

# COMMAND ----------

dbutils.widgets.text("catalog", "asset_intelligence", "Catalog")
dbutils.widgets.text("schema", "poc", "Schema")

catalog = dbutils.widgets.get("catalog")
schema = dbutils.widgets.get("schema")

# COMMAND ----------

spark.sql(f"""
CREATE OR REPLACE TABLE {catalog}.{schema}.silver_charger_daily AS
SELECT
  CONCAT('QIS-', REGEXP_EXTRACT(station_id, '(\\d+)$', 1), '-', REGEXP_EXTRACT(dock_id, '(\\d+)$', 1)) AS asset_id,
  DATE(timestamp) AS date,
  AVG(charger_temperature_c) AS charger_temperature_mean,
  MAX(charger_temperature_c) AS charger_temperature_max,
  STDDEV(charger_temperature_c) AS charger_temperature_std,
  AVG(charging_duration_sec) AS charging_duration_mean,
  MAX(charging_duration_sec) AS charging_duration_max,
  AVG(output_current_a) AS output_current_mean,
  STDDEV(output_current_a) AS output_current_std,
  AVG(efficiency_percent) AS efficiency_mean,
  MIN(efficiency_percent) AS efficiency_min,
  AVG(CASE WHEN communication_status = 'OFFLINE' THEN 1.0 ELSE 0.0 END) AS offline_rate,
  SUM(CASE WHEN fault_code IS NOT NULL THEN 1 ELSE 0 END) AS fault_count
FROM {catalog}.{schema}.bronze_charger_data
GROUP BY 1, 2
""")

spark.sql(f"""
CREATE OR REPLACE TABLE {catalog}.{schema}.silver_asset_baselines AS
SELECT
  asset_id,
  AVG(charger_temperature_mean) AS charger_temperature_mean,
  STDDEV(charger_temperature_mean) AS charger_temperature_std,
  AVG(charging_duration_mean) AS charging_duration_mean,
  STDDEV(charging_duration_mean) AS charging_duration_std,
  AVG(efficiency_mean) AS efficiency_mean,
  AVG(offline_rate) AS offline_rate,
  AVG(fault_count) AS fault_count
FROM {catalog}.{schema}.silver_charger_daily
GROUP BY asset_id
""")

display(spark.table(f"{catalog}.{schema}.silver_asset_baselines"))
