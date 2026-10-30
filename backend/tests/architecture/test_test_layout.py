"""The backend test layout from Technical Design §14.1 exists and is discoverable."""

from pathlib import Path

import pytest

TESTS_DIR = Path(__file__).resolve().parents[1]

TEST_PACKAGES = ["unit", "contract", "analyzers", "regression", "persistence", "orchestrator", "api", "e2e", "architecture"]


def test_conftest_and_fixtures_directory_exist() -> None:
    assert (TESTS_DIR / "conftest.py").is_file()
    assert (TESTS_DIR / "fixtures").is_dir()


@pytest.mark.parametrize("package", TEST_PACKAGES)
def test_test_package_exists(package: str) -> None:
    assert (TESTS_DIR / package / "__init__.py").is_file()


def test_fixtures_directory_holds_no_tests() -> None:
    # Fixtures are data (spec §4.1), not test modules.
    assert not list((TESTS_DIR / "fixtures").rglob("test_*.py"))
