"""Offline unit tests for sparse-MS and N-to-1 SPW resolution in hifa_imageprecheck."""

from __future__ import annotations

from types import SimpleNamespace
from unittest import mock

import pipeline.domain.measures as measures
from pipeline.domain.observingrun import ObservingRun
from pipeline.hif.heuristics.imageparams_base import ImageParamsHeuristics
from pipeline.hifa.tasks.imageprecheck.imageprecheck import ImagePreCheck


def _make_spw(spw_id: int, chan_width_hz: float) -> mock.MagicMock:
    """Create a mock SpectralWindow with a single channel width."""
    spw = mock.MagicMock()
    spw.id = spw_id
    ch0 = mock.MagicMock()
    ch0.getWidth.return_value = measures.Frequency(chan_width_hz, measures.FrequencyUnits.HERTZ)
    spw.channels = [ch0]
    return spw


def test_resolve_repr_spw_skips_sparse_first_ms_and_uses_coarsest() -> None:
    """Verify _resolve_repr_spw resolves across MSes and picks the coarsest contributor."""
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

    context = SimpleNamespace(observing_run=obs_run)
    repr_ms, repr_spw_obj = ImagePreCheck._resolve_repr_spw(heuristics, 0, [ms_sparse, ms_full], context)

    assert repr_ms is ms_full
    assert repr_spw_obj is spw_coarse
