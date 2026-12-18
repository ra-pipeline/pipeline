"""Offline unit tests for sparse-EB and N-to-1 SPW handling in hif_selfcal."""

from __future__ import annotations

from types import SimpleNamespace
from unittest import mock

import pipeline.domain.measures as measures
from pipeline.domain.observingrun import ObservingRun
from pipeline.hif.tasks.selfcal.renderer import SelfCalQARenderer
from pipeline.hif.tasks.selfcal.selfcal import Selfcal


def _make_spw(spw_id: int, band: str = 'ALMA_RB_06') -> mock.MagicMock:
    """Create a mock SpectralWindow with band and frequency metadata."""
    spw = mock.MagicMock()
    spw.id = spw_id
    spw.band = band
    spw.num_channels = 64
    spw.mean_frequency = measures.Frequency(230.0, measures.FrequencyUnits.GIGAHERTZ)
    spw.bandwidth = measures.Frequency(1.0, measures.FrequencyUnits.GIGAHERTZ)
    return spw


def test_get_band_name_skips_sparse_first_ms() -> None:
    """Verify Selfcal._get_band_name resolves the band from the first MS containing spw_virtual."""
    ms_sparse = mock.MagicMock()
    ms_sparse.name = 'uid___A002_X000000_X000.ms'
    spw3 = _make_spw(3, band='ALMA_RB_06')
    ms_valid = mock.MagicMock()
    ms_valid.name = 'uid___A002_X000000_X001.ms'
    ms_valid.get_spectral_windows.return_value = [spw3]

    obs_run = mock.MagicMock(spec=ObservingRun)
    obs_run.get_ms.side_effect = lambda name: ms_valid if name == ms_valid.name else ms_sparse
    obs_run.virtual2real_spw_ids.side_effect = lambda _v, ms: [3] if ms is ms_valid else []

    task = Selfcal.__new__(Selfcal)
    task.inputs = SimpleNamespace(
        context=SimpleNamespace(
            observing_run=obs_run,
            project_summary=SimpleNamespace(telescope='ALMA'),
        )
    )

    assert task._get_band_name({'spw': '0,1', 'vis': [ms_sparse.name, ms_valid.name]}) == 'ALMA_RB_06'


def test_split_scaltargets_skips_sparse_ms_with_none_spwsel(tmp_path, monkeypatch) -> None:
    """Verify _split_scaltargets skips MSes where get_real_spwsel returns 'NONE'."""
    monkeypatch.chdir(tmp_path)
    ms_sparse_name = 'uid___A002_X000000_X000.ms'
    ms_valid_name = 'uid___A002_X000000_X001.ms'
    spw3 = _make_spw(3)
    ms_valid = mock.MagicMock()
    ms_valid.name = ms_valid_name
    ms_valid.get_spectral_windows.return_value = [spw3]

    obs_run = mock.MagicMock(spec=ObservingRun)
    obs_run.get_real_spwsel.side_effect = lambda _spwsel, vis_list: ['NONE' if vis_list[0] == ms_sparse_name else '3']
    obs_run.get_ms.return_value = ms_valid

    target = {
        'field': 'TARGET_A',
        'spw': '0',
        'uvrange': '',
        'datatype': 'REGCAL_CONTLINE_SCIENCE',
        'vis': [ms_sparse_name, ms_valid_name],
    }

    task = Selfcal.__new__(Selfcal)
    task.inputs = SimpleNamespace(
        parallel='false',
        contfile=str(tmp_path / 'missing_cont.dat'),
        context=SimpleNamespace(
            observing_run=obs_run,
            project_summary=SimpleNamespace(telescope='ALMA'),
        ),
    )
    task._executor = mock.MagicMock()
    task._flag_lines = mock.MagicMock()
    task._restore_flags = mock.MagicMock()
    task._remove_ms = mock.MagicMock()
    task._get_band_name = lambda _t: 'ALMA_RB_06'
    task.get_spw_chanbin = lambda *_args: 1

    with (
        mock.patch('pipeline.hif.tasks.selfcal.selfcal.utils.ignore_pointing'),
        mock.patch('pipeline.hif.tasks.selfcal.selfcal.TaskQueue') as mock_tq,
        mock.patch('pipeline.hif.tasks.selfcal.selfcal.casa_tasks.mstransform'),
    ):
        task._split_scaltargets([target])

    # Only ms_valid_name should be queued for mstransform.
    assert mock_tq.return_value.__enter__.return_value.add_jobrequest.call_count == 1
    assert target['spw_real'][ms_sparse_name] == 'NONE'
    assert target['spw_real'][ms_valid_name] == '3'
    assert target['sc_vislist'] == [ms_valid_name]


def test_selfcal_renderer_make_summary_table_skips_sparse_first_vis(tmp_path) -> None:
    """Verify SelfCalQARenderer.make_summary_table skips vislist entries missing solint."""
    renderer = SelfCalQARenderer.__new__(SelfCalQARenderer)
    vis0 = 'uid___A002_X000000_X000.ms'
    vis1 = 'uid___A002_X000000_X001.ms'
    cleantarget = {
        'sc_lib': {
            'obstype': 'single-point',
            'vislist': [vis0, vis1],
            vis0: {},
            vis1: {
                'inf': {
                    'SNR_pre': 10.0,
                    'SNR_post': 20.0,
                    'RMS_pre': 0.001,
                    'Beam_major_pre': 0.5,
                    'Beam_minor_pre': 0.4,
                    'Beam_PA_pre': 10.0,
                    'Beam_major_post': 0.5,
                    'Beam_minor_post': 0.4,
                    'Beam_PA_post': 10.0,
                    'spwmap': [0],
                }
            },
        }
    }
    antpos_plots = {
        vis0: SimpleNamespace(parameters={'nsols': 0, 'nflagged_sols': 0}),
        vis1: SimpleNamespace(parameters={'nsols': 10, 'nflagged_sols': 1}),
    }
    fracflag_plots = {vis0: None, vis1: None}
    context = SimpleNamespace(report_dir=str(tmp_path))

    with (
        mock.patch('pipeline.hif.tasks.selfcal.renderer.utils.plots_to_html', return_value=['', '']),
        mock.patch(
            'pipeline.hif.tasks.selfcal.renderer.utils.merge_td_columns',
            side_effect=lambda x, **_kwargs: x,
        ),
        mock.patch(
            'pipeline.hif.tasks.selfcal.renderer.utils.merge_td_rows',
            side_effect=lambda x, **_kwargs: x,
        ),
    ):
        rows, _ = renderer.make_summary_table(context, None, cleantarget, 'inf', [], antpos_plots, {}, fracflag_plots)

    assert '10.000' in str(rows)
    assert '20.000' in str(rows)

    cleantarget['sc_lib'][vis1]['inf_EB'] = {**cleantarget['sc_lib'][vis1]['inf'], 'fallback': 'spwmap'}
    with (
        mock.patch('pipeline.hif.tasks.selfcal.renderer.utils.plots_to_html', return_value=['', '']),
        mock.patch(
            'pipeline.hif.tasks.selfcal.renderer.utils.merge_td_columns',
            side_effect=lambda x, **_kwargs: x,
        ),
        mock.patch(
            'pipeline.hif.tasks.selfcal.renderer.utils.merge_td_rows',
            side_effect=lambda x, **_kwargs: x,
        ),
    ):
        _, nsol_rows = renderer.make_summary_table(
            context, None, cleantarget, 'inf_EB', [], antpos_plots, {}, fracflag_plots
        )

    assert 'SPWMAP' in str(nsol_rows)
