"""Shared fixtures: one Spark Connect session, the jobs folder on sys.path, and throwaway tables.

The tests create tables named lakehouse.iceberg_course.test_<random>_* and drop them (PURGE)
at the end, so they never touch bronze/silver/gold.
"""

import os
import sys
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "jobs"))

NAMESPACE = "lakehouse.iceberg_course"


@pytest.fixture(scope="session")
def spark():
    from pyspark.sql import SparkSession

    session = SparkSession.builder.remote(os.environ.get("SPARK_REMOTE", "sc://127.0.0.1:15002")).getOrCreate()
    session.sql(f"CREATE NAMESPACE IF NOT EXISTS {NAMESPACE}")
    return session


@pytest.fixture
def tables(spark):
    """(source, target) names unique to this test; both dropped afterwards."""
    prefix = f"{NAMESPACE}.test_{uuid.uuid4().hex[:8]}"
    source, target = f"{prefix}_bronze", f"{prefix}_silver"
    yield source, target
    for t in (source, target):
        spark.sql(f"DROP TABLE IF EXISTS {t} PURGE")
