"""Unit tests for sessionutils.get_spwmap and SPW remapping helpers."""

from __future__ import annotations

import logging
import os
from unittest.mock import patch

import numpy
import pytest

from pipeline.domain import spectralwindow
from pipeline.infrastructure import sessionutils

_REF_FREQ = {'m0': {'value': 1.0, 'unit': 'GHz'}, 'refer': 'LSRK'}


@pytest.fixture
def mock_casa_tools():
    """Mock casa_tools.quanta, which requires a live CASA environment."""
    with patch('pipeline.domain.spectralwindow.casa_tools') as mock:
        mock.quanta.convertfreq.return_value = {'value': 100e9, 'unit': 'Hz'}
        mock.quanta.getvalue.return_value = numpy.array([100e9])
        yield mock


def _make_spw(
    spw_id: int,
    name: str,
    *,
    min_freq_hz: float = 230.0e9,
    max_freq_hz: float = 232.0e9,
    nchan: int = 128,
    grouping_id: str | None = None,
    spectralspec: str | None = None,
) -> spectralwindow.SpectralWindow:
    chan_width = (max_freq_hz - min_freq_hz) / nchan
    chan_freqs = min_freq_hz + (numpy.arange(nchan) + 0.5) * chan_width
    chan_widths = numpy.full(nchan, chan_width)
    return spectralwindow.SpectralWindow(
        spw_id=spw_id,
        name=name,
        spw_type='TDM',
        bandwidth=max_freq_hz - min_freq_hz,
        ref_freq=_REF_FREQ,
        mean_freq=0.5 * (min_freq_hz + max_freq_hz),
        chan_freqs=chan_freqs,
        chan_widths=chan_widths,
        chan_effective_bws=chan_widths,
        sideband=1,
        baseband=1,
        receiver=None,
        freq_lo=None,
        spectralspec=spectralspec,
        grouping_id=grouping_id,
    )


class _StubMS:
    """Minimal MeasurementSet stub for sessionutils SPW map tests."""

    def __init__(self, name: str, spws: list[spectralwindow.SpectralWindow], non_science_ids: set[int] | None = None):
        self.name = name
        self.basename = os.path.basename(name)
        self._spws = spws
        self._non_science_ids = non_science_ids or set()

    def get_spectral_windows(self, science_windows_only: bool = True) -> list[spectralwindow.SpectralWindow]:
        if not science_windows_only:
            return list(self._spws)
        return [spw for spw in self._spws if spw.id not in self._non_science_ids]


def test_get_spwmap_tiers_and_science_filtering(mock_casa_tools):
    """get_spwmap resolves SPWs via basename, Cycle 12+ grouping_id, and coverage overlap."""
    source_ms = _StubMS(
        'uid___A002_X000000_X000.ms',
        [
            # Non-science window sharing a name/frequency must be ignored.
            _make_spw(0, 'X870829884#ALMA_RB_03#BB_1#SW-01#FULL_RES', min_freq_hz=100.0e9, max_freq_hz=102.0e9),
            # Tier 1: basename match
            _make_spw(1, 'X870829884#ALMA_RB_03#BB_1#SW-01#FULL_RES', min_freq_hz=100.0e9, max_freq_hz=102.0e9),
            # Tier 2: Cycle 12+ grouping_id + suffix
            _make_spw(
                2,
                'X100001#X900000004#ALMA_RB_06#BB_1#SW-01#FULL_RES',
                grouping_id='X100001',
                spectralspec='X900000004',
                min_freq_hz=230.0e9,
                max_freq_hz=232.0e9,
            ),
            # Tier 3: frequency coverage overlap
            _make_spw(
                3,
                'X111111#ALMA_RB_07#BB_1#SW-01#FULL_RES',
                spectralspec='X111111',
                min_freq_hz=340.0e9,
                max_freq_hz=342.0e9,
            ),
            # Unmatched window omitted
            _make_spw(
                4,
                'X111111#ALMA_RB_07#BB_2#SW-01#FULL_RES',
                spectralspec='X111111',
                min_freq_hz=350.0e9,
                max_freq_hz=352.0e9,
            ),
        ],
        non_science_ids={0},
    )
    target_ms = _StubMS(
        'uid___A002_X000000_X001.ms',
        [
            # Non-science window at same frequency/name must be ignored.
            _make_spw(9, 'X100001#X870829884#ALMA_RB_03#BB_1#SW-01#FULL_RES', min_freq_hz=100.0e9, max_freq_hz=102.0e9),
            _make_spw(
                11,
                'X100001#X870829884#ALMA_RB_03#BB_1#SW-01#FULL_RES',
                grouping_id='X100001',
                min_freq_hz=100.0e9,
                max_freq_hz=102.0e9,
            ),
            _make_spw(
                12,
                'X100001#X900000099#ALMA_RB_06#BB_1#SW-01#FULL_RES',
                grouping_id='X100001',
                spectralspec='X900000099',
                min_freq_hz=230.0e9,
                max_freq_hz=232.0e9,
            ),
            _make_spw(
                13,
                'X222222#ALMA_RB_07#BB_1#SW-01#FULL_RES',
                spectralspec='X222222',
                min_freq_hz=340.005e9,
                max_freq_hz=342.005e9,
            ),
        ],
        non_science_ids={9},
    )

    assert sessionutils.get_spwmap(source_ms, target_ms) == {1: 11, 2: 12, 3: 13}
    assert sessionutils.remap_spw_int(source_ms, target_ms, [1, 2, 3]) == [11, 12, 13]
    assert sessionutils.remap_spw_str(source_ms, target_ms, '1,2,3') == '11,12,13'


def test_get_spwmap_multiple_matches_logs_warning(mock_casa_tools, caplog):
    """get_spwmap warns when multiple target science SPWs match at the winning tier."""
    source_ms = _StubMS(
        'uid___A002_X000000_X000.ms',
        [_make_spw(1, 'X100001#X900000004#ALMA_RB_06#BB_1#SW-01#FULL_RES', grouping_id='X100001')],
    )
    target_ms = _StubMS(
        'uid___A002_X000000_X001.ms',
        [
            _make_spw(10, 'X100001#X900000098#ALMA_RB_06#BB_1#SW-01#FULL_RES', grouping_id='X100001'),
            _make_spw(20, 'X100001#X900000099#ALMA_RB_06#BB_1#SW-01#FULL_RES', grouping_id='X100001'),
        ],
    )

    with caplog.at_level(logging.WARNING):
        spwmap = sessionutils.get_spwmap(source_ms, target_ms)

    assert spwmap == {1: 20}
    assert 'Multiple matches found' in caplog.text
