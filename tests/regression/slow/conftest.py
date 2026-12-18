"""This file contains slow regression-specific pytest configuration settings."""

from __future__ import annotations

import os

import pytest


@pytest.fixture(scope="module")
def data_directory(request: pytest.FixtureRequest) -> str | None:
    """Resolve the slow regression data root from --data-directory or PIPELINE_TESTDATA_LARGE."""
    big_data_dir = request.config.getoption('--data-directory') or os.environ.get('PIPELINE_TESTDATA_LARGE')
    if not big_data_dir:
        return None

    big_data_dir = os.path.abspath(os.path.expanduser(big_data_dir))
    if not os.path.isdir(big_data_dir):
        pytest.skip(f'Slow test data directory does not exist: {big_data_dir}')

    return big_data_dir
