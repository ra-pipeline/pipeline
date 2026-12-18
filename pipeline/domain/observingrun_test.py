"""Unit tests for ObservingRun virtual and cross-EB SPW mapping."""

from __future__ import annotations

import datetime
import logging
import os
from unittest.mock import patch

import numpy
import pytest

from pipeline.domain import observingrun, spectralwindow

_REF_FREQ = {'m0': {'value': 1.0, 'unit': 'GHz'}, 'refer': 'LSRK'}


@pytest.fixture
def mock_env():
    """Mock CASA dependencies used during SpectralWindow construction and MS sorting."""
    with (
        patch('pipeline.domain.spectralwindow.casa_tools') as mock_casa,
        patch(
            'pipeline.domain.observingrun.utils.get_epoch_as_datetime',
            side_effect=lambda epoch: datetime.datetime(2025, 1, 1, tzinfo=datetime.UTC),
        ),
    ):
        mock_casa.quanta.convertfreq.return_value = {'value': 100e9, 'unit': 'Hz'}
        mock_casa.quanta.getvalue.return_value = numpy.array([100e9])
        yield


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
    """Minimal MeasurementSet stub for ObservingRun tests."""

    def __init__(self, name: str, spws: list[spectralwindow.SpectralWindow], non_science_ids: set[int] | None = None):
        self.name = name
        self.basename = os.path.basename(name)
        self._spws = spws
        self._non_science_ids = non_science_ids or set()
        self.data_types_per_source_and_spw: dict = {}
        self.start_time = {'m0': {'value': 60000.0, 'unit': 'd'}, 'refer': 'UTC', 'type': 'epoch'}

    def get_spectral_windows(self, science_windows_only: bool = True) -> list[spectralwindow.SpectralWindow]:
        if not science_windows_only:
            return list(self._spws)
        return [spw for spw in self._spws if spw.id not in self._non_science_ids]

    def get_spectral_window(self, spw_id: int) -> spectralwindow.SpectralWindow:
        for spw in self._spws:
            if spw.id == spw_id:
                return spw
        raise KeyError(spw_id)


def test_observing_run_basename_matching_preserves_1to1_api(mock_env):
    """ObservingRun links Cycle 3-12 basename-matching SPWs and keeps 1-to-1 virtual dicts."""
    run = observingrun.ObservingRun()
    ms1 = _StubMS(
        'uid___A002_X000000_X000.ms',
        [_make_spw(17, 'X870829884#ALMA_RB_03#BB_1#SW-01#FULL_RES', spectralspec='X870829884')],
    )
    ms2 = _StubMS(
        'uid___A002_X000000_X001.ms',
        [
            _make_spw(
                21,
                'X100001#X870829884#ALMA_RB_03#BB_1#SW-01#FULL_RES',
                grouping_id='X100001',
                spectralspec='X870829884',
            )
        ],
    )

    run.add_measurement_set(ms1)
    run.add_measurement_set(ms2)

    assert run.virtual_science_spw_ids == {17: 'X870829884#ALMA_RB_03#BB_1#SW-01#FULL_RES'}
    assert run.virtual_science_spw_names == {
        'X870829884#ALMA_RB_03#BB_1#SW-01#FULL_RES': 17,
        'X100001#X870829884#ALMA_RB_03#BB_1#SW-01#FULL_RES': 17,
    }
    assert run.real2virtual_spw_id(17, ms1) == 17
    assert run.real2virtual_spw_id(21, ms2) == 17
    assert run.virtual2real_spw_id(17, ms1) == 17
    assert run.virtual2real_spw_id(17, ms2) == 21
    assert run.real2real_spw_id(17, ms1, ms2) == 21
    assert run.real2real_spw_id(21, ms2, ms1) == 17


def test_observing_run_cycle12_grouping_id_matching(mock_env):
    """ObservingRun matches Cycle 12+ cross-MOUS SPWs via grouping_id + subwindow suffix."""
    run = observingrun.ObservingRun()
    ms1 = _StubMS(
        'uid___A002_X000000_X000.ms',
        [
            _make_spw(
                16,
                'X100001#X900000004#ALMA_RB_06#BB_1#SW-01#FULL_RES',
                grouping_id='X100001',
                spectralspec='X900000004',
                min_freq_hz=230.0e9,
                max_freq_hz=232.0e9,
            ),
            _make_spw(
                18,
                'X100001#X900000004#ALMA_RB_06#BB_2#SW-01#FULL_RES',
                grouping_id='X100001',
                spectralspec='X900000004',
                min_freq_hz=230.0e9,
                max_freq_hz=232.0e9,
            ),
        ],
    )
    ms2 = _StubMS(
        'uid___A002_X000000_X001.ms',
        [
            _make_spw(
                22,
                'X100001#X900000099#ALMA_RB_06#BB_1#SW-01#FULL_RES',
                grouping_id='X100001',
                spectralspec='X900000099',
                min_freq_hz=230.0e9,
                max_freq_hz=232.0e9,
            ),
            _make_spw(
                24,
                'X100001#X900000099#ALMA_RB_06#BB_2#SW-01#FULL_RES',
                grouping_id='X100001',
                spectralspec='X900000099',
                min_freq_hz=230.0e9,
                max_freq_hz=232.0e9,
            ),
        ],
    )

    run.add_measurement_set(ms1)
    run.add_measurement_set(ms2)

    assert sorted(run.virtual_science_spw_ids) == [16, 18]
    assert run.real2real_spw_id(16, ms1, ms2) == 22
    assert run.real2real_spw_id(18, ms1, ms2) == 24
    assert run.real2real_spw_id(22, ms2, ms1) == 16
    assert run.real2real_spw_id(24, ms2, ms1) == 18


def test_observing_run_coverage_fallback_matching(mock_env):
    """ObservingRun falls back to frequency-coverage overlap when names/grouping_ids differ."""
    run = observingrun.ObservingRun()
    ms1 = _StubMS(
        'uid___A002_X000000_X000.ms',
        [
            _make_spw(
                0,
                'X111111#ALMA_RB_06#BB_1#SW-01#FULL_RES',
                spectralspec='X111111',
                min_freq_hz=230.0e9,
                max_freq_hz=232.0e9,
                nchan=128,
            )
        ],
    )
    ms2 = _StubMS(
        'uid___A002_X000000_X001.ms',
        [
            _make_spw(
                5,
                'X222222#ALMA_RB_06#BB_1#SW-01#FULL_RES',
                spectralspec='X222222',
                min_freq_hz=230.005e9,
                max_freq_hz=232.005e9,
                nchan=128,
            )
        ],
    )

    run.add_measurement_set(ms1)
    run.add_measurement_set(ms2)

    assert run.virtual_science_spw_ids == {0: 'X111111#ALMA_RB_06#BB_1#SW-01#FULL_RES'}
    assert run.real2real_spw_id(0, ms1, ms2) == 5
    assert run.real2real_spw_id(5, ms2, ms1) == 0


def test_get_real_spw_id_by_name_none_and_unregistered(mock_env):
    """get_real_spw_id_by_name handles None and MSes not registered in ObservingRun."""
    run = observingrun.ObservingRun()
    ms = _StubMS(
        'uid___A002_X000000_X000.ms',
        [_make_spw(19, 'X870829884#ALMA_RB_03#BB_1#SW-01#FULL_RES')],
    )

    assert run.get_real_spw_id_by_name(None, ms) is None
    assert run.get_real_spw_id_by_name('ALMA_RB_03#BB_1#SW-01#FULL_RES', ms) == 19
    assert run.get_real_spw_id_by_name('ALMA_RB_03#BB_2#SW-01#FULL_RES', ms) is None


def test_observing_run_id_conflict_assigns_offset_virtual_id(mock_env, caplog):
    """Unmatched SPWs colliding on real ID receive a new offset virtual SPW ID."""
    run = observingrun.ObservingRun()
    ms1 = _StubMS(
        'uid___A002_X000000_X000.ms',
        [
            _make_spw(
                0,
                'X100001#X900000004#ALMA_RB_06#BB_1#SW-01#FULL_RES',
                grouping_id='X100001',
                spectralspec='X900000004',
                min_freq_hz=230.0e9,
                max_freq_hz=232.0e9,
            )
        ],
    )
    ms2 = _StubMS(
        'uid___A002_X000000_X001.ms',
        [
            _make_spw(
                0,
                'X100001#X900000099#ALMA_RB_06#BB_2#SW-01#FULL_RES',
                grouping_id='X100001',
                spectralspec='X900000099',
                min_freq_hz=230.0e9,
                max_freq_hz=232.0e9,
            )
        ],
    )

    run.add_measurement_set(ms1)
    with caplog.at_level(logging.WARNING):
        run.add_measurement_set(ms2)

    assert run.virtual_science_spw_ids == {
        0: 'X100001#X900000004#ALMA_RB_06#BB_1#SW-01#FULL_RES',
        1: 'X100001#X900000099#ALMA_RB_06#BB_2#SW-01#FULL_RES',
    }
    assert run.real2virtual_spw_id(0, ms1) == 0
    assert run.real2virtual_spw_id(0, ms2) == 1
    assert 'Virtual SPW ID conflict' in caplog.text


def test_observing_run_multiple_matches_log_error_and_warning(mock_env, caplog):
    """Multiple matching SPWs log an error in add_measurement_set and a warning in get_real_spw_id_by_name."""
    run = observingrun.ObservingRun()
    ms1 = _StubMS(
        'uid___A002_X000000_X000.ms',
        [
            _make_spw(
                10,
                'X100001#X111111#ALMA_RB_06#BB_1#SW-01#FULL_RES',
                grouping_id='X100001',
                spectralspec='X111111',
                min_freq_hz=230.0e9,
                max_freq_hz=232.0e9,
            ),
            _make_spw(
                11,
                'X100001#X111111#ALMA_RB_06#BB_2#SW-01#FULL_RES',
                grouping_id='X100001',
                spectralspec='X111111',
                min_freq_hz=230.0e9,
                max_freq_hz=232.0e9,
            ),
        ],
    )
    ms_ambiguous = _StubMS(
        'uid___A002_X000000_X001.ms',
        [
            _make_spw(
                30,
                'X100001#X999999#ALMA_RB_06#BB_1#SW-01#FULL_RES',
                grouping_id='X100001',
                spectralspec='X999999',
            ),
            _make_spw(
                31,
                'X100001#X888888#ALMA_RB_06#BB_1#SW-01#FULL_RES',
                grouping_id='X100001',
                spectralspec='X888888',
            ),
        ],
    )
    ms_cross_gous = _StubMS(
        'uid___A002_X000000_X002.ms',
        [
            _make_spw(
                40,
                'X200002#X333333#ALMA_RB_06#BB_1#SW-01#FULL_RES',
                grouping_id='X200002',
                spectralspec='X333333',
                min_freq_hz=230.0e9,
                max_freq_hz=232.0e9,
            ),
        ],
    )

    run.add_measurement_set(ms1)

    with caplog.at_level(logging.WARNING):
        spw_id = run.get_real_spw_id_by_name('X100001#X111111#ALMA_RB_06#BB_1#SW-01#FULL_RES', ms_ambiguous)
    assert spw_id == 31
    assert 'Found more than one match' in caplog.text

    caplog.clear()
    with caplog.at_level(logging.ERROR):
        run.add_measurement_set(ms_cross_gous)
    assert 'Found multiple matches' in caplog.text


def test_observing_run_n_to_1_lookup_and_real_spwsel_clipping(mock_env):
    """N-to-1 helpers return all matching real/virtual SPWs and clip frequency selections."""
    run = observingrun.ObservingRun()
    ms_ref = _StubMS(
        'uid___A002_X000000_X000.ms',
        [
            _make_spw(
                0,
                'X100001#X111111#ALMA_RB_06#BB_1#SW-01#FULL_RES',
                grouping_id='X100001',
                spectralspec='X111111',
                min_freq_hz=230.0e9,
                max_freq_hz=232.0e9,
            ),
        ],
    )
    ms_split = _StubMS(
        'uid___A002_X000000_X001.ms',
        [
            _make_spw(
                16,
                'X100001#X999999#ALMA_RB_06#BB_1#SW-01#FULL_RES',
                grouping_id='X100001',
                spectralspec='X999999',
                min_freq_hz=230.0e9,
                max_freq_hz=231.0e9,
            ),
            _make_spw(
                17,
                'X100001#X888888#ALMA_RB_06#BB_1#SW-01#FULL_RES',
                grouping_id='X100001',
                spectralspec='X888888',
                min_freq_hz=231.0e9,
                max_freq_hz=232.0e9,
            ),
        ],
    )

    run.add_measurement_set(ms_ref)
    run.measurement_sets.append(ms_split)

    assert run.virtual2real_spw_ids(0, ms_split) == [16, 17]
    assert run.virtual2real_spw_ids(99, ms_split) == []
    assert run.real2virtual_spw_ids(0, ms_ref) == [0]
    assert run.real2virtual_spw_ids(16, ms_split) == [0]

    # Plain SPW ID expands to both real SPWs; channel selection passes through.
    assert run.get_real_spwsel(['0'], [ms_split.name]) == ['16,17']
    assert run.get_real_spwsel(['0:10~50'], [ms_split.name]) == ['16:10~50,17:10~50']

    # Frequency selection clips across boundary and preserves wholly contained sub-ranges.
    assert run.get_real_spwsel(['0:230.1~230.4GHz;230.8~231.3GHz'], [ms_split.name]) == [
        '16:230.1~230.4GHz;230.8000000000~231.0000000000GHz,17:231.0000000000~231.3000000000GHz'
    ]

    # Non-overlapping frequency range returns None; 'NONE' sentinels are skipped cleanly.
    assert run.get_real_spwsel(['0:240.0~241.0GHz'], [ms_split.name]) == [None]
    assert run.get_real_spwsel(['NONE'], [ms_split.name]) == [None]
    assert run.get_real_spwsel(['NONE,0'], [ms_split.name]) == ['16,17']


def test_get_measurement_sets_of_type_skips_sparse_eb_for_spw(mock_env):
    """Sparse EBs lacking a requested SPW are skipped instead of querying all SPWs."""
    from pipeline.domain.datatype import DataType

    run = observingrun.ObservingRun()
    ms_sparse = _StubMS(
        'uid___A002_X000000_X000.ms',
        [_make_spw(0, 'X100001#X111111#ALMA_RB_06#BB_1#SW-01#FULL_RES')],
    )
    ms_with_spw = _StubMS(
        'uid___A002_X000000_X001.ms',
        [
            _make_spw(0, 'X100001#X111111#ALMA_RB_06#BB_1#SW-01#FULL_RES'),
            _make_spw(
                16,
                'X100002#X222222#ALMA_RB_06#BB_2#SW-02#FULL_RES',
                min_freq_hz=234.0e9,
                max_freq_hz=236.0e9,
            ),
        ],
    )

    calls: list[tuple[str, str | None]] = []

    def _make_get_data_column(ms_name: str, valid_spws: set[str]):
        def _get_data_column(_dtype, _source=None, spw=None):
            calls.append((ms_name, spw))
            if spw is None or set(spw.split(',')).issubset(valid_spws):
                return 'DATA'
            return None

        return _get_data_column

    ms_sparse.get_data_column = _make_get_data_column(ms_sparse.name, {'0'})
    ms_with_spw.get_data_column = _make_get_data_column(ms_with_spw.name, {'0', '16'})

    run.add_measurement_set(ms_sparse)
    run.add_measurement_set(ms_with_spw)

    found, dtype = run.get_measurement_sets_of_type(
        [DataType.REGCAL_CONTLINE_SCIENCE],
        msonly=False,
        source='TARGET_A',
        spw='16',
    )

    assert dtype == DataType.REGCAL_CONTLINE_SCIENCE
    assert list(found.keys()) == [ms_with_spw]
    assert calls == [(ms_with_spw.name, '16')]
