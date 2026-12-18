"""Offline unit tests for sparse-MS and N-to-1 SPW handling in CheckProductSizeHeuristics."""

from __future__ import annotations

from types import SimpleNamespace
from unittest import mock

import pytest

import pipeline.domain.measures as measures
from pipeline.domain.observingrun import ObservingRun
from pipeline.hif.heuristics.checkproductsize import CheckProductSizeHeuristics


def _make_spw(
    spw_id: int,
    *,
    num_channels: int = 100,
    centre_ghz: float = 230.0,
    eff_bw_hz: float = 1.0e6,
    chan_width_hz: float = 1.0e6,
) -> mock.MagicMock:
    """Create a mock SpectralWindow with channel count, center frequency, and widths."""
    spw = mock.MagicMock()
    spw.id = spw_id
    spw.num_channels = num_channels
    spw.centre_frequency = measures.Frequency(centre_ghz, measures.FrequencyUnits.GIGAHERTZ)
    ch0 = mock.MagicMock()
    ch0.effective_bw = measures.Frequency(eff_bw_hz, measures.FrequencyUnits.HERTZ)
    ch0.getWidth.return_value = measures.Frequency(chan_width_hz, measures.FrequencyUnits.HERTZ)
    spw.channels = [ch0]
    return spw


def test_calculate_sizes_uses_max_nchan_across_sparse_and_n_to_1_contributors() -> None:
    """Verify calculate_sizes resolves cube nchan beyond measurement_sets[0]."""
    ms_sparse = mock.MagicMock()
    spw_narrow = _make_spw(2, num_channels=128)
    spw_wide = _make_spw(5, num_channels=512)
    ms_full = mock.MagicMock()
    ms_full.get_spectral_window.side_effect = lambda sid: {2: spw_narrow, 5: spw_wide}.get(int(sid))

    obs_run = mock.MagicMock(spec=ObservingRun)
    obs_run.measurement_sets = [ms_sparse, ms_full]
    obs_run.virtual2real_spw_ids.side_effect = lambda _spw, ms: [2, 5] if ms is ms_full else []

    context = SimpleNamespace(observing_run=obs_run, processing_intents=set())
    heuristics = CheckProductSizeHeuristics(SimpleNamespace(context=context))

    cubesizes, maxcubesize, _, _ = heuristics.calculate_sizes([
        {'imsize': [1000, 1000], 'nbin': 1, 'specmode': 'cube', 'spw': '0', 'field': 'TARGET_A'}
    ])

    expected_gb = 4.0 * 1000 * 1000 * 512 / 1 / 1e9
    assert cubesizes['0'] == pytest.approx(expected_gb)
    assert maxcubesize == pytest.approx(expected_gb)


def test_get_spw_contributors_handles_sparse_ms_and_n_to_1() -> None:
    """Verify _get_spw_contributors gathers all SpectralWindows across sparse MSes."""
    ms_sparse = mock.MagicMock()
    spw2 = _make_spw(2, num_channels=480, centre_ghz=240.0, eff_bw_hz=2.667e6, chan_width_hz=1.0e6)
    spw5 = _make_spw(5, num_channels=960, centre_ghz=220.0, eff_bw_hz=1.0e6, chan_width_hz=1.0e6)
    ms_full = mock.MagicMock()
    ms_full.get_spectral_window.side_effect = lambda sid: {2: spw2, 5: spw5}.get(int(sid))

    obs_run = mock.MagicMock(spec=ObservingRun)
    obs_run.measurement_sets = [ms_sparse, ms_full]
    obs_run.virtual2real_spw_ids.side_effect = lambda spwid, ms: [2, 5] if ms is ms_full and int(spwid) == 0 else []

    context = SimpleNamespace(observing_run=obs_run)
    heuristics = CheckProductSizeHeuristics(SimpleNamespace(context=context))

    contributors = heuristics._get_spw_contributors('0')
    assert [spw.id for spw in contributors] == [2, 5]
