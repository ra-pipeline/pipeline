"""Test plotms bypass behavior using the real job wrapper and mocked CASA."""

from __future__ import annotations

import importlib.util
import logging
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import Mock

import pytest
from PIL import Image

if TYPE_CHECKING:
    from typing import Any


@pytest.fixture
def infrastructure(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Load the job wrapper without initializing CASA or the pipeline package."""
    directory = Path(__file__).resolve().parents[2] / 'pipeline' / 'infrastructure'
    package = ModuleType('_plotms_test_infrastructure')
    package.__path__ = []
    package.logging = SimpleNamespace(get_logger=lambda *args, **kwargs: logging.getLogger(args[0]))
    package.utils = SimpleNamespace(natural_sort=sorted)
    monkeypatch.setitem(sys.modules, package.__name__, package)

    def load(name: str) -> ModuleType:
        spec = importlib.util.spec_from_file_location(f'{package.__name__}.{name}', directory / f'{name}.py')
        module = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, spec.name, module)
        spec.loader.exec_module(module)
        setattr(package, name, module)
        return module

    backend = Mock(return_value='real plotms result')

    class Plotms:
        def __call__(
            self,
            vis: str = '',
            plotfile: str = '',
            overwrite: bool = False,
            spw: str = '',
            antenna: str = '',
            field: str = '',
            iteraxis: str = '',
        ) -> Any:
            return backend(vis=vis, plotfile=plotfile, overwrite=overwrite)

    task = Plotms()
    monkeypatch.setitem(sys.modules, 'casaplotms', SimpleNamespace(plotms=task, __all__=['plotms']))
    monkeypatch.setitem(sys.modules, 'casatasks', SimpleNamespace(__all__=[]))
    return SimpleNamespace(plotms=load('plotms'), jobs=load('jobrequest'), task=task, backend=backend)


@pytest.fixture
def framework(infrastructure: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Load the real iterator and merger with offline infrastructure dependencies."""
    package = sys.modules[infrastructure.jobs.__package__]
    root = ModuleType('pipeline')
    root.infrastructure = package
    monkeypatch.setitem(sys.modules, 'pipeline', root)
    monkeypatch.setitem(sys.modules, 'pipeline.infrastructure', package)
    monkeypatch.setitem(sys.modules, 'pipeline.infrastructure.jobrequest', infrastructure.jobs)
    package.daskhelpers = Mock()
    package.mpihelpers = Mock()
    package.casa_tasks = SimpleNamespace(plotms=lambda **kw: infrastructure.jobs.JobRequest(infrastructure.task, **kw))
    conversion = ModuleType(f'{package.__name__}.utils.conversion')
    conversion.flatten = Mock()
    conversion.safe_split = lambda value: value.split(',')
    monkeypatch.setitem(sys.modules, conversion.__name__, conversion)
    path = Path(__file__).resolve().parents[2] / 'pipeline' / 'infrastructure' / 'utils' / 'framework.py'
    spec = importlib.util.spec_from_file_location(f'{package.__name__}.utils.framework', path)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    return module


def test_bypass_warns_once(
    infrastructure: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Warn on the first bypass and retain per-call details at DEBUG."""
    monkeypatch.setenv('PIPELINE_DISABLE_PLOTMS', '1')
    job = infrastructure.jobs.JobRequest(infrastructure.task, vis='test_small.ms')
    with caplog.at_level(logging.DEBUG):
        job.execute()
        job.execute()
        monkeypatch.delenv('PIPELINE_DISABLE_PLOTMS')
        job.execute()
        monkeypatch.setenv('PIPELINE_DISABLE_PLOTMS', '1')
        job.execute()
    warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
    debug = [record for record in caplog.records if record.levelno == logging.DEBUG and 'Bypassing' in record.message]
    assert len(warnings) == 1
    assert 'output images are placeholders' in warnings[0].message
    assert len(debug) == 3


@pytest.mark.parametrize('iteraxis', ['spw', 'antenna', 'field', None])
@pytest.mark.parametrize('count', [1, 3])
@pytest.mark.parametrize('preserve_existing', [False, True])
def test_iterated_placeholders(
    infrastructure: SimpleNamespace,
    framework: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    iteraxis: str | None,
    count: int,
    preserve_existing: bool,
) -> None:
    """Keep every final plot and existing file without creating temporary images."""
    monkeypatch.setenv('PIPELINE_DISABLE_PLOTMS', '1')
    monkeypatch.chdir(tmp_path)
    pairs = []
    for index in range(count):
        path = tmp_path / 'plots' / f'plot{index}.png'
        kw = {iteraxis: str(index)} if iteraxis else {'spw': str(index)}
        job = infrastructure.jobs.JobRequest(infrastructure.task, plotfile=str(path), **kw)
        pairs.append((job, SimpleNamespace(abspath=str(path))))
    existing = Path(pairs[0][1].abspath)
    if preserve_existing:
        existing.parent.mkdir()
        existing.write_bytes(b'existing plot')
    assert framework.plotms_iterate(pairs, iteraxis) == [wrapper for _, wrapper in pairs]
    if preserve_existing:
        assert existing.read_bytes() == b'existing plot'
    assert set(tmp_path.rglob('*.png')) == {Path(wrapper.abspath) for _, wrapper in pairs}
    for _, wrapper in pairs[1 if preserve_existing else 0 :]:
        with Image.open(wrapper.abspath) as image:
            assert image.format == 'PNG'
    infrastructure.backend.assert_not_called()
    framework.mpihelpers.SyncTask.assert_not_called()
    framework.mpihelpers.AsyncTask.assert_not_called()
    framework.daskhelpers.FutureTask.assert_not_called()


@pytest.mark.parametrize('value', [None, '', '0', 'false', 'off'])
def test_normal_execution(infrastructure: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, value: str | None) -> None:
    """Retain the real backend unless the environment explicitly disables it."""
    monkeypatch.delenv('PIPELINE_DISABLE_PLOTMS', raising=False)
    if value is not None:
        monkeypatch.setenv('PIPELINE_DISABLE_PLOTMS', value)
    job = infrastructure.jobs.JobRequest(infrastructure.task, vis='test_small.ms')
    assert job.execute() == 'real plotms result'
    infrastructure.backend.assert_called_once_with(vis='test_small.ms', plotfile='', overwrite=False)


@pytest.mark.parametrize('value', ['1', 'true', 'yes', 'on', ' TRUE '])
def test_bypass_at_execution(
    infrastructure: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, value: str
) -> None:
    """Bypass already queued jobs without losing arguments or execution hooks."""
    path = tmp_path / 'nested' / 'plot.png'
    job = infrastructure.jobs.JobRequest(infrastructure.task, 'test_small.ms', str(path))
    prehook, posthook = Mock(), Mock()
    infrastructure.jobs.PREHOOKS.append(prehook)
    infrastructure.jobs.POSTHOOKS.append(posthook)
    monkeypatch.setenv('PIPELINE_DISABLE_PLOTMS', value)
    assert job.execute() is True
    infrastructure.backend.assert_not_called()
    prehook.assert_called_once_with(job)
    posthook.assert_called_once_with(job)
    with Image.open(path) as image:
        assert image.format == 'PNG'
        assert image.size == (640, 120)
        assert image.convert('L').getextrema()[0] < 255
    monkeypatch.delenv('PIPELINE_DISABLE_PLOTMS')
    assert job.execute() == 'real plotms result'


def test_bypass_without_output(infrastructure: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    """Skip calls that accumulate panels without exporting an image."""
    monkeypatch.setenv('PIPELINE_DISABLE_PLOTMS', '1')
    assert infrastructure.jobs.JobRequest(infrastructure.task, vis='test_small.ms').execute() is True
    infrastructure.backend.assert_not_called()


def test_bypass_keyword_output(
    infrastructure: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Pass keyword output and overwrite settings through the job wrapper."""
    monkeypatch.setenv('PIPELINE_DISABLE_PLOTMS', '1')
    path = tmp_path / 'plot.png'
    path.write_bytes(b'existing plot')
    job = infrastructure.jobs.JobRequest(infrastructure.task, plotfile=str(path), overwrite=True)
    assert job.execute() is True
    infrastructure.backend.assert_not_called()
    with Image.open(path) as image:
        assert image.format == 'PNG'


def test_other_jobs_still_execute(infrastructure: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep other task execution active while plotms is disabled."""
    monkeypatch.setenv('PIPELINE_DISABLE_PLOTMS', '1')
    calls = Mock(return_value='science result')

    def other_task(vis: str = '') -> str:
        return calls(vis)

    assert infrastructure.jobs.JobRequest(other_task, vis='test_small.ms').execute() == 'science result'
    calls.assert_called_once_with('test_small.ms')


def test_placeholder_overwrite(infrastructure: SimpleNamespace, tmp_path: Path) -> None:
    """Respect existing plots unless overwrite was requested."""
    path = tmp_path / 'plot.png'
    path.write_bytes(b'existing plot')
    assert infrastructure.plotms.create_placeholder(str(path)) is True
    assert path.read_bytes() == b'existing plot'
    assert infrastructure.plotms.create_placeholder(str(path), overwrite=True) is True
    with Image.open(path) as image:
        assert image.format == 'PNG'
