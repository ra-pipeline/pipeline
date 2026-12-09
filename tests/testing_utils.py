from __future__ import annotations

import ast
import collections
import gc
import glob
import json
import math
import numbers
import os
import re
import shutil
from typing import TYPE_CHECKING

import packaging.version
import pytest

from pipeline import environment, infrastructure, recipereducer
from pipeline.infrastructure import casa_tools, executeppr, executevlappr, launcher, utils
from pipeline.infrastructure.renderer import regression
from pipeline.infrastructure import pipeline_statistics
from pipeline.h.cli import cli as h_cli


if TYPE_CHECKING:
    from typing import Any, Literal

    from packaging.version import Version
    from pipeline.infrastructure.launcher import Context

LOG = infrastructure.logging.get_logger(__name__)


def _current_test_output_dir() -> str | None:
    """Derive a normalized output directory name from ``PYTEST_CURRENT_TEST``."""
    current_test = os.environ.get('PYTEST_CURRENT_TEST', '')
    if '::' not in current_test:
        return None
    node_name = current_test.rsplit('::', 1)[-1]
    node_name = re.sub(r'\s+\((?:setup|call|teardown)\)$', '', node_name)
    node_name = node_name.split('[', 1)[0]
    return re.sub(r'^test_?|_?regression$', '', node_name).strip('_') or None


def pipeline_stats_reference_prefix(output_dir: str) -> str:
    """Return the file name prefix of a test's pipeline stats reference files, given the test's output_dir."""
    return f'pipeline_stats_{os.path.basename(os.path.normpath(output_dir))}.'


def ensure_working_dir(pt: PipelineTester) -> None:
    """Ensure the working directory exists for a PipelineTester instance.

    Args:
        pt: PipelineTester instance whose output_dir working directory should be created.

    Raises:
        OSError: If the directory cannot be created due to permission or other OS-level errors.
    """
    try:
        os.makedirs(f'{pt.output_dir}/working/', exist_ok=True)
    except OSError as exc:
        LOG.warning("Failed to create working directory for %s: %s", pt.output_dir, exc)
        raise


def setup_flux_antennapos(test_directory: str, output_dir: str) -> None:
    """Copy flux.csv and antennapos.csv into the working directory.
    Args:
        test_directory: Directory where flux.csv and antennapos.csv are located.
        output_dir: Output directory where the working directory is located.

    Raises:
        OSError: If the files cannot be copied due to permission or other OS-level errors.
    """
    flux_file = casa_tools.utils.resolve(f'{test_directory}/flux.csv')
    antennapos_file = casa_tools.utils.resolve(f'{test_directory}/antennapos.csv')

    try:
        os.makedirs(f'{output_dir}/working/', exist_ok=True)
    except OSError as exc:
        LOG.warning("Failed to create working directory for %s: %s", output_dir, exc)
        raise

    shutil.copyfile(flux_file, casa_tools.utils.resolve(f'{output_dir}/working/flux.csv'))
    shutil.copyfile(antennapos_file, casa_tools.utils.resolve(f'{output_dir}/working/antennapos.csv'))


class PipelineTester:
    """Pipeline Testing Framework.

    This module provides the `PipelineTester` base class and associated pytest test functions
    for automated testing of the NRAO pipeline.
    """
    regex_casa_pattern = re.compile(r'.*casa-([\d.]+(?:-\d+)?)')
    regex_pipeline_pattern = re.compile(r'.*pipeline-([\d.]+(?:\.\d+)*\d)(?=\b|[-_]|$)')

    def __init__(
            self,
            visname: list[str],
            *,
            mode: Literal['regression', 'component'] = 'regression',
            ppr: str | None = None,
            recipe: str | None = None,
            tasks: list[tuple[str, dict[str, Any]] | None] | None = None,
            input_dir: str | None = None,
            output_dir: str | None = None,
            expectedoutput_file: str | None = None,
            expectedoutput_dir: str | None = None,
            use_json: bool = True,
            ):
        """Initializes a PipelineTester instance.

        Args:
            visname: List of MeasurementSets used for testing.
            mode: Signifies testing workflow to follow. Options are 'regression' and 'component'. Default is 'regression'.
            ppr: Path to the PPR file, only used in regression tests. Takes precedence over `recipe` if both are provided.
            recipe: Path to the recipe XML file.
            tasks: List of tuples with pipeline stage strings first and optional parameters second. Only used in
                component tests.
            input_dir: Path to the directory containing input files.
            output_dir: Path to the output directory. If `None`, it is derived from the current pytest test name or `visname`.
            expectedoutput_file: Path to a file defining the expected test output. Overrides `expectedoutput_dir` if set.
            expectedoutput_dir: Path to a directory containing expected output files. Ignored if `expectedoutput_file` is set.
            use_json: If True, compare against the pipeline stats json reference file instead of *.results.txt

        Raises:
            ValueError: For `mode='regression'`, if neither `recipe` nor `ppr` is provided.
                        For `mode='component'`, if `tasks` is not provided.
        """
        self.visname = visname
        self.mode = mode
        if self.mode == 'regression':
            if not recipe and not ppr:
                raise ValueError("At least one of recipe or ppr must be provided.")
        elif self.mode == 'component':
            if not tasks:
                raise ValueError("A list of tasks must be provided.")
        self.ppr = ppr
        self.recipe = recipe
        self.tasks = tasks
        self.input_dir = input_dir
        self.output_dir = output_dir
        self.use_json = use_json
        self.expectedoutput_file = expectedoutput_file
        if output_dir:
            self.output_dir = output_dir
        elif test_output_dir := _current_test_output_dir():
            self.output_dir = test_output_dir
        else:
            self.output_dir = f'{self.visname[0]}_test_output'
        
        # For JSON comparison, use expectedoutput_file to determine which directory to search
        # JSON reference data is named after the test so reference data for mutliple tests 
        # can be in one directory.
        # TODO: ideally, hardcoded expectedouput files will be removed eventually
        if use_json and expectedoutput_file and not expectedoutput_file.endswith('.json'):
            expectedoutput_dir = os.path.dirname(expectedoutput_file)
            expectedoutput_file = None
            self.expectedoutput_file = None
        if expectedoutput_file:
            self.expectedoutput_file = casa_tools.utils.resolve(expectedoutput_file)
        else:
            self.expectedoutput_dir = expectedoutput_dir
            # Find the reference file in expectedoutput_dir that matches the current CASA version and use that.
            if expectedoutput_dir:
                if use_json:
                    reference_data_files = glob.glob(
                        f'{casa_tools.utils.resolve(expectedoutput_dir)}/{pipeline_stats_reference_prefix(self.output_dir)}*.json')
                else:
                    reference_data_files = glob.glob(f'{casa_tools.utils.resolve(expectedoutput_dir)}/*.results.txt')
                if reference_data_files:
                    self.expectedoutput_file = self._pick_results_file(reference_data_files=reference_data_files)
                    if self.expectedoutput_file:
                        LOG.info("Using %s for the reference value file.", self.expectedoutput_file)
                    else:
                        LOG.warning(
                            "None of the reference files in %s match the current CASA/Pipeline version. This test will fail.",
                            reference_data_files
                        )
                else:
                    LOG.warning("No reference files found in %s. This test will fail.", expectedoutput_dir)

        self.testinput = [f'{input_dir}/{vis}' for vis in self.visname]
        self.current_path = os.getcwd()

        if hasattr(pytest, 'pytestconfig'):
            self.remove_workdir = pytest.pytestconfig.getoption('--remove-workdir')
            self.compare_only = pytest.pytestconfig.getoption('--compare-only')
        else:
            self.remove_workdir = False
            self.compare_only = False

        if not self.compare_only:
            self.__initialize_working_folder()

    def __initialize_working_folder(self) -> None:
        """Initialize a root folder for task execution."""
        if os.path.isdir(self.output_dir):
            shutil.rmtree(self.output_dir)
        os.mkdir(self.output_dir)

    def _pick_results_file(self, reference_data_files: list[str]) -> str | None:
        """Picks results file based on the active CASA version from the given list of file_names

        Args:
            reference_data_files: results filenames to analyze for usage
        Returns:
            results filename determined to be most relevant for comparison
        """
        reference_dict = {}

        for file_name in reference_data_files:
            casa_match = self.regex_casa_pattern.match(file_name)
            pipeline_match = self.regex_pipeline_pattern.match(file_name)

            if casa_match and pipeline_match:
                try:
                    # remove '-' from version number in the CASA version for proper comparison
                    casa_version = casa_match.group(1).replace("-", ".")
                    reference_dict[file_name] = {
                        "CASA version": packaging.version.parse(casa_version),
                        "Pipeline version": packaging.version.parse(pipeline_match.group(1))
                        }
                except Exception as e:
                    LOG.warning("Error parsing version from reference file '%s': %s. Skipping.", file_name, e)
            else:
                # Determine which one(s) failed to match
                missing_parts = []
                if not casa_match:
                    missing_parts.append("CASA version")
                if not pipeline_match:
                    missing_parts.append("Pipeline version")

                LOG.warning("Couldn't determine %s from reference file '%s'. Skipping.", " or ".join(missing_parts), file_name)

        return self._results_file_heuristics(reference_dict=reference_dict)

    def _results_file_heuristics(self, reference_dict: dict[str, dict[str, Version]]) -> str | None:
        """Analyze the relevant results files and pick the one that matches the closest to the current running versions

        Current heuristics will reject any file with CASA or Pipeline versions that exceed the current running versions

        Args:
            reference_dict: filenames as keys and dictionaries as values containing CASA and Pipeline versions 
                extracted from the filenames
        Returns:
            best_match: results filename determined to be most relevant for comparison
        """
        current_versions = {}
        current_versions["CASA version"] = packaging.version.parse(environment.casa_version_string)
        pipeline_revision_pattern = re.compile(r'([\d.]+)')
        current_versions["Pipeline version"] = packaging.version.parse(
            pipeline_revision_pattern.match(environment.pipeline_revision).group(1)
            )

        best_match = None
        best_versions = None

        for filename, versions in reference_dict.items():
            # Filter out files that exceed any of the current software versions
            if any(version > current_versions[software]
                   for software, version in versions.items()):
                continue  # Skip this file

            if best_match is None:
                best_match = filename
                best_versions = versions
                continue

            # Compare against the current best, determining if it is a better match
            better_match = False
            for software in current_versions:
                version = versions[software]
                best_version = best_versions[software]
                running_version = current_versions[software]

                # Prefer a file with a version closer to, but not exceeding, the running version
                if version > best_version and version <= running_version:
                    better_match = True
                elif version < best_version:  # If it's worse for any software, reject it
                    better_match = False
                    break

            if better_match:
                best_match = filename
                best_versions = versions

        return best_match

    def __sanitize_results_string(self, instring: str) -> tuple[str, str, float | None]:
        """Sanitize to get numeric values, remove newline chars and change to float.

        instring format: "[quantity_name]=[quantity value]:::tolerance"
        Example:
        s2.hifv_statwt.13A-537.sb24066356.eb24324502.56514.05971091435.mean=1.6493377758284253:::0.000001

        Args:
            instring: input string
        Returns:
            tuple(key, value, optional tolerance)
        """
        # Get string with the quantity name and value (everything but the tolerance)
        # example: s2.hifv_statwt.13A-537.sb24066356.eb24324502.56514.05971091435.mean=1.6493377758284253
        keyval = instring.split(':::')[0]

        # Get just the quantity name
        # example: s2.hifv_statwt.13A-537.sb24066356.eb24324502.56514.05971091435.mean
        keystring = keyval.split('=')[0]

        # Try to convert the value in string to int, float, Boolean, or None
        try:
            value = ast.literal_eval(keyval.split("=")[-1])
        except ValueError:
            value = keyval.split("=")[-1]
        if not isinstance(value, (float, int, bool, type(None))):
            value = keyval.split("=")[-1]
            raise ValueError(
                f"For key '{keystring}', value '{value}' of type {type(value).__name__} "
                "cannot be converted to int/float/boolean/None.")

        try:
            tolerance = float(instring.split(':::')[-1].replace('\n', ''))
        except ValueError:
            tolerance = None

        return keystring, value, tolerance

    def run(
            self,
            *,
            telescope: Literal['alma', 'vla'] = 'alma',
            default_relative_tolerance: float = 1e-7,
            omp_num_threads: int | None = None,
            use_json: bool | None = None,
            regenerate_stats_file: bool = False,
            ) -> None:
        """
        Run test with recipereducer and compared to expected results.

        The inputs and expected output are usually found in the pipeline data repository.

        Args:
            telescope: Name of the telescope used to take the data. Options are 'alma' or 'vla'. Defaults to 'alma'.
            default_relative_tolerance: Default relative tolerance of output value.
            omp_num_threads: Specify the number of OpenMP threads used for this regression test instance, regardless of
                             the default value of the current CASA session. An explicit setting could mitigate potential small
                             numerical difference from threading-sensitive CASA tasks (e.g. setjy/tclean, which relies
                             on the FFTW library).
            use_json: Compare pipeline stats json files instead of *.results.txt files. Defaults to the value given
                      when the PipelineTester was created.
            regenerate_stats_file: Write a new pipeline stats file from the context even if one already exists in
                                   the working directory. Only used when comparing json files.

        NOTE: Because a PL execution depends on global CASA states, only one test can run under
        a CASA process at the same. Therefore a parallelization based on process-forking might not work
        properly (e.g., xdist: --forked).  However, it's okay to group tests under several independent
        subprocesses (e.g., xdist: -n 4)

        """
        # Run the Pipeline using cal+imag ALMA IF recipe
        # set datapath in ~/.casa/config.py, e.g. datapath = ['/users/jmasters/pl-testdata.git']
        input_vis = [casa_tools.utils.resolve(testinput) for testinput in self.testinput]

        # Compare in the same format as the reference file chosen in __init__ unless overridden
        if use_json is None:
            use_json = self.use_json

        if not self.compare_only and omp_num_threads is not None:
            # optionally set OpenMP nthreads to a specified value.
            # casa_tools.casalog.ompGetNumThreads() and utils.get_casa_session_details()['omp_num_threads'] are equivalent.
            default_nthreads = utils.get_casa_session_details()['omp_num_threads']
            casa_tools.casalog.ompSetNumThreads(omp_num_threads)

        try:
            with utils.work_directory(self.output_dir, create=True, subdir=True, reraise_on_error=True):
                if not self.compare_only:
                    # run the pipeline for new results
                    if self.mode == 'regression':
                        if self.ppr:
                            self.__run_ppr(input_vis, telescope)
                        else:
                            LOG.warning("Running without Pipeline Processing Request (PPR). Using recipereducer instead.")
                            recipereducer.reduce(vis=input_vis, procedure=self.recipe)
                    elif self.mode == 'component':
                        recipereducer.run_named_tasks(self.tasks)

                # Load the pipeline context once so that both the sanity checks and
                # results extraction share the same in-memory object.  Loading it
                # twice would fire two ContextResumedEvents, creating two extra
                # TaskTimeTracker instances whose pubsub subscriptions would never
                # be cleaned up (see PIPE-3061).
                context = launcher.Pipeline(context='last').context

                try:
                    # Do sanity checks
                    self.__do_sanity_checks(context)

                    # new results file path
                    results_suffix = 'pipeline_stats.json' if use_json else 'results.txt'
                    if self.mode == 'component':
                        new_file = f'{self.output_dir}.NEW.{results_suffix}'
                    else:
                        new_file = f'{self.visname[0]}.NEW.{results_suffix}'

                    if use_json:
                        # Find (or generate) the pipeline stats file before copying the reference file
                        # into the working directory, so the glob cannot pick up the reference file.
                        new_file = self.__get_pipeline_stats_file(context, new_file, regenerate_stats_file)
                    else:
                        # Get new results
                        new_results = self.__get_results_of_from_current_context(context)

                    # Copy the reference results file to current working directory for record
                    if self.expectedoutput_file and os.path.exists(self.expectedoutput_file):
                        shutil.copyfile(self.expectedoutput_file, os.path.basename(self.expectedoutput_file))
                finally:
                    # Release context before _cleanup()'s gc.collect() so the cyclic
                    # Context → ResultsProxy → Context chain is actually collectable.
                    # Without this, gc.collect() fires while 'context' is still a live
                    # local variable and cannot free the cycle (PIPE-3061).
                    del context

                if not use_json:
                    # Store new results in a file
                    self.__save_new_results_to_txt(new_file, new_results)

                # Compare new results with expected results
                self.__compare_results(new_file, default_relative_tolerance, use_json=use_json)

        finally:
            # clean up if requested
            self._cleanup()

        # restore the OpenMP nthreads to the value saved before the Pipeline reducer call.
        if not self.compare_only and omp_num_threads is not None:
            casa_tools.casalog.ompSetNumThreads(default_nthreads)

    def __compare_results(self, new_file: str, relative_tolerance: float, use_json: bool = True) -> None:
        """
        Compare results between new one loaded from file and old one.

        Args:
            new_file : file path of new results
            relative_tolerance : relative tolerance of output value
        """
        if not use_json:
            self.__compare_reference_txt(new_file, relative_tolerance)
        else:
            self.__compare_reference_json(new_file, relative_tolerance)

    def __compare_reference_txt(self, new_file: str, relative_tolerance: float) -> None:
        with open(self.expectedoutput_file) as expected_fd, open(new_file) as new_fd:
            expected_results = expected_fd.readlines()
            new_results = new_fd.readlines()
            errors = []
            worst_diff = (0, 0)
            worst_percent_diff = (0, 0)
            for old, new in zip(expected_results, new_results):
                try:
                    oldkey, oldval, tol = self.__sanitize_results_string(old)
                    newkey, newval, _ = self.__sanitize_results_string(new)
                except ValueError as e:
                    errorstr = "The results: {0} could not be parsed. Error: {1}".format(new, str(e))
                    errors.append(errorstr)
                    continue

                assert oldkey == newkey, f"Expected key {oldkey} does not match new key {newkey}."
                tolerance = tol if tol else relative_tolerance
                if newval is not None:
                    LOG.info('Comparing %s to %s with a rel. tolerance of %s', oldval, newval, tolerance)
                    if oldval != pytest.approx(newval, rel=tolerance):
                        diff = oldval-newval
                        percent_diff = (oldval-newval)/oldval * 100 if oldval != 0 else 100
                        if abs(diff) > abs(worst_diff[0]):
                            worst_diff = diff, oldkey
                        if abs(percent_diff) > abs(worst_percent_diff[0]):
                            worst_percent_diff = percent_diff, oldkey
                        errorstr = f"{oldkey}\n\tvalues differ by > a relative difference of {tolerance}\n\texpected: {oldval}\n\tnew:      {newval}\n\tdiff: {diff}\n\tpercent_diff: {percent_diff}%"
                        errors.append(errorstr)
                elif oldval is not None:
                    # If only the new value is None, fail
                    errorstr = f"{oldkey}\n\tvalue is None\n\texpected: {oldval}\n\tnew:      {newval}"
                    errors.append(errorstr)
                else:
                    # If old and new values are both None, this is expected, so pass
                    LOG.info('Comparing %s and %s... both values are None.', oldval, newval)

            [LOG.warning(x) for x in errors]
            n_errors = len(errors)
            if n_errors > 0:
                summary_str = f"Worst absolute diff, {worst_diff[1]}: {worst_diff[0]}\nWorst percentage diff, {worst_percent_diff[1]}: {worst_percent_diff[0]}%"
                errors.append(summary_str)
                pytest.fail("Failed to match {0} result value{1} within tolerance{1} :\n{2}".format(
                    n_errors, '' if n_errors == 1 else 's', '\n'.join(errors)), pytrace=True)

    def __compare_reference_json(self, new_file, relative_tolerance=1e-6):
        # Compare two pipeline stats json files.
        if not self.expectedoutput_file:
            pytest.fail(f"No pipeline stats reference file found; new results were written to {os.path.abspath(new_file)}",
                        pytrace=False)

        def _is_numeric(value):
            return isinstance(value, numbers.Number)

        def _should_skip(path):
            # Run-dependent values: skip wherever they appear in the file.
            skip_keys = {"stats_file_creation_date", "stage_duration", "total_time", "pipeline_version", "casa_version"}
            return bool(path) and path[-1] in skip_keys

        def _compare_values(ref_val, cur_val, path, errors):
            if _should_skip(path):
                return

            if _is_numeric(ref_val) and _is_numeric(cur_val):
                # abs_tol matches the pytest.approx default used by the .txt comparison
                if not math.isclose(ref_val, cur_val, rel_tol=relative_tolerance, abs_tol=1e-12):
                    errors.append(
                        f"Value mismatch at {'.'.join(path)}: values differ by > a relative difference of "
                        f"{relative_tolerance}\n\texpected: {ref_val}, new: {cur_val}"
                    )
                return

            if isinstance(ref_val, dict) and isinstance(cur_val, dict):
                _compare_dicts(ref_val, cur_val, path, errors)
                return

            if isinstance(ref_val, list) and isinstance(cur_val, list):
                if path and path[-1] == 'qa_scores':
                    _compare_qa_scores(ref_val, cur_val, path, errors)
                    return
                if len(ref_val) != len(cur_val):
                    errors.append(
                        f"List length mismatch at {'.'.join(path)}: expected {len(ref_val)}, got {len(cur_val)}"
                    )
                    return
                for idx, (ref_item, cur_item) in enumerate(zip(ref_val, cur_val)):
                    _compare_values(ref_item, cur_item, path + [str(idx)], errors)
                return

            if ref_val != cur_val:
                errors.append(
                    f"Value mismatch at {'.'.join(path)}: expected {ref_val}, got {cur_val}"
                )

        def _compare_dicts(ref_dict, cur_dict, path, errors):
            ref_keys = set(ref_dict.keys())
            cur_keys = set(cur_dict.keys())

            missing_keys = ref_keys - cur_keys
            extra_keys = cur_keys - ref_keys

            for key in sorted(missing_keys):
                if not _should_skip(path + [key]):
                    errors.append(f"Missing key at {'.'.join(path + [key])}")

            for key in sorted(extra_keys):
                if not _should_skip(path + [key]):
                    errors.append(f"Unexpected key at {'.'.join(path + [key])}")

            for key in sorted(ref_keys & cur_keys):
                _compare_values(ref_dict[key], cur_dict[key], path + [key], errors)

        def _qa_key(qa_entry):
            return json.dumps([qa_entry.get(field) for field in pipeline_statistics.QA_KEY_FIELDS])

        def _qa_value_key(qa_entry):
            return json.dumps([qa_entry.get('score'), qa_entry.get('metric')])

        def _compare_qa_scores(ref_scores, cur_scores, path, errors):
            # Match QA scores by their QA_KEY_FIELDS instead of their position in the list.
            ref_groups = collections.defaultdict(list)
            cur_groups = collections.defaultdict(list)
            for entry in ref_scores:
                ref_groups[_qa_key(entry)].append(entry)
            for entry in cur_scores:
                cur_groups[_qa_key(entry)].append(entry)

            location = '.'.join(path)
            for qa_key in sorted(ref_groups.keys() | cur_groups.keys()):
                # Scores with the same key can only be paired in order, so sort them by value
                ref_group = sorted(ref_groups[qa_key], key=_qa_value_key)
                cur_group = sorted(cur_groups[qa_key], key=_qa_value_key)
                if len(ref_group) > 1 or len(cur_group) > 1:
                    LOG.warning("Ambiguous QA scores at %s: %d reference and %d new scores share the key %s",
                                location, len(ref_group), len(cur_group), qa_key)

                for ref_entry, cur_entry in zip(ref_group, cur_group):
                    _compare_values(ref_entry, cur_entry, path + [qa_key], errors)
                for _ in ref_group[len(cur_group):]:
                    errors.append(f"Missing QA score at {location}: {qa_key}")
                for _ in cur_group[len(ref_group):]:
                    errors.append(f"Unexpected QA score at {location}: {qa_key}")

        with open(self.expectedoutput_file, 'r') as reference_json, open(new_file, 'r') as current_json:
            reference_dict = json.load(reference_json)
            current_dict = json.load(current_json)

        errors = []
        _compare_dicts(reference_dict, current_dict, [], errors)

        if errors:
            for err in errors:
                LOG.error(err)
            pytest.fail(
                "JSON regression comparison failed:\n{}".format("\n".join(errors)),
                pytrace=True,
            )

    def __get_pipeline_stats_file(self, context: Context, new_file: str, regenerate: bool = False) -> str:
        """
        Get the path to the pipeline stats file, generating one from the context if none was exported.

        Args:
            context: the already-loaded pipeline context
            new_file: path to write a new pipeline stats file to
            regenerate: if True, generate a new pipeline stats file even if one already exists in the working directory

        Returns:
            path to the pipeline stats file
        """
        # glob to find the pipeline stats file which has the form pipeline_stats_*.json
        pipeline_stats_files = glob.glob('pipeline_stats_*.json')
        if pipeline_stats_files and not regenerate:
            pipeline_stats_file = pipeline_stats_files[0]
        else:
            pipeline_stats_file = pipeline_statistics.write_stats_file(context, new_file)
        LOG.info("Using %s for the current results json file", pipeline_stats_file)
        return pipeline_stats_file

    def __save_new_results_to_txt(self, new_file: str, new_results: list[str]) -> None:
        """
        Compare results between new one and old one, both results are loaded from specified files.

        Args:
            new_file : file path of new results to save
            new_results : a list of new results
        """
        with open(new_file, 'w') as fd:
            fd.writelines([str(x) + '\n' for x in new_results])

    def __get_results_of_from_current_context(self, context: Context) -> list[str]:
        """
        Get results of current execution from context.

        Args:
            context: Pipeline context object from the current run.

        Returns: a list of new results
        """
        new_results = sorted(regression.extract_regression_results(context))
        return new_results

    def __do_sanity_checks(self, context: Context):
        """
        Do the following sanity-checks on the pipeline run

        1. rawdata, working, products directories are present
        2. Non-existence of errorexit-*.txt in working directory
        3. *pipeline_manifest.xml is present under the products directory (regression mode only)
        4. No weblog rendering failures

        Args:
            context: Pipeline context object from the current run.
        """

        # 1. rawdata, working, products directories are present
        # The rawdata directory is only present for PPR runs
        missing_directories = regression.missing_directories(context, include_rawdata=self.ppr)
        if len(missing_directories) > 0:
            msg = f"The following directories are missing from the pipeline run: {', '.join(missing_directories)}"
            LOG.warning(msg)
            pytest.fail(msg)

        # 2. Non-existence of errorexit-*.txt in working directory
        if regression.errorexit_present(context):
            msg = "errorexit-*.txt is present in working directory"
            LOG.warning(msg)
            pytest.fail(msg)

        # 3. *pipeline_manifest.xml is present under the products directory; regression mode only
        if self.mode == 'regression':
            if not regression.manifest_present(context):
                msg = "pipeline_manifest.xml is not present under the products directory"
                LOG.warning(msg)
                pytest.fail(msg)

        # 4. Check for weblog rendering failures
        failed_stages = regression.weblog_rendering_failures(context)
        if failed_stages:
            stage_list = ', '.join(str(stage) for stage in failed_stages)
            msg = f"Weblog rendering failed for stage(s): {stage_list}"
            LOG.warning(msg)
            pytest.fail(msg)

    def __run_ppr(self, input_vis: list[str], telescope: str) -> None:
        """Execute the recipe defined by PPR.

        Args:
            input_vis : relative path of MSes (`input_dir`+`visname`)
            telescope : string 'alma' or 'vla'

        NOTE: this private method is expected be called under "working/"
        """

        # executeppr expects the rawdata in ../rawdata
        for vis in input_vis:
            os.symlink(vis, f'../rawdata/{os.path.basename(vis)}')

        # save a copy of PPR in the directory one level above "working/".
        ppr_path = casa_tools.utils.resolve(self.ppr)
        ppr_local = f'../{os.path.basename(ppr_path)}'
        shutil.copyfile(ppr_path, ppr_local)

        # PIPE-3292 / PIPE-2093: Ensure executeppr uses local test staging (../rawdata)
        # rather than attempting production path resolution via $SCIPIPE_ROOTDIR.
        old_rootdir = os.environ.pop('SCIPIPE_ROOTDIR', None)
        try:
            if telescope == 'alma':
                executeppr.executeppr(ppr_local, importonly=False)
            elif telescope == 'vla':
                executevlappr.executeppr(ppr_local, importonly=False)
            else:
                LOG.error("Telescope is not 'alma' or 'vla'. Can't run executeppr.")
        finally:
            if old_rootdir is not None:
                os.environ['SCIPIPE_ROOTDIR'] = old_rootdir

    def _cleanup(self):
        """Cleans up the working directory and releases the pipeline context from memory.

        Dropping the global pipeline reference and forcing a garbage-collection
        cycle allows Python to reclaim the large Context objects (measurement-set
        domain data, calibration state, staged results, etc.) that would otherwise
        linger in memory until the *next* test overwrites them — the primary cause
        of the steady memory growth observed when running many regression tests
        consecutively in one pytest session (PIPE-3061).
        """
        if not self.compare_only and self.remove_workdir and os.path.isdir(self.output_dir):
            try:
                shutil.rmtree(self.output_dir)
                LOG.info("Removing working directory %s as requested.", self.output_dir)
            except FileNotFoundError:
                LOG.debug("Working directory %s already removed before cleanup.", self.output_dir)
            except OSError as exc:
                LOG.warning("Failed to remove working directory %s: %s", self.output_dir, exc)

        # Release the global Pipeline reference held in h_cli.stack so that the
        # context from this test (which may be several GB) becomes unreachable and
        # can be reclaimed by the garbage collector below. A later test run will
        # add a new stack entry during its normal context setup path (typically via
        # _register_context()), so cleanup should not retain this test's context.
        h_cli.stack.pop(h_cli.PIPELINE_NAME, None)

        # Context objects form reference cycles (ResultsProxy._context → Context →
        # results list → ResultsProxy), so CPython's reference-counting alone cannot
        # free them.  An explicit gc.collect() here ensures they are collected
        # promptly between tests rather than accumulating across the session.
        gc.collect()
