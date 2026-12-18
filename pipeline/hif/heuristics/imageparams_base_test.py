"""Offline unit tests for multi-EB and N-to-1 SPW heuristics in imageparams_base."""

from __future__ import annotations

from types import SimpleNamespace
from unittest import mock

import numpy as np
import pytest

import pipeline.domain.measures as measures
from pipeline.domain.observingrun import ObservingRun
from pipeline.hif.heuristics.imageparams_base import ImageParamsHeuristics
from pipeline.hif.tasks.tclean.display import CleanSummary
from pipeline.hif.tasks.tclean.tclean import Tclean


def _make_spw(
    spw_id: int,
    min_ghz: float,
    max_ghz: float,
    *,
    ref_ghz: float | None = None,
    chan_width_hz: float = 1.0e6,
    num_channels: int = 100,
    intents: set[str] | None = None,
) -> mock.MagicMock:
    """Create a mock SpectralWindow with frequency, channel, and intent metadata."""
    spw = mock.MagicMock()
    spw.id = spw_id
    spw.num_channels = num_channels
    spw.intents = intents or {'TARGET'}
    spw.min_frequency = measures.Frequency(min_ghz, measures.FrequencyUnits.GIGAHERTZ)
    spw.max_frequency = measures.Frequency(max_ghz, measures.FrequencyUnits.GIGAHERTZ)
    spw.ref_frequency = measures.Frequency(
        ref_ghz if ref_ghz is not None else min_ghz,
        measures.FrequencyUnits.GIGAHERTZ,
    )
    spw.bandwidth = measures.Frequency(max_ghz - min_ghz, measures.FrequencyUnits.GIGAHERTZ)

    width_freq = measures.Frequency(chan_width_hz, measures.FrequencyUnits.HERTZ)
    ch0 = mock.MagicMock()
    ch0.high = measures.Frequency(min_ghz * 1e9 + chan_width_hz, measures.FrequencyUnits.HERTZ)
    ch0.getWidth.return_value = width_freq
    ch0.effective_bw = width_freq
    ch1 = mock.MagicMock()
    ch1.high = measures.Frequency(min_ghz * 1e9 + 2.0 * chan_width_hz, measures.FrequencyUnits.HERTZ)
    ch1.getWidth.return_value = width_freq
    ch1.effective_bw = width_freq
    spw.channels = [ch0, ch1]
    return spw


def _make_ms(
    name: str,
    spws: dict[int, mock.MagicMock],
    *,
    source_names: list[str] | None = None,
    ncorr_by_spw: dict[int, int] | None = None,
    diameter: float = 12.0,
    is_band_to_band: bool = False,
    repr_target: tuple = (None, None, None),
) -> mock.MagicMock:
    """Create a mock MeasurementSet backed by the given real SpectralWindows."""
    ms = mock.MagicMock()
    ms.name = name
    ms.basename = name
    ms.is_band_to_band = is_band_to_band
    ms.representative_target = repr_target
    ms.science_goals = {
        'minAcceptableAngResolution': '0.5arcsec',
        'maxAcceptableAngResolution': '1.0arcsec',
        'maxAllowedBeamAxialRatio': 2.0,
        'sensitivity': '1.0mJy',
    }
    ms.sources = [SimpleNamespace(name=s, intents={'TARGET'}) for s in (source_names or ['TARGET_A'])]

    antenna = SimpleNamespace(id=0, diameter=diameter)
    ms.antennas = [antenna]

    field_obj = mock.MagicMock()
    field_obj.id = 0
    field_obj.name = (source_names or ['TARGET_A'])[0]
    field_obj.intents = {'TARGET'}
    field_obj.valid_spws = list(spws.values())
    field_obj.source = ms.sources[0]
    ms.fields = [field_obj]
    ms.get_fields.return_value = [field_obj]

    ms.get_spectral_window.side_effect = lambda sid: spws.get(int(sid)) if sid is not None else None

    def _get_dd(spw=None):
        if spw is None or ncorr_by_spw is None:
            return SimpleNamespace(corr_axis=['XX', 'YY'])
        n = ncorr_by_spw.get(spw.id)
        return None if n is None else SimpleNamespace(corr_axis=['X'] * n)

    ms.get_data_description.side_effect = _get_dd
    return ms


def _make_heuristics(
    mses: list[mock.MagicMock],
    virtual_map: dict[tuple[str, int], list[int]],
    *,
    spw: str = '0',
    contfile: str | None = None,
    linesfile: str | None = None,
) -> ImageParamsHeuristics:
    """Construct ImageParamsHeuristics with a mocked ObservingRun."""
    heuristics = ImageParamsHeuristics.__new__(ImageParamsHeuristics)
    heuristics.vislist = [ms.name for ms in mses]
    heuristics.spw = spw
    heuristics.spwids = {int(s) for s in spw.split(',') if s}
    heuristics.contfile = contfile
    heuristics.linesfile = linesfile

    ms_by_name = {ms.name: ms for ms in mses}
    obs_run = mock.MagicMock(spec=ObservingRun)
    obs_run.get_ms.side_effect = lambda name: ms_by_name[name]
    obs_run.get_measurement_sets.return_value = mses
    obs_run.virtual_science_spw_ids = {i: f'SPW_{i}' for i in heuristics.spwids}
    obs_run.virtual2real_spw_ids.side_effect = lambda spwid, target_ms: list(
        virtual_map.get((target_ms.name, int(spwid)), [])
    )
    obs_run.virtual2real_spw_id.side_effect = lambda spwid, target_ms: virtual_map.get(
        (target_ms.name, int(spwid)), [None]
    )[0]
    obs_run.real2virtual_spw_id.side_effect = lambda real_spwid, target_ms: next(
        (
            vspw
            for (ms_name, vspw), rspws in virtual_map.items()
            if ms_name == target_ms.name and int(real_spwid) in rspws
        ),
        None,
    )

    heuristics.observing_run = obs_run
    heuristics.antenna_ids = lambda intent, vislist=None: {ms.name: [0] for ms in mses}
    return heuristics


def test_resolve_real_spw_ids_falls_back_for_legacy_mocks() -> None:
    """Verify legacy MagicMocks that only stub virtual2real_spw_id remain supported."""
    heuristics = ImageParamsHeuristics.__new__(ImageParamsHeuristics)
    heuristics.observing_run = mock.MagicMock()
    heuristics.observing_run.virtual2real_spw_id.side_effect = lambda spwid, _ms: int(spwid) + 10

    ms = mock.MagicMock()
    assert heuristics._resolve_real_spw_ids(3, ms) == [13]


def test_primary_beam_size_uses_lowest_freq_across_sparse_and_multi_spw() -> None:
    """Verify primary_beam_size aggregates across MSes and picks the lowest ref frequency."""
    ms_sparse = _make_ms('uid___A002_X000000_X000.ms', {})
    spw_high = _make_spw(1, 100.0, 101.0, ref_ghz=100.0)
    spw_low = _make_spw(2, 90.0, 91.0, ref_ghz=90.0)
    ms_full = _make_ms('uid___A002_X000000_X001.ms', {1: spw_high, 2: spw_low})

    heuristics = _make_heuristics(
        [ms_sparse, ms_full],
        {('uid___A002_X000000_X000.ms', 0): [], ('uid___A002_X000000_X001.ms', 0): [1, 2]},
    )

    pb_multi = heuristics.primary_beam_size(0, 'TARGET')

    heuristics_low_only = _make_heuristics(
        [ms_full],
        {('uid___A002_X000000_X001.ms', 0): [2]},
    )
    assert pb_multi == pytest.approx(heuristics_low_only.primary_beam_size(0, 'TARGET'))


def test_aggregate_bandwidth_merges_overlapping_n_to_1_spws() -> None:
    """Verify aggregate_bandwidth merges frequency intervals across all N-to-1 contributors."""
    spw_a = _make_spw(10, 100.0, 101.0)
    spw_b = _make_spw(11, 100.5, 102.0)
    ms_sparse = _make_ms('uid___A002_X000000_X000.ms', {}, is_band_to_band=True)
    ms_multi = _make_ms('uid___A002_X000000_X001.ms', {10: spw_a, 11: spw_b})

    heuristics = _make_heuristics(
        [ms_sparse, ms_multi],
        {
            ('uid___A002_X000000_X000.ms', 0): [],
            ('uid___A002_X000000_X001.ms', 0): [10, 11],
            ('uid___A002_X000000_X000.ms', 1): [],
            ('uid___A002_X000000_X001.ms', 1): [],
        },
    )

    bw = heuristics.aggregate_bandwidth([0, 1])
    assert bw['unit'] == 'Hz'
    assert bw['value'] == pytest.approx(2.0e9)


def test_width_ncorr_minmax_and_nchan_aggregate_across_contributors() -> None:
    """Verify coarsest width, ncorr, min/max freq, and nchan_and_width work across N-to-1 MSes."""
    spw_fine = _make_spw(1, 100.0, 100.05, chan_width_hz=1.0e6)
    spw_coarse = _make_spw(2, 100.05, 101.0, chan_width_hz=20.0e6)
    ms_empty = _make_ms('uid___A002_X000000_X000.ms', {})
    ms_fine = _make_ms('uid___A002_X000000_X001.ms', {1: spw_fine}, ncorr_by_spw={1: 4})
    ms_coarse = _make_ms('uid___A002_X000000_X002.ms', {2: spw_coarse}, ncorr_by_spw={2: 2})

    heuristics = _make_heuristics(
        [ms_empty, ms_fine, ms_coarse],
        {
            ('uid___A002_X000000_X000.ms', 0): [],
            ('uid___A002_X000000_X001.ms', 0): [1],
            ('uid___A002_X000000_X002.ms', 0): [2],
        },
    )

    # Coarsest channel width is 20 MHz (>= 15 MHz threshold) so nchan_and_width keeps native resolution.
    assert heuristics.nchan_and_width('TARGET', '0') == (-1, '')
    assert '20' in heuristics.width(0) or float(heuristics.width(0).split()[0]) == pytest.approx(20.0)
    assert heuristics.ncorr(0) == 2

    minmax = heuristics.get_min_max_freq('0')
    assert minmax['abs_min_freq'] == pytest.approx(100.0e9)
    assert minmax['abs_max_freq'] == pytest.approx(101.0e9)


def test_cont_ranges_spwsel_linesfile_covers_all_contributing_sources(tmp_path) -> None:
    """Verify linesfile continuum selection spans all contributors and populates all MS sources."""
    linesfile = tmp_path / 'lines.txt'
    linesfile.write_text('100.2~100.3GHz\n')

    spw_ms1 = _make_spw(1, 100.0, 100.5)
    spw_ms2 = _make_spw(2, 100.5, 101.0)
    ms1 = _make_ms('uid___A002_X000000_X000.ms', {1: spw_ms1}, source_names=['TARGET_A'])
    ms2 = _make_ms('uid___A002_X000000_X001.ms', {2: spw_ms2}, source_names=['TARGET_B'])

    heuristics = _make_heuristics(
        [ms1, ms2],
        {('uid___A002_X000000_X000.ms', 0): [1], ('uid___A002_X000000_X001.ms', 0): [2]},
        linesfile=str(linesfile),
    )

    spwsel, _, _, _ = heuristics.cont_ranges_spwsel()
    assert spwsel['TARGET_A']['0'] == '100.0000000000~100.2000000000GHz;100.3000000000~101.0000000000GHz LSRK'
    assert spwsel['TARGET_B']['0'] == spwsel['TARGET_A']['0']


def test_representative_target_skips_sparse_first_ms() -> None:
    """Verify representative_target finds the first MS with representative target metadata."""
    ms_empty = _make_ms('uid___A002_X000000_X000.ms', {}, repr_target=(None, None, None))
    spw_repr = _make_spw(5, 100.0, 101.0)
    ms_repr = _make_ms(
        'uid___A002_X000000_X001.ms',
        {5: spw_repr},
        repr_target=('TARGET_A', {'value': 100.5, 'unit': 'GHz'}, {'value': 1.0, 'unit': 'MHz'}),
    )
    ms_repr.get_representative_source_spw.return_value = ('TARGET_A', 5)

    heuristics = _make_heuristics(
        [ms_empty, ms_repr],
        {('uid___A002_X000000_X000.ms', 0): [], ('uid___A002_X000000_X001.ms', 0): [5]},
    )

    proj_params = mock.MagicMock()
    proj_params.min_angular_resolution = '0.0arcsec'
    proj_params.max_angular_resolution = '0.0arcsec'
    proj_params.desired_angular_resolution = '0.0arcsec'
    proj_params.desired_sensitivity = '0.0mJy'
    heuristics.proj_params = proj_params

    with mock.patch('pipeline.hif.heuristics.imageparams_base.casa_tools.quanta') as cqa:
        cqa.convert.side_effect = lambda val, unit: {'value': 1.0e9 if unit == 'Hz' else 1.0, 'unit': unit}
        cqa.getvalue.side_effect = lambda q: np.array([q['value'] if isinstance(q, dict) else 0.0])
        cqa.quantity.side_effect = lambda val, unit: {'value': val, 'unit': unit}
        cqa.mul.side_effect = lambda q, f: {'value': q['value'] * f, 'unit': q['unit']}
        cqa.gt.return_value = False
        cqa.le.return_value = False

        _, repr_source, repr_spw, _, _, real_repr_target, *_ = heuristics.representative_target()

    assert repr_source == 'TARGET_A'
    assert repr_spw == 0
    assert real_repr_target is True


def test_calc_ms_frame_ranges_handles_sparse_first_ms() -> None:
    """Verify calc_ms_frame_ranges ignores 'NONE' selections when building TOPO ranges."""
    ms_sparse = _make_ms('uid___A002_X000000_X000.ms', {})
    spw_valid = _make_spw(1, 100.0, 101.0, num_channels=100)
    ms_valid = _make_ms('uid___A002_X000000_X001.ms', {1: spw_valid})

    heuristics = _make_heuristics(
        [ms_sparse, ms_valid],
        {('uid___A002_X000000_X000.ms', 0): [], ('uid___A002_X000000_X001.ms', 0): [1]},
    )
    heuristics.center_field_ids = lambda *_args, **_kwargs: [0, 0]

    inputs = SimpleNamespace(
        vis=['uid___A002_X000000_X000.ms', 'uid___A002_X000000_X001.ms'],
        spw='0',
        field='TARGET_A',
        intent='TARGET',
        phasecenter='ICRS 00:00:00.0 00.00.00.0',
        spwsel_lsrk={'spw0': '100.2~100.8GHz LSRK'},
        specmode='cont',
    )

    with (
        mock.patch('pipeline.hif.heuristics.imageparams_base.contfilehandler.ContFileHandler') as mock_handler_cls,
        mock.patch('pipeline.hif.heuristics.imageparams_base.casa_tools.measures') as mock_me,
        mock.patch('pipeline.hif.heuristics.imageparams_base.casa_tools.quanta') as mock_qa,
    ):
        mock_me.source.return_value = {}
        mock_handler_cls.return_value.to_ms_frame.return_value = (
            ['NONE', '100.2~100.8GHz TOPO'],
            ['NONE', '20~80 TOPO'],
            '0.6GHz',
            'TOPO',
        )
        mock_qa.add.side_effect = lambda a, b: b if a == '0.0GHz' else a
        mock_qa.sub.return_value = '0.6GHz'

        freq_params, chan_params, freq_dict, chan_dict, *_ = heuristics.calc_ms_frame_ranges(inputs)

    assert freq_params == ['NONE', '0:100.2~100.8GHz']
    assert chan_params == ['NONE', '0:20~80']
    assert freq_dict['uid___A002_X000000_X000.ms']['0'] == ''
    assert chan_dict['uid___A002_X000000_X000.ms']['0'] == ''
    assert freq_dict['uid___A002_X000000_X001.ms']['0'] == '100.2~100.8GHz'
    assert chan_dict['uid___A002_X000000_X001.ms']['0'] == '20~80'


def test_freq_intersection_iterates_all_real_spws_and_skips_sparse_ms() -> None:
    """Verify freq_intersection resolves real_spwid per contributor and handles N-to-1 SPWs."""
    ms_sparse = _make_ms('uid___A002_X000000_X000.ms', {})
    spw_a = _make_spw(2, 100.0, 101.0, chan_width_hz=1.0e7, num_channels=100)
    spw_b = _make_spw(5, 100.1, 101.1, chan_width_hz=1.0e7, num_channels=100)
    ms_multi = _make_ms('uid___A002_X000000_X001.ms', {2: spw_a, 5: spw_b})

    heuristics = _make_heuristics(
        [ms_sparse, ms_multi],
        {('uid___A002_X000000_X000.ms', 0): [], ('uid___A002_X000000_X001.ms', 0): [2, 5]},
    )
    heuristics.field = lambda **_kwargs: ['0']

    flag_calls: list[int | None] = []

    def _mock_flags(_msname, _field, _spw, real_spwid=None):
        flag_calls.append(real_spwid)
        return np.array([False] * 100)

    heuristics.get_channel_flags = _mock_flags

    with (
        mock.patch('pipeline.hif.heuristics.imageparams_base.casa_tools.quanta') as mock_qa,
        mock.patch('pipeline.hif.heuristics.imageparams_base.casa_tools.synthesisutils') as mock_csu,
    ):
        mock_qa.convert.side_effect = lambda val, _unit: val
        mock_qa.getvalue.side_effect = lambda val: [val]
        mock_csu.advisechansel.side_effect = [
            {'freqstart': 100.0e9, 'freqend': 101.0e9},
            {'freqstart': 100.0e9, 'freqend': 101.0e9},
            {'freqstart': 100.1e9, 'freqend': 101.1e9},
            {'freqstart': 100.1e9, 'freqend': 101.1e9},
        ]

        f0, f1, width = heuristics.freq_intersection(
            ['uid___A002_X000000_X000.ms', 'uid___A002_X000000_X001.ms'], 'TARGET_A', 'TARGET', 0
        )

    assert flag_calls == [2, 5]
    assert f0 == pytest.approx(100.1e9)
    assert f1 == pytest.approx(101.0e9)
    assert width == pytest.approx(1.0e7)


def test_calc_sensitivities_isolates_n_to_1_cache_keys_and_bws() -> None:
    """Verify calc_sensitivities evaluates every real SPW and avoids N-to-1 cache collisions."""
    ms_sparse = _make_ms('uid___A002_X000000_X000.ms', {})
    spw_a = _make_spw(2, 100.0, 101.0, num_channels=100)
    spw_b = _make_spw(5, 101.0, 102.0, num_channels=100)
    ms_multi = _make_ms('uid___A002_X000000_X001.ms', {2: spw_a, 5: spw_b})

    heuristics = _make_heuristics(
        [ms_sparse, ms_multi],
        {('uid___A002_X000000_X000.ms', 0): [], ('uid___A002_X000000_X001.ms', 0): [2, 5]},
    )
    heuristics.field = lambda *_args, **_kwargs: ['0', '0']
    heuristics.phasecenter = lambda *_args, **_kwargs: ('ICRS 00:00:00.0 00.00.00.0', 'ICRS 00:00:00.0 00.00.00.0')
    heuristics.center_field_ids = lambda *_args, **_kwargs: [0, 0]
    heuristics.get_channel_flags = lambda *_args, **_kwargs: np.array([False] * 100)
    heuristics.get_bw_corr_factor = lambda *_args, **_kwargs: (1.0, 1.0e7, 1.0e7, 1.0e9)

    sens_calls: list[int | None] = []

    def _mock_get_sens(_ms, _fld, _intent, _spw, _chansel, *_args, real_spwid=None, **_kwargs):
        sens_calls.append(real_spwid)
        return (1.0e-3, 1.0e7, 1.0e9, 100.5e9 if real_spwid == 2 else 101.5e9)

    heuristics.get_sensitivity = _mock_get_sens

    with mock.patch('pipeline.hif.heuristics.imageparams_base.casa_tools.quanta') as mock_qa:
        mock_qa.convert.side_effect = lambda val, _unit: [float(str(val).split()[0])]
        mock_qa.getvalue.side_effect = lambda val: val

        sens, _, sens_bw, sens_freq, known = heuristics.calc_sensitivities(
            ['uid___A002_X000000_X000.ms', 'uid___A002_X000000_X001.ms'],
            'TARGET_A',
            'TARGET',
            '0',
            -1,
            {'uid___A002_X000000_X001.ms': {'0': '0~99'}},
            'cont',
            'standard',
            ['0.1arcsec'],
            [128, 128],
            'briggs',
            0.5,
            [],
            calc_reffreq=True,
        )

    assert sens_calls == [2, 5]
    assert '0:2' in known['uid___A002_X000000_X001.ms']['TARGET_A']['TARGET']
    assert '0:5' in known['uid___A002_X000000_X001.ms']['TARGET_A']['TARGET']
    assert sens == pytest.approx(1.0e-3 / np.sqrt(2.0))
    assert sens_bw == pytest.approx(2.0e9)
    assert sens_freq == pytest.approx(101.0e9)


def test_tclean_get_cube_effective_bandwidth_uses_coarsest_contributor() -> None:
    """Verify Tclean._get_cube_effective_bandwidth avoids inputs.vis[0] when sparse."""
    ms_sparse = _make_ms('uid___A002_X000000_X000.ms', {})
    spw_fine = _make_spw(1, 100.0, 101.0, chan_width_hz=1.0e6)
    spw_coarse = _make_spw(4, 100.0, 101.0, chan_width_hz=5.0e6)
    ms_multi = _make_ms('uid___A002_X000000_X001.ms', {1: spw_fine, 4: spw_coarse})

    heuristics = _make_heuristics(
        [ms_sparse, ms_multi],
        {('uid___A002_X000000_X000.ms', 0): [], ('uid___A002_X000000_X001.ms', 0): [1, 4]},
    )
    bw_calls: list[tuple[str, int | None, int]] = []

    def _mock_bw_corr(msobj, _spw, nbin, real_spwid=None):
        bw_calls.append((msobj.name, real_spwid, nbin))
        return 1.0, 5.0e6, 5.0e6, 1.0e7

    heuristics.get_bw_corr_factor = _mock_bw_corr

    tclean_task = Tclean.__new__(Tclean)
    tclean_task.image_heuristics = heuristics
    tclean_task.inputs = SimpleNamespace(context=SimpleNamespace(observing_run=heuristics.observing_run))

    inputs = SimpleNamespace(
        vis=['uid___A002_X000000_X000.ms', 'uid___A002_X000000_X001.ms'],
        spw='0',
        nbin=2,
    )
    effbw = tclean_task._get_cube_effective_bandwidth(inputs)

    assert effbw == pytest.approx(1.0e7)
    assert bw_calls == [('uid___A002_X000000_X001.ms', 4, 2)]


def test_get_coarsest_spw_contributor_handles_empty_channels() -> None:
    """Verify _get_coarsest_spw_contributor selects widest channel and handles empty channels."""
    spw_empty = _make_spw(0, 100.0, 101.0)
    spw_empty.channels = []
    spw_fine = _make_spw(1, 100.0, 101.0, chan_width_hz=1.0e6)
    spw_coarse = _make_spw(2, 100.0, 101.0, chan_width_hz=8.0e6)
    ms_mixed = _make_ms('uid___A002_X000000_X000.ms', {0: spw_empty, 1: spw_fine, 2: spw_coarse})

    heuristics = _make_heuristics(
        [ms_mixed],
        {('uid___A002_X000000_X000.ms', 0): [0, 1, 2]},
    )
    selected = heuristics._get_coarsest_spw_contributor(0)
    assert selected is not None
    assert selected[1].id == 2

    heuristics_empty = _make_heuristics(
        [ms_mixed],
        {('uid___A002_X000000_X000.ms', 0): [0]},
    )
    fallback = heuristics_empty._get_coarsest_spw_contributor(0)
    assert fallback is not None
    assert fallback[1].id == 0


def test_calc_ms_frame_ranges_marks_sparse_ms_none_without_lsrk_conversion() -> None:
    """Verify sparse MSes receive 'NONE' in non-LSRK branches and missing-SPW errors do not leak bandwidth."""
    ms_sparse = _make_ms('uid___A002_X000000_X000.ms', {})
    spw_valid = _make_spw(1, 100.0, 101.0, num_channels=64)
    ms_valid = _make_ms('uid___A002_X000000_X001.ms', {1: spw_valid})

    heuristics = _make_heuristics(
        [ms_sparse, ms_valid],
        {
            ('uid___A002_X000000_X000.ms', 0): [],
            ('uid___A002_X000000_X001.ms', 0): [1],
            ('uid___A002_X000000_X000.ms', 9): [],
            ('uid___A002_X000000_X001.ms', 9): [],
        },
    )
    heuristics.center_field_ids = lambda *_args, **_kwargs: [0, 0]

    inputs = SimpleNamespace(
        vis=['uid___A002_X000000_X000.ms', 'uid___A002_X000000_X001.ms'],
        spw='0,9',
        field='TARGET_A',
        intent='TARGET',
        phasecenter='ICRS 00:00:00.0 00.00.00.0',
        spwsel_lsrk={'spw0': '100.2~100.8GHz TOPO', 'spw9': '105.0~105.5GHz TOPO'},
        specmode='cont',
    )

    with (
        mock.patch('pipeline.hif.heuristics.imageparams_base.contfilehandler.ContFileHandler'),
        mock.patch('pipeline.hif.heuristics.imageparams_base.casa_tools.measures') as mock_me,
        mock.patch('pipeline.hif.heuristics.imageparams_base.casa_tools.quanta') as mock_qa,
    ):
        mock_me.source.return_value = {}
        added: list[tuple[str, str]] = []

        def _qa_add(a, b):
            added.append((str(a), str(b)))
            return b if a == '0.0GHz' else a

        mock_qa.add.side_effect = _qa_add
        mock_qa.sub.return_value = '0.6GHz'

        freq_params, chan_params, freq_dict, chan_dict, *_ = heuristics.calc_ms_frame_ranges(inputs)

    assert freq_params == ['NONE', '0:100.2~100.8GHz']
    assert chan_params == ['NONE', '0:0~63']
    assert freq_dict['uid___A002_X000000_X000.ms']['0'] == ''
    assert chan_dict['uid___A002_X000000_X000.ms']['0'] == ''
    # Call 0 accumulates delta_f into aggregate_spw_lsrk_bw; call 1 adds spw 0; call 2 is failed spw 9.
    assert added[2] == ('0.6GHz', '0.0GHz')


def test_calc_sensitivities_n_to_1_ignores_single_spw_chansel() -> None:
    """Verify N-to-1 MS contributors do not reuse a shared 1-SPW channel index string."""
    spw_a = _make_spw(2, 100.0, 101.0, num_channels=100)
    spw_b = _make_spw(5, 101.0, 102.0, num_channels=40)
    ms_multi = _make_ms('uid___A002_X000000_X000.ms', {2: spw_a, 5: spw_b})

    heuristics = _make_heuristics(
        [ms_multi],
        {('uid___A002_X000000_X000.ms', 0): [2, 5]},
    )
    heuristics.field = lambda *_args, **_kwargs: ['0']
    heuristics.phasecenter = lambda *_args, **_kwargs: ('ICRS 00:00:00.0 00.00.00.0', 'ICRS 00:00:00.0 00.00.00.0')
    heuristics.center_field_ids = lambda *_args, **_kwargs: [0]

    nchan_by_spw = {2: 100, 5: 40}
    heuristics.get_channel_flags = lambda _ms, _fld, _spw, real_spwid=None: np.array([False] * nchan_by_spw[real_spwid])

    bw_nchans: list[tuple[int | None, int]] = []

    def _mock_bw_corr(_ms, _spw, nchan_sel, real_spwid=None):
        bw_nchans.append((real_spwid, nchan_sel))
        return 1.0, 1.0e7, 1.0e7, 1.0e9

    heuristics.get_bw_corr_factor = _mock_bw_corr
    heuristics.get_sensitivity = lambda *_args, **_kwargs: (1.0e-3, 1.0e7, 1.0e9, 100.5e9)

    with mock.patch('pipeline.hif.heuristics.imageparams_base.casa_tools.quanta') as mock_qa:
        mock_qa.convert.side_effect = lambda val, _unit: [float(str(val).split()[0])]
        mock_qa.getvalue.side_effect = lambda val: val

        heuristics.calc_sensitivities(
            ['uid___A002_X000000_X000.ms'],
            'TARGET_A',
            'TARGET',
            '0',
            -1,
            {'uid___A002_X000000_X000.ms': {'0': '10~89'}},
            'cont',
            'standard',
            ['0.1arcsec'],
            [128, 128],
            'briggs',
            0.5,
            [],
        )

    assert bw_nchans == [(2, 100), (5, 40)]


def test_tclean_display_resolve_spw_for_spectra_skips_sparse_first_ms() -> None:
    """Verify CleanSummary._resolve_spw_for_spectra finds the first MS containing virtual_spw."""
    ms_sparse = _make_ms('uid___A002_X000000_X000.ms', {})
    spw_valid = _make_spw(7, 100.0, 101.0)
    ms_valid = _make_ms('uid___A002_X000000_X001.ms', {7: spw_valid})

    obs_run = mock.MagicMock(spec=ObservingRun)
    obs_run.measurement_sets = [ms_sparse, ms_valid]
    obs_run.virtual2real_spw_id.side_effect = lambda _vspw, ms: 7 if ms is ms_valid else None

    summary = CleanSummary.__new__(CleanSummary)
    summary.context = SimpleNamespace(observing_run=obs_run)

    ref_ms, real_spw, real_spw_obj = summary._resolve_spw_for_spectra(0)
    assert ref_ms is ms_valid
    assert real_spw == 7
    assert real_spw_obj is spw_valid
