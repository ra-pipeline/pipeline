"""Offline unit tests for CleanBaseInputs multi-MS SPW resolution."""

from __future__ import annotations

from types import SimpleNamespace
from unittest import mock

from pipeline.hif.tasks.tclean.cleanbase import CleanBaseInputs
from pipeline.infrastructure import launcher


def test_cleanbase_inputs_spw_aggregates_across_sparse_measurement_sets() -> None:
    """Verify CleanBaseInputs.spw collects unique SPWs beyond measurement_sets[0]."""
    ms_sparse = SimpleNamespace(get_spectral_windows=lambda: [SimpleNamespace(id=0)])
    ms_full = SimpleNamespace(
        get_spectral_windows=lambda: [SimpleNamespace(id=0), SimpleNamespace(id=2), SimpleNamespace(id=5)]
    )
    context = mock.MagicMock(spec=launcher.Context)
    context.observing_run = SimpleNamespace(measurement_sets=[ms_sparse, ms_full])
    inputs = CleanBaseInputs.__new__(CleanBaseInputs)
    inputs.context = context

    assert inputs.spw == '0,2,5'
