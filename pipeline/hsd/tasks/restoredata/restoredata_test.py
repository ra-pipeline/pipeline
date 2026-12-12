"""Unit tests for single-dish restoredata and importdata exclude_spw handling."""

from types import SimpleNamespace
from unittest import mock

import pytest

from pipeline.hsd.tasks.importdata import importdata as sd_importdata
from pipeline.hsd.tasks.restoredata import restoredata as sd_restoredata
from pipeline.hsdn.tasks.importdata import importdata as nro_importdata
from pipeline.infrastructure.launcher import Context


@pytest.fixture
def context(tmp_path, monkeypatch, request):
    """Create an isolated pipeline Context in tmp_path."""
    monkeypatch.chdir(tmp_path)
    return Context(name=request.node.name)


def test_sd_and_nro_importdata_inputs_exclude_spw(context):
    """Verify SDImportDataInputs defaults to '*#SQLD' while NRO stays at ''."""
    assert sd_importdata.SDImportDataInputs(context=context).exclude_spw == '*#SQLD'
    assert sd_importdata.SDImportDataInputs(context=context, exclude_spw=None).exclude_spw == '*#SQLD'
    assert sd_importdata.SDImportDataInputs(context=context, exclude_spw='').exclude_spw == ''
    assert nro_importdata.NROImportDataInputs(context=context).exclude_spw == ''


@pytest.mark.parametrize(
    'pipeline_version, expected_exclude_spw',
    [
        ('2026.3.0.48', ''),
        ('2026.3.0.49', '*#SQLD'),
        ('2026.3.0.50+dev', '*#SQLD'),
        (None, ''),
        ('not-a-version', ''),
    ],
)
def test_sdrestoredata_do_importasdm_exclude_spw_cutoff(
    context,
    monkeypatch,
    pipeline_version,
    expected_exclude_spw,
):
    """Verify SDRestoreData._do_importasdm respects the manifest version cutoff."""
    task = sd_restoredata.SDRestoreData.__new__(sd_restoredata.SDRestoreData)
    task.inputs = SimpleNamespace(
        context=context,
        lazy=False,
        bdfflags=True,
        asis='SBSummary',
        ocorr_mode='ao',
        hm_rasterscan='time',
        exclude_spw=None,
    )
    task._executor = mock.Mock()
    task._executor.execute.return_value = 'import_result'
    task._do_get_manifest = mock.Mock(return_value=object())
    task._extract_casa_pipeline_version = mock.Mock(return_value=('6.7.4', pipeline_version, 1))

    captured = {}

    def _fake_container(*args, **kwargs):
        captured.update(kwargs)
        return mock.Mock()

    monkeypatch.setattr(sd_restoredata.vdp, 'InputsContainer', _fake_container)
    monkeypatch.setattr(sd_restoredata.importdata, 'SerialSDImportData', lambda container: container)

    result = task._do_importasdm(sessionlist=['default'], vislist=['uid___A002_test'])
    assert result == 'import_result'
    assert captured['exclude_spw'] == expected_exclude_spw


@pytest.mark.parametrize('explicit_exclude_spw', ['', '*#SQLD', '*#SQLD,*#CH_AVG'])
def test_sdrestoredata_explicit_exclude_spw_overrides_manifest(
    context,
    monkeypatch,
    explicit_exclude_spw,
):
    """Verify explicit exclude_spw values override manifest version detection."""
    inputs = sd_restoredata.SDRestoreDataInputs(context=context, exclude_spw=explicit_exclude_spw)
    assert inputs.exclude_spw == explicit_exclude_spw

    task = sd_restoredata.SDRestoreData.__new__(sd_restoredata.SDRestoreData)
    task.inputs = inputs
    task._executor = mock.Mock()
    task._executor.execute.return_value = 'import_result'
    task._do_get_manifest = mock.Mock()

    captured = {}

    def _fake_container(*args, **kwargs):
        captured.update(kwargs)
        return mock.Mock()

    monkeypatch.setattr(sd_restoredata.vdp, 'InputsContainer', _fake_container)
    monkeypatch.setattr(sd_restoredata.importdata, 'SerialSDImportData', lambda container: container)

    result = task._do_importasdm(sessionlist=['default'], vislist=['uid___A002_test'])
    assert result == 'import_result'
    assert captured['exclude_spw'] == explicit_exclude_spw
    task._do_get_manifest.assert_not_called()


@pytest.mark.parametrize(
    'import_exclude_spw, expected_in_script', [('*#SQLD', False), ('', True), ('*#SQLD,*#CH_AVG', True)]
)
def test_sdexportdata_restore_script_records_non_default_exclude_spw(
    context,
    tmp_path,
    import_exclude_spw,
    expected_in_script,
):
    """Verify SDExportData records non-default exclude_spw in restore scripts."""
    from pipeline.hsd.tasks.exportdata import exportdata as sd_exportdata
    from pipeline.infrastructure import basetask

    results_list = basetask.ResultsList([sd_importdata.SDImportDataResults()])
    results_list.inputs = {'hm_rasterscan': 'time', 'exclude_spw': import_exclude_spw}
    proxy = mock.Mock()
    proxy.read.return_value = results_list
    context.results = [proxy]

    task = sd_exportdata.SDExportData.__new__(sd_exportdata.SDExportData)
    captured = {}

    def _fake_template(_ctx, _name, _prod, _ous, restore_task_name, restore_task_args):
        captured['task'] = restore_task_name
        captured['args'] = dict(restore_task_args)
        return 'casa_piperestorescript.py'

    task._export_casa_restore_script_template = _fake_template
    task._export_casa_restore_script(
        context, 'casa_piperestorescript.py', str(tmp_path), 'ous', ['uid___A002_test.ms'], ['default']
    )
    assert captured['task'] == 'hsd_restoredata'
    if expected_in_script:
        assert captured['args']['exclude_spw'] == import_exclude_spw
    else:
        assert 'exclude_spw' not in captured['args']
