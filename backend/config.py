from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    project_root: Path = Path(__file__).resolve().parents[1]

    # Multiple named raw-CSV datasets can live side by side under
    # datasets_dir (e.g. data/raw_datasets/normal_operations,
    # data/raw_datasets/degraded_fleet) - see ai/demo/orchestration.py's
    # list_datasets()/resolve_dataset_dir(). raw_data_dir stays as a plain
    # overridable field (still just RAW_DATA_DIR env var away) so a single-
    # dataset deployment doesn't need to think about any of this - it's the
    # dataset actually used whenever no dataset name is given.
    datasets_dir: Path = project_root / "data" / "raw_datasets"
    default_dataset: str = "multi_station_cloud"
    raw_data_dir: Path = project_root / "data" / "raw_datasets" / "multi_station_cloud"

    processed_data_dir: Path = project_root / "data" / "processed"

    # Asset model configuration (health weights per asset type, vehicle class
    # registry) - Phase 1 addendum §11/§12. See ai/asset_config.py. A missing
    # file means "no overrides": every engine with in-code defaults keeps
    # working, so a deployment that doesn't ship this file still runs.
    asset_models_config: Path = project_root / "config" / "asset_models.json"

    # Databricks (used in Step 2+)
    databricks_host: str = ""
    databricks_token: str = ""
    databricks_catalog: str = "asset_intelligence"
    databricks_schema: str = "poc"

    # AI Copilot (step 7) - Anthropic Claude. If anthropic_api_key is unset, the
    # copilot degrades to structured-data-only responses instead of failing
    # requests - see ai/copilot/llm.py.
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-opus-5"


settings = Settings()
