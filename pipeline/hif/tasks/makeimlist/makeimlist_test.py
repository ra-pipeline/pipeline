"""Offline unit tests for Phase 3 multi-MS and N-to-1 SPW helpers in hif_makeimlist."""

from __future__ import annotations

from types import SimpleNamespace
from unittest import mock

import pytest

import pipeline.domain.measures as measures
from pipeline.domain.observingrun import ObservingRun
from pipeline.hif.heuristics.imageparams_base import ImageParamsHeuristics
from pipeline.hif.tasks.makeimlist.makeimlist import MakeImList


def _make_spw(
    spw_id: int,
    *,
    band: str = 'ALMA_RB_06',
    centre_ghz: float = 230.0,
    chan_width_hz: float = 1.0e6,
) -> mock.MagicMock:
    """Create a mock SpectralWindow with band, center frequency, and channel width."""
    spw = mock.MagicMock()
    spw.id = spw_id
    spw.band = band
    spw.centre_frequency = measures.Frequency(centre_ghz, measures.FrequencyUnits.GIGAHERTZ)
    ch0 = mock.MagicMock()
    ch0.getWidth.return_value = measures.Frequency(chan_width_hz, measures.FrequencyUnits.HERTZ)
    spw.channels = [ch0]
    return spw


def test_get_repr_spw_chan_width_hz_skips_sparse_first_ms() -> None:
    """Verify _get_repr_spw_chan_width_hz selects the coarsest contributor across inputs.vis."""
    ms_sparse = mock.MagicMock()
    ms_sparse.name = 'uid___A002_X000000_X000.ms'
    spw_fine = _make_spw(2, chan_width_hz=1.0e6)
    spw_coarse = _make_spw(5, chan_width_hz=4.0e6)
    ms_full = mock.MagicMock()
    ms_full.name = 'uid___A002_X000000_X001.ms'
    ms_full.get_spectral_window.side_effect = lambda sid: {2: spw_fine, 5: spw_coarse}.get(int(sid))

    obs_run = mock.MagicMock(spec=ObservingRun)
    obs_run.get_ms.side_effect = lambda name: ms_full if name == ms_full.name else ms_sparse
    obs_run.virtual2real_spw_ids.side_effect = lambda _spw, ms: [2, 5] if ms is ms_full else []

    heuristics = ImageParamsHeuristics.__new__(ImageParamsHeuristics)
    heuristics.vislist = [ms_sparse.name, ms_full.name]
    heuristics.observing_run = obs_run

    task = MakeImList.__new__(MakeImList)
    task.heuristics = heuristics
    inputs = SimpleNamespace(vis=[ms_sparse.name, ms_full.name], context=SimpleNamespace(observing_run=obs_run))

    assert task._get_repr_spw_chan_width_hz(inputs, 0) == pytest.approx(4.0e6)


def test_collect_band_spws_handles_alma_n_to_1_and_sparse_ms() -> None:
    """Verify _collect_band_spws collects bands across all N-to-1 real SPWs and MSes."""
    spw_b6 = _make_spw(3, band='ALMA_RB_06')
    spw_b7 = _make_spw(7, band='ALMA_RB_07')

    ms0 = mock.MagicMock()
    ms0.name = 'uid___A002_X000000_X000.ms'
    ms0.get_spectral_window.return_value = None

    ms1 = mock.MagicMock()
    ms1.name = 'uid___A002_X000000_X001.ms'
    ms1.get_spectral_window.side_effect = lambda sid: {3: spw_b6, 7: spw_b7}.get(int(sid))

    obs_run = mock.MagicMock(spec=ObservingRun)
    obs_run.get_ms.side_effect = lambda name: ms1 if name == ms1.name else ms0
    obs_run.virtual2real_spw_ids.side_effect = lambda spwid, ms: [3, 7] if ms is ms1 and int(spwid) == 0 else []

    inputs = SimpleNamespace(context=SimpleNamespace(observing_run=obs_run))
    grouped = MakeImList._collect_band_spws(inputs, 'ALMA_INTERFEROMETRY', [[ms0.name, ms1.name]], ['0'])

    assert grouped == {'ALMA_RB_06': ['0'], 'ALMA_RB_07': ['0']}


def test_get_spw_center_frequency_hz_uses_lowest_across_contributors() -> None:
    """Verify _get_spw_center_frequency_hz aggregates across sparse and N-to-1 contributors."""
    spw_high = _make_spw(1, centre_ghz=240.0)
    spw_low = _make_spw(2, centre_ghz=220.0)

    ms_sparse = mock.MagicMock()
    ms_sparse.name = 'uid___A002_X000000_X000.ms'
    ms_valid = mock.MagicMock()
    ms_valid.name = 'uid___A002_X000000_X001.ms'
    ms_valid.get_spectral_window.side_effect = lambda sid: {1: spw_high, 2: spw_low}.get(int(sid))

    obs_run = mock.MagicMock(spec=ObservingRun)
    obs_run.get_ms.side_effect = lambda name: ms_valid if name == ms_valid.name else ms_sparse
    obs_run.virtual2real_spw_ids.side_effect = lambda _spw, ms: [1, 2] if ms is ms_valid else []

    heuristics = ImageParamsHeuristics.__new__(ImageParamsHeuristics)
    heuristics.vislist = [ms_sparse.name, ms_valid.name]
    heuristics.observing_run = obs_run

    task = MakeImList.__new__(MakeImList)
    task.heuristics = heuristics

    assert task._get_spw_center_frequency_hz('0') == pytest.approx(220.0e9)


def test_resolve_virtual_and_real_spw_ids_support_multi_match_and_fallback() -> None:
    """Verify MakeImList SPW helpers handle multi-virtual matches, sparse MSes, and 1-to-1 mocks."""
    obs_run = mock.MagicMock(spec=ObservingRun)
    obs_run.real2virtual_spw_ids.return_value = [17, 19]
    obs_run.virtual2real_spw_ids.return_value = []
    ms = mock.MagicMock()

    assert MakeImList._resolve_virtual_spw_ids(obs_run, 20, ms) == [17, 19]
    assert MakeImList._resolve_real_spw_ids(obs_run, 21, ms) == []

    legacy_run = mock.MagicMock()
    legacy_run.real2virtual_spw_ids.return_value = mock.MagicMock()
    legacy_run.real2virtual_spw_id.return_value = 5
    legacy_run.virtual2real_spw_ids.return_value = mock.MagicMock()
    legacy_run.virtual2real_spw_id.return_value = None

    assert MakeImList._resolve_virtual_spw_ids(legacy_run, 5, ms) == [5]
    assert MakeImList._resolve_real_spw_ids(legacy_run, 5, ms) == []
