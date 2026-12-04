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
        def __call__(self, vis: str = '', plotfile: str = '', overwrite: bool = False) -> Any:
            return backend(vis=vis, plotfile=plotfile, overwrite=overwrite)

    task = Plotms()
    monkeypatch.setitem(sys.modules, 'casaplotms', SimpleNamespace(plotms=task, __all__=['plotms']))
    monkeypatch.setitem(sys.modules, 'casatasks', SimpleNamespace(__all__=[]))
    return SimpleNamespace(plotms=load('plotms'), jobs=load('jobrequest'), task=task, backend=backend)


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
