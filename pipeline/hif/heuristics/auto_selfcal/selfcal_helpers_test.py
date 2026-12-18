"""Offline unit tests for N-to-1 SPW effective bandwidth in auto_selfcal."""

from __future__ import annotations

from unittest import mock

import pytest

import pipeline.domain.measures as measures
from pipeline.domain.observingrun import ObservingRun
from pipeline.hif.heuristics.auto_selfcal.selfcal_helpers import get_spw_eff_bandwidth


def _make_spw(spw_id: int, min_ghz: float, max_ghz: float) -> mock.MagicMock:
    """Create a mock SpectralWindow with GHz frequency bounds."""
    spw = mock.MagicMock()
    spw.id = spw_id
    spw.min_frequency = measures.Frequency(min_ghz, measures.FrequencyUnits.GIGAHERTZ)
    spw.max_frequency = measures.Frequency(max_ghz, measures.FrequencyUnits.GIGAHERTZ)
    return spw


def test_get_spw_eff_bandwidth_expands_and_clips_n_to_1_spws() -> None:
    """Verify get_spw_eff_bandwidth populates and clips all N-to-1 real SPWs for an MS."""
    spw2 = _make_spw(2, 100.0, 100.5)
    spw5 = _make_spw(5, 100.5, 101.0)
    ms = mock.MagicMock()
    ms.get_spectral_window.side_effect = lambda sid: {2: spw2, 5: spw5}.get(int(sid))

    obs_run = mock.MagicMock(spec=ObservingRun)
    obs_run.virtual_science_spw_ids = {0: 'SPW_0'}
    obs_run.get_ms.return_value = ms
    obs_run.virtual2real_spw_ids.side_effect = lambda spwid, _ms: [2, 5] if int(spwid) == 0 else []

    with mock.patch(
        'pipeline.hif.heuristics.auto_selfcal.selfcal_helpers.parse_contdotdat',
        return_value={'0': [(100.1, 100.4), (100.6, 100.9)]},
    ):
        eff_bws = get_spw_eff_bandwidth('uid___A002_X000000_X000.ms', 'TARGET_A', obs_run)

    assert eff_bws[2] == pytest.approx(0.3)
    assert eff_bws[5] == pytest.approx(0.3)
