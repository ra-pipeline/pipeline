"""Unit tests for single-dish reduction group inspection SPW matching."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import numpy
import pytest

from pipeline.domain import spectralwindow
from pipeline.hsd.tasks.common import inspection_util

_REF_FREQ = {'m0': {'value': 1.0, 'unit': 'GHz'}, 'refer': 'LSRK'}


@pytest.fixture
def mock_casa_env():
    """Mock CASA tools used by SpectralWindow and inspect_reduction_group."""
    with (
        patch('pipeline.domain.spectralwindow.casa_tools') as mock_spw_casa,
        patch('pipeline.hsd.tasks.common.inspection_util.casa_tools') as mock_insp_casa,
    ):
        mock_spw_casa.quanta.convertfreq.return_value = {'value': 100e9, 'unit': 'Hz'}
        mock_spw_casa.quanta.getvalue.return_value = numpy.array([100e9])

        subtb = MagicMock()
        subtb.getcol.return_value = numpy.array([0, 1])
        tb = MagicMock()
        tb.query.return_value = subtb
        mock_insp_casa.TableReader.return_value.__enter__.return_value = tb
        yield


def _make_spw(
    spw_id: int,
    name: str,
    *,
    min_freq_hz: float = 115.0e9,
    max_freq_hz: float = 115.5e9,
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
        spw_type='FDM',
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


class _StubField:
    def __init__(self, field_id: int, name: str):
        self.id = field_id
        self.name = name


class _StubDD:
    def __init__(self, dd_id: int):
        self.id = dd_id


class _StubMS:
    def __init__(self, spws: list[spectralwindow.SpectralWindow]):
        self.name = 'uid___A002_X000000_X000.ms'
        self.basename = 'uid___A002_X000000_X000.ms'
        self.spectral_windows = spws
        self._field = _StubField(0, 'TARGET_A')

    def get_spectral_windows(self, science_windows_only: bool = True) -> list[spectralwindow.SpectralWindow]:
        return list(self.spectral_windows)

    def get_fields(self, field_id: int | None = None, intent: str | None = None) -> list[_StubField]:
        return [self._field]

    def get_data_description(self, spw: spectralwindow.SpectralWindow) -> _StubDD:
        return _StubDD(spw.id)


def test_inspect_reduction_group_empty_names_by_coverage(mock_casa_env):
    """Empty SPW names group by frequency coverage overlap and separate different nchan."""
    ms = _StubMS([
        _make_spw(0, '', min_freq_hz=115.0e9, max_freq_hz=115.5e9, nchan=128),
        _make_spw(1, '', min_freq_hz=115.001e9, max_freq_hz=115.501e9, nchan=128),
        _make_spw(2, '', min_freq_hz=115.0e9, max_freq_hz=115.5e9, nchan=256),
    ])

    groups = inspection_util.inspect_reduction_group(ms)

    assert len(groups) == 2
    assert [member.spw_id for member in groups[0]] == [0, 0, 1, 1]
    assert [member.spw_id for member in groups[1]] == [2, 2]


def test_inspect_reduction_group_cycle12_grouping_id_and_subwindows(mock_casa_env):
    """Cycle 12+ SPWs group by grouping_id + suffix while keeping distinct BB_ separate."""
    ms = _StubMS([
        _make_spw(
            0,
            'X100001#X900000004#ALMA_RB_03#BB_1#SW-01#FULL_RES',
            grouping_id='X100001',
            spectralspec='X900000004',
        ),
        _make_spw(
            1,
            'X100001#X900000099#ALMA_RB_03#BB_1#SW-01#FULL_RES',
            grouping_id='X100001',
            spectralspec='X900000099',
        ),
        _make_spw(
            2,
            'X100001#X900000099#ALMA_RB_03#BB_2#SW-01#FULL_RES',
            grouping_id='X100001',
            spectralspec='X900000099',
        ),
    ])

    groups = inspection_util.inspect_reduction_group(ms)

    assert len(groups) == 2
    assert [member.spw_id for member in groups[0]] == [0, 0, 1, 1]
    assert [member.spw_id for member in groups[1]] == [2, 2]
