from __future__ import annotations

import os
import shutil
from xml.etree import ElementTree

from pipeline.infrastructure import casa_tools
from pipeline.recipereducer import RECIPES_DIR
from tests.testing_utils import PipelineTester, ensure_working_dir, require_dataset_dir

_VLASS2_2_VIS = 'VLASS2.2.sb40889925.eb40967634.59536.14716583333_J232327.4+5024320_split.ms'


def _prepare_vlass_seip_working_dir(
    pt: PipelineTester,
    data_directory: str | None,
    test_directory: str,
    param_filename: str,
) -> None:
    """Copy SEIP parameters and relocate the VLASS1Q catalog path into the working directory."""
    ensure_working_dir(pt)
    if pt.compare_only:
        return

    parameter_list_file = casa_tools.utils.resolve(os.path.join(test_directory, param_filename))
    shutil.copyfile(parameter_list_file, casa_tools.utils.resolve(f'{pt.output_dir}/working/SEIP_parameter.list'))

    # Rewrite the catalog path in the repo recipe so it works with any data root or CASA datapath.
    if data_directory:
        catalog_path = os.path.abspath(os.path.join(data_directory, 'vlass', 'VLASS1Q.fits'))
    else:
        catalog_path = os.path.abspath(casa_tools.utils.resolve('vlass/VLASS1Q.fits'))
    if not os.path.isfile(catalog_path):
        raise FileNotFoundError(f'VLASS catalog file not found: {catalog_path}')

    recipe_src = os.path.join(RECIPES_DIR, 'procedure_vlassSEIP.xml')
    tree = ElementTree.parse(recipe_src)
    updated = False
    for param in tree.findall('.//Parameter'):
        if param.findtext('Keyword') == 'vlass_ql_database':
            val = param.find('Value')
            if val is not None:
                val.text = catalog_path
                updated = True
    if not updated:
        raise ValueError(f'vlass_ql_database parameter not found in {recipe_src}')
    tree.write(os.path.join(pt.output_dir, 'working', 'procedure_vlassSEIP.xml'))


def test_VLASS2_2__se_cont_mosaic_procedure_vlassSEIP__regression(data_directory):
    """Run VLASS regression.

    Recipe name:                   procedure_vlassSEIP.xml
    Dataset:                       VLASS2.2.sb40889925.eb40967634.59536.14716583333_J232327.4+5024320_split.ms
    """
    test_directory = require_dataset_dir(data_directory, 'vlass/se_cont_mosaic')
    vlass_ms_dir = require_dataset_dir(data_directory, f'vlass/{_VLASS2_2_VIS}')
    vlass_root = os.path.dirname(vlass_ms_dir.rstrip(os.sep))
    ref_directory = 'pl-regressiontest/vlass_se_cont_mosaic/'

    pt = PipelineTester(
        visname=[_VLASS2_2_VIS],
        recipe='procedure_vlassSEIP.xml',
        input_dir=f'{vlass_root}/',
        expectedoutput_dir=ref_directory,
    )

    _prepare_vlass_seip_working_dir(pt, data_directory, test_directory, 'SEIP_parameter.list')
    pt.run(telescope='vla')


def test_VLASS2_2__se_cont_awp32_procedure_vlassSEIP__regression(data_directory):
    """Run VLASS regression.

    Recipe name:                   procedure_vlassSEIP.xml
    Dataset:                       VLASS2.2.sb40889925.eb40967634.59536.14716583333_J232327.4+5024320_split.ms
    """
    test_directory = require_dataset_dir(data_directory, 'vlass/se_cont_awp32')
    vlass_ms_dir = require_dataset_dir(data_directory, f'vlass/{_VLASS2_2_VIS}')
    vlass_root = os.path.dirname(vlass_ms_dir.rstrip(os.sep))
    ref_directory = 'pl-regressiontest/vlass_se_cont_awp32/'

    pt = PipelineTester(
        visname=[_VLASS2_2_VIS],
        recipe='procedure_vlassSEIP.xml',
        input_dir=f'{vlass_root}/',
        expectedoutput_dir=ref_directory,
    )

    _prepare_vlass_seip_working_dir(pt, data_directory, test_directory, 'SEIP_parameter_awp32.list')
    pt.run(telescope='vla')


def test_VLASS2_2__se_cube_procedure_vlassCCIP__regression(data_directory):
    """Run VLASS regression.

    Recipe name:                procedure_vlassCCIP.xml
    Dataset:                    VLASS2.2.sb40889925.eb40967634.59536.14716583333_J232327.4+5024320_split.ms
    """
    test_directory = require_dataset_dir(data_directory, 'vlass/se_cube')
    vlass_ms_dir = require_dataset_dir(data_directory, f'vlass/{_VLASS2_2_VIS}')
    vlass_root = os.path.dirname(vlass_ms_dir.rstrip(os.sep))
    ref_directory = 'pl-regressiontest/vlass_se_cube/'

    pt = PipelineTester(
        visname=[_VLASS2_2_VIS],
        recipe='procedure_vlassCCIP.xml',
        input_dir=f'{vlass_root}/',
        expectedoutput_dir=ref_directory,
    )

    ensure_working_dir(pt)

    # Copy parameter list files and reimaging resources into the working directory
    if not pt.compare_only:
        seip_parameter_list_file = casa_tools.utils.resolve(os.path.join(test_directory, 'SEIP_parameter.list'))
        shutil.copyfile(
            seip_parameter_list_file, casa_tools.utils.resolve(f'{pt.output_dir}/working/SEIP_parameter.list')
        )

        ccip_parameter_list_file = casa_tools.utils.resolve(os.path.join(test_directory, 'CCIP_parameter_sg16.list'))
        shutil.copyfile(
            ccip_parameter_list_file, casa_tools.utils.resolve(f'{pt.output_dir}/working/CCIP_parameter.list')
        )

        reimaging_resources_file = casa_tools.utils.resolve(os.path.join(test_directory, 'reimaging_resources.tgz'))
        shutil.copyfile(
            reimaging_resources_file, casa_tools.utils.resolve(f'{pt.output_dir}/working/reimaging_resources.tgz')
        )

    pt.run(telescope='vla')


def test_VLASS2_1__procedure_hifvcalvlass__regression(data_directory):
    """Run VLASS regression.

    Recipe name:            procedure_hifvcalvlass.xml
    Dataset:                VLASS2.1.sb39020033.eb39038648.59173.7629213426
    """
    test_directory = require_dataset_dir(data_directory, 'vlass/cal')
    ref_directory = 'pl-regressiontest/vlass_cal'

    pt = PipelineTester(
        visname=['VLASS2.1.sb39020033.eb39038648.59173.7629213426'],
        recipe='procedure_hifvcalvlass.xml',
        input_dir=test_directory,
        expectedoutput_dir=ref_directory,
    )

    pt.run(telescope='vla')
