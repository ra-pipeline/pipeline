"""Offline unit tests for Phase 3 N-to-1 SPW handling in hif_uvcontsub."""

from __future__ import annotations

from types import SimpleNamespace
from unittest import mock

import pytest

import pipeline.domain.measures as measures
from pipeline.domain import DataType
from pipeline.domain.observingrun import ObservingRun
from pipeline.hif.tasks.uvcontsub.uvcontsub import SerialUVcontSub
from pipeline.infrastructure import launcher


def _make_spw(spw_id: int, min_ghz: float, max_ghz: float) -> mock.MagicMock:
    """Create a mock SpectralWindow with GHz frequency bounds."""
    spw = mock.MagicMock()
    spw.id = spw_id
    spw.min_frequency = measures.Frequency(min_ghz, measures.FrequencyUnits.GIGAHERTZ)
    spw.max_frequency = measures.Frequency(max_ghz, measures.FrequencyUnits.GIGAHERTZ)
    return spw


@pytest.mark.parametrize(
    'freq_sel, min_ghz, max_ghz, expected',
    [
        ('100.1~100.4GHz;100.6~100.9GHz', 100.0, 100.5, '100.1000000000~100.4000000000GHz'),
        ('100.1~100.4GHz;100.6~100.9GHz', 100.5, 101.0, '100.6000000000~100.9000000000GHz'),
        ('100.1~100.6GHz', 100.3, 100.8, '100.3000000000~100.6000000000GHz'),
        ('100.1~100.2GHz', 100.5, 101.0, ''),
        ('100.1~100.5GHz', 100.5, 101.0, ''),
        ('100100~100400MHz', 100.0, 100.5, '100.1000000000~100.4000000000GHz'),
        ('100100~100400MHz TOPO', 100.0, 100.5, '100.1000000000~100.4000000000GHz'),
    ],
)
def test_clip_freq_sel_to_spw(freq_sel: str, min_ghz: float, max_ghz: float, expected: str) -> None:
    """Verify _clip_freq_sel_to_spw clips continuum ranges strictly to each real SPW span."""
    spw_obj = _make_spw(1, min_ghz, max_ghz)
    assert SerialUVcontSub._clip_freq_sel_to_spw(freq_sel, spw_obj) == expected


def test_prepare_expands_n_to_1_spws_and_clips_fitspec(tmp_path, monkeypatch) -> None:
    """Verify SerialUVcontSub.prepare writes clipped fitspec entries for all N-to-1 real SPWs."""
    monkeypatch.chdir(tmp_path)
    contdat = tmp_path / 'cont.dat'
    contdat.write_text('Field: TARGET_A\n')
    ms_name = 'uid___A002_X000000_X000.ms'

    spw2 = _make_spw(2, 100.0, 100.5)
    spw5 = _make_spw(5, 100.5, 101.0)
    spw_by_id = {2: spw2, 5: spw5}

    ms = mock.MagicMock()
    ms.name = ms_name
    ms.basename = ms_name
    ms.session = 'SESSION_1'
    ms.data_column = {DataType.REGCAL_CONTLINE_SCIENCE: 'DATA'}
    ms.get_spectral_window.side_effect = lambda sid: spw_by_id.get(int(sid))

    obs_run = mock.MagicMock(spec=ObservingRun)
    obs_run.virtual2real_spw_ids.side_effect = lambda spwid, _ms: [2, 5] if str(spwid) == '0' else []
    obs_run.virtual2real_spw_id.side_effect = lambda spwid, _ms: 2 if str(spwid) == '0' else None
    obs_run.get_measurement_sets_of_type.return_value = [ms]

    context = mock.MagicMock(spec=launcher.Context)
    context.observing_run = obs_run
    context.size_mitigation_parameters = {}
    context.synthesized_beams = {}
    context.project_summary = SimpleNamespace(telescope='ALMA')
    context.imaging_parameters = {}
    context.processing_intents = set()
    context.project_performance_parameters = SimpleNamespace()
    context.project_structure = SimpleNamespace(ousstatus_entity_id='uid://A001/X0/X0')
    context.contfile = str(contdat)
    context.linesfile = ''
    inputs = SimpleNamespace(
        context=context,
        vis=ms_name,
        ms=ms,
        processing_data_types=[DataType.REGCAL_CONTLINE_SCIENCE],
        intent='TARGET',
        field='TARGET_A',
        spw='0',
        fitorder={},
        output_dir=str(tmp_path),
    )

    heuristics = mock.MagicMock()
    heuristics.calc_ms_frame_ranges.return_value = (
        None,
        None,
        {ms_name: {'0': '100.1~100.4GHz;100.6~100.9GHz'}},
        None,
        None,
        None,
        None,
    )
    heuristics.field.return_value = ['0']

    imaging_target = {
        'datacolumn': 'data',
        'vis': [ms_name],
        'field': 'TARGET_A',
        'intent': 'TARGET',
        'phasecenter': 'ICRS 00:00:00.0 00.00.00.0',
        'spw': '0',
        'spwsel_lsrk': {'spw0': '100.1~100.4GHz;100.6~100.9GHz LSRK'},
        'specmode': 'mfs',
        'heuristics': heuristics,
        'spwsel_low_bandwidth': False,
        'spwsel_low_spread': False,
    }

    task = SerialUVcontSub.__new__(SerialUVcontSub)
    task.inputs = inputs
    task._executor = mock.MagicMock()
    task._executor.execute.return_value = {}

    with (
        mock.patch('pipeline.hif.tasks.uvcontsub.uvcontsub.makeimlist.MakeImList') as mock_makeimlist,
        mock.patch(
            'pipeline.hif.tasks.uvcontsub.uvcontsub.utils.to_CASA_intent', return_value='OBSERVE_TARGET#ON_SOURCE'
        ),
        mock.patch('pipeline.hif.tasks.uvcontsub.uvcontsub.casa_tasks.uvcontsub') as mock_uvcontsub,
    ):
        mock_makeimlist.return_value.prepare.return_value = SimpleNamespace(targets=[imaging_target])
        result = task.prepare()

    uvcontsub_kwargs = mock_uvcontsub.call_args.kwargs
    assert uvcontsub_kwargs['spw'] == '2,5'
    assert uvcontsub_kwargs['fitspec'] == {
        '0': {
            '2': {'chan': '100.1000000000~100.4000000000GHz', 'fitorder': 1},
            '5': {'chan': '100.6000000000~100.9000000000GHz', 'fitorder': 1},
        }
    }
    assert [entry['spw'] for entry in result.field_intent_spw_list] == ['2', '5']
