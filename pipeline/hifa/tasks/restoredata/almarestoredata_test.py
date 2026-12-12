"""Unit tests for ALMA IF restoredata and importdata exclude_spw handling."""

import os
from types import SimpleNamespace
from unittest import mock

import pytest

from pipeline.hifa.tasks.importdata import almaimportdata
from pipeline.hifa.tasks.restoredata import almarestoredata
from pipeline.infrastructure.launcher import Context


@pytest.fixture
def context(tmp_path, monkeypatch, request):
    monkeypatch.chdir(tmp_path)
    return Context(name=request.node.name)


def test_alma_importdata_inputs_preserves_empty_exclude_spw(context):
    default_inputs = almaimportdata.ALMAImportDataInputs(context=context)
    assert default_inputs.exclude_spw == '*#SQLD'

    none_inputs = almaimportdata.ALMAImportDataInputs(context=context, exclude_spw=None)
    assert none_inputs.exclude_spw == '*#SQLD'

    empty_inputs = almaimportdata.ALMAImportDataInputs(context=context, exclude_spw='')
    assert empty_inputs.exclude_spw == ''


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
def test_almarestoredata_do_importasdm_exclude_spw_cutoff(
    context,
    monkeypatch,
    pipeline_version,
    expected_exclude_spw,
):
    task = almarestoredata.ALMARestoreData.__new__(almarestoredata.ALMARestoreData)
    task.inputs = SimpleNamespace(
        context=context,
        lazy=False,
        bdfflags=True,
        asis='Annotation',
        ocorr_mode='ca',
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

    monkeypatch.setattr(almarestoredata.vdp, 'InputsContainer', _fake_container)
    monkeypatch.setattr(almarestoredata.almaimportdata, 'ALMAImportData', lambda container: container)

    result = task._do_importasdm(sessionlist=['default'], vislist=['uid___A002_test'])
    assert result == 'import_result'
    assert captured['exclude_spw'] == expected_exclude_spw


@pytest.mark.parametrize('explicit_exclude_spw', ['', '*#SQLD', '*#SQLD,*#CH_AVG'])
def test_almarestoredata_explicit_exclude_spw_overrides_manifest(
    context,
    monkeypatch,
    explicit_exclude_spw,
):
    """Verify explicit exclude_spw values override manifest version detection."""
    inputs = almarestoredata.ALMARestoreDataInputs(context=context, exclude_spw=explicit_exclude_spw)
    assert inputs.exclude_spw == explicit_exclude_spw

    task = almarestoredata.ALMARestoreData.__new__(almarestoredata.ALMARestoreData)
    task.inputs = inputs
    task._executor = mock.Mock()
    task._executor.execute.return_value = 'import_result'
    task._do_get_manifest = mock.Mock()

    captured = {}

    def _fake_container(*args, **kwargs):
        captured.update(kwargs)
        return mock.Mock()

    monkeypatch.setattr(almarestoredata.vdp, 'InputsContainer', _fake_container)
    monkeypatch.setattr(almarestoredata.almaimportdata, 'ALMAImportData', lambda container: container)

    result = task._do_importasdm(sessionlist=['default'], vislist=['uid___A002_test'])
    assert result == 'import_result'
    assert captured['exclude_spw'] == explicit_exclude_spw
    task._do_get_manifest.assert_not_called()


@pytest.mark.parametrize(
    'import_exclude_spw, expected_in_script', [('*#SQLD', False), ('', True), ('*#SQLD,*#CH_AVG', True)]
)
def test_almaexportdata_restore_script_records_non_default_exclude_spw(
    context,
    tmp_path,
    import_exclude_spw,
    expected_in_script,
):
    """Verify ALMAExportData records non-default exclude_spw in restore scripts."""
    from pipeline.h.tasks.importdata.importdata import ImportDataResults
    from pipeline.hifa.tasks.exportdata import almaexportdata
    from pipeline.infrastructure import basetask

    results_list = basetask.ResultsList([ImportDataResults()])
    results_list.inputs = {'exclude_spw': import_exclude_spw}
    proxy = mock.Mock()
    proxy.read.return_value = results_list
    context.results = [proxy]

    os.makedirs(context.report_dir, exist_ok=True)
    products_dir = tmp_path / 'products'
    products_dir.mkdir()

    task = almaexportdata.ALMAExportData.__new__(almaexportdata.ALMAExportData)
    task.NameBuilder = mock.Mock()
    out_script = products_dir / 'casa_piperestorescript.py'
    task.NameBuilder.casa_script.return_value = str(out_script)

    task._export_casa_restore_script(
        context, 'casa_piperestorescript.py', str(products_dir), 'ous', ['uid___A002_test.ms'], ['default']
    )
    text = out_script.read_text()
    if expected_in_script:
        assert f'exclude_spw={import_exclude_spw!r}' in text
    else:
        assert 'exclude_spw=' not in text
