"""Shared test fixtures: one Spark session for all tests, and the jobs folder on sys.path."""

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "jobs"))


@pytest.fixture(scope="session")
def spark():
    """A Spark Connect session (tests build tiny DataFrames; no tables are touched)."""
    from pyspark.sql import SparkSession

    return SparkSession.builder.remote(os.environ.get("SPARK_REMOTE", "sc://127.0.0.1:15002")).getOrCreate()
