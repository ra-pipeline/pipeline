"""Utilities for reading and propagating ASDM metadata tables."""

from __future__ import annotations

import os
import shutil
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

from .. import logging

if TYPE_CHECKING:
    from pipeline.domain import MeasurementSet

LOG = logging.get_logger(__name__)

__all__ = [
    'copy_asdm_table_files',
    'get_candidate_ms_dirs',
    'load_asdm_table',
    'propagate_ms_asdm_metadata',
]


def get_candidate_ms_dirs(ms: MeasurementSet) -> list[str]:
    """Return ordered candidate directories for ASDM table lookup on an MS.

    Args:
        ms: Measurement set domain object.

    Returns:
        List containing ``ms.name`` followed by ``ms.origin_ms`` if distinct.
    """
    candidate_dirs = [ms.name]
    origin_ms = getattr(ms, 'origin_ms', None)
    if origin_ms and origin_ms != ms.name:
        candidate_dirs.append(origin_ms)
    return candidate_dirs


def load_asdm_table(directory: str, table_name: str) -> Any | None:
    """Load an ASDM table (.xml or .bin) from a directory using pyasdm.

    Args:
        directory: Path to the directory containing ASDM table files.
        table_name: Name of the ASDM table (e.g., ``'SpectralWindow'``, ``'Source'``, ``'Scan'``, ``'Flag'``).

    Returns:
        Populated pyasdm table instance, or ``None`` if unavailable or parsing fails.
    """
    if not directory or not os.path.isdir(directory):
        return None

    xml_path = os.path.join(directory, f'{table_name}.xml')
    bin_path = os.path.join(directory, f'{table_name}.bin')
    if not (os.path.exists(xml_path) or os.path.exists(bin_path)):
        return None

    try:
        import pyasdm
    except ImportError:
        return None

    asdm = pyasdm.ASDM()
    table = getattr(asdm, f'get{table_name}')()
    try:
        table.setFromFile(directory)
        return table
    except Exception as exc:
        LOG.debug('Could not load %s table via pyasdm from %s: %s', table_name, directory, exc)
        return None


def copy_asdm_table_files(
    src_dir: str,
    dst_dir: str,
    table_names: Sequence[str],
    *,
    source_label: str = 'original MS',
    target_label: str = 'transformed MS',
) -> None:
    """Copy ASDM XML and binary MIME table files from source to destination directory.

    Args:
        src_dir: Source ASDM or MeasurementSet directory.
        dst_dir: Destination MeasurementSet directory.
        table_names: Base ASDM table names without extension (e.g., ``('SpectralWindow', 'DataDescription')``).
        source_label: Human-readable label for the source directory in log messages.
        target_label: Human-readable label for the destination directory in log messages.
    """
    if not os.path.exists(dst_dir):
        return

    for table_name in table_names:
        for ext in ('.xml', '.bin'):
            filename = f'{table_name}{ext}'
            src_path = os.path.join(src_dir, filename)
            if os.path.exists(src_path):
                dst_path = os.path.join(dst_dir, filename)
                LOG.info('Copying %s from %s to %s', filename, source_label, target_label)
                LOG.trace('Copying %s: %s to %s', filename, src_path, dst_path)
                shutil.copyfile(src_path, dst_path)


def propagate_ms_asdm_metadata(child_ms: MeasurementSet, parent_ms: MeasurementSet) -> None:
    """Propagate ASDM provenance and cached SpW mapping from parent MS to child MS.

    Args:
        child_ms: Newly created or transformed MeasurementSet domain object.
        parent_ms: Input MeasurementSet domain object.
    """
    child_ms.origin_ms = getattr(parent_ms, 'origin_ms', None) or parent_ms.name
    mapping = getattr(parent_ms, 'asdm_spw_mapping', None)
    if isinstance(mapping, Mapping) and mapping:
        child_ms.asdm_spw_mapping = dict(mapping)
