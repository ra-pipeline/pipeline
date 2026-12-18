"""Unit tests for pipeline.infrastructure.utils.asdm."""

from __future__ import annotations

from unittest import mock

import pyasdm

from pipeline.infrastructure.utils import asdm as asdm_utils

SYNTHETIC_SCAN_XML = """\
<?xml version="1.0" encoding="UTF-8"?>
<ScanTable xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" schemaVersion="3">
  <Entity entityId="uid://X0/X0/X4" entityTypeName="ScanTable" schemaVersion="3" documentVersion="1"/>
  <ContainerEntity entityId="uid://X0/X0/X1" entityTypeName="ASDM" schemaVersion="3" documentVersion="1"/>
  <row>
    <execBlockId>ExecBlock_0</execBlockId>
    <scanNumber>1</scanNumber>
    <startTime>7090683272335387903</startTime>
    <endTime>7090683272435387903</endTime>
    <numIntent>1</numIntent>
    <numSubscan>1</numSubscan>
    <scanIntent>1 1 OBSERVE_TARGET</scanIntent>
    <calDataType>1 1 NONE</calDataType>
    <calibrationSet>1 1 NONE</calibrationSet>
    <calibrationFunction>1 1 UNSPECIFIED</calibrationFunction>
    <calibrationOnLine>1 1 false</calibrationOnLine>
    <antennaId>1 1 Antenna_0</antennaId>
    <fieldName>1 1 Field_0</fieldName>
    <sourceName>1 1 Source_0</sourceName>
  </row>
</ScanTable>
"""


def test_get_candidate_ms_dirs():
    """Verify candidate directory ordering with and without distinct origin_ms."""
    ms = mock.MagicMock()
    ms.name = '/tmp/child.ms'
    ms.origin_ms = '/tmp/origin.ms'
    assert asdm_utils.get_candidate_ms_dirs(ms) == ['/tmp/child.ms', '/tmp/origin.ms']

    ms.origin_ms = '/tmp/child.ms'
    assert asdm_utils.get_candidate_ms_dirs(ms) == ['/tmp/child.ms']

    ms.origin_ms = None
    assert asdm_utils.get_candidate_ms_dirs(ms) == ['/tmp/child.ms']


def test_load_asdm_table_xml_and_bin(tmp_path):
    """Verify load_asdm_table loads both XML and binary MIME tables."""
    a = pyasdm.ASDM()
    scan = a.getScan()
    scan.fromXML(SYNTHETIC_SCAN_XML)
    scan._fileAsBin = True
    scan.toFile(str(tmp_path))

    # BulkStoreRef XML + .bin pair
    loaded = asdm_utils.load_asdm_table(str(tmp_path), 'Scan')
    assert loaded is not None
    assert len(loaded.get()) == 1

    # .bin alone
    (tmp_path / 'Scan.xml').unlink()
    loaded_bin = asdm_utils.load_asdm_table(str(tmp_path), 'Scan')
    assert loaded_bin is not None
    assert len(loaded_bin.get()) == 1


def test_copy_asdm_table_files_copies_xml_and_bin(tmp_path):
    """Verify copy_asdm_table_files copies both .xml and .bin files when present."""
    src = tmp_path / 'src'
    dst = tmp_path / 'dst'
    src.mkdir()
    dst.mkdir()

    (src / 'SpectralWindow.xml').write_text('<BulkStoreRef/>')
    (src / 'SpectralWindow.bin').write_bytes(b'binary-spw')
    (src / 'DataDescription.xml').write_text('<DataDescriptionTable/>')

    asdm_utils.copy_asdm_table_files(str(src), str(dst), ('SpectralWindow', 'DataDescription'))

    assert (dst / 'SpectralWindow.xml').read_text() == '<BulkStoreRef/>'
    assert (dst / 'SpectralWindow.bin').read_bytes() == b'binary-spw'
    assert (dst / 'DataDescription.xml').read_text() == '<DataDescriptionTable/>'
    assert not (dst / 'DataDescription.bin').exists()


def test_propagate_ms_asdm_metadata():
    """Verify origin_ms and non-empty asdm_spw_mapping propagation."""
    parent = mock.MagicMock()
    parent.name = '/tmp/parent.ms'
    parent.origin_ms = '/tmp/origin.ms'
    parent.asdm_spw_mapping = {1: 0, 0: 1}

    child = mock.MagicMock()
    child.asdm_spw_mapping = None

    asdm_utils.propagate_ms_asdm_metadata(child, parent)
    assert child.origin_ms == '/tmp/origin.ms'
    assert child.asdm_spw_mapping == {1: 0, 0: 1}
    assert child.asdm_spw_mapping is not parent.asdm_spw_mapping

    # Empty parent mapping should not overwrite child.asdm_spw_mapping with {}
    parent_empty = mock.MagicMock()
    parent_empty.name = '/tmp/parent2.ms'
    parent_empty.origin_ms = None
    parent_empty.asdm_spw_mapping = {}

    child2 = mock.MagicMock()
    child2.asdm_spw_mapping = None
    asdm_utils.propagate_ms_asdm_metadata(child2, parent_empty)
    assert child2.origin_ms == '/tmp/parent2.ms'
    assert child2.asdm_spw_mapping is None

    # Unconfigured MagicMock mapping should also be ignored
    parent_mock = mock.MagicMock()
    parent_mock.name = '/tmp/parent3.ms'
    parent_mock.origin_ms = None
    child3 = mock.MagicMock()
    child3.asdm_spw_mapping = None
    asdm_utils.propagate_ms_asdm_metadata(child3, parent_mock)
    assert child3.asdm_spw_mapping is None
