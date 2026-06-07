from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from semantic_sql.adapters import connect_demo  # noqa: E402
from semantic_sql.execute import Executor  # noqa: E402
from semantic_sql.registry import Registry  # noqa: E402

REGISTRY_PATH = REPO_ROOT / "demo" / "registry.yaml"


@pytest.fixture(scope="session")
def registry() -> Registry:
    return Registry.load(REGISTRY_PATH)


@pytest.fixture(scope="session")
def con():
    connection = connect_demo(sf=0.01)
    yield connection
    connection.close()


@pytest.fixture()
def executor(con):
    return Executor(con)
