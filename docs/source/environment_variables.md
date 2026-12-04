(environment_variables)=

# Environment Variables

This page catalogs the environment variables that affect pipeline runtime behavior, grouped by their stability and intended audience.

## Operational Interface (Semiformal API)

These variables are intended for observatory operations, automated runners, and users overriding external service endpoints or headless display behavior.

| Variable | Default | Accepted Values / Behavior | Touchpoint |
| :--- | :--- | :--- | :--- |
| `SCIPIPE_ROOTDIR` | Unset (falls back to `../working` and `../rawdata`) | Base directory path for PPR execution. Resolves working and rawdata directories to `$SCIPIPE_ROOTDIR/<relativePath>/working` and `$SCIPIPE_ROOTDIR/<relativePath>/rawdata`. | `pipeline/infrastructure/executeppr.py`, `pipeline/infrastructure/executevlappr.py` |
| `FLUX_SERVICE_URL` | `https://almascience.org/sc/flux` | Single URL string for the primary ALMA calibrator flux catalog. Invalid URLs fall back to the default. | `pipeline/hifa/tasks/importdata/dbfluxes.py` |
| `FLUX_SERVICE_URL_BACKUP` | `https://asa.alma.cl/sc/flux` | Single URL string for the backup ALMA calibrator flux catalog. Invalid URLs fall back to the default. | `pipeline/hifa/tasks/importdata/dbfluxes.py` |
| `JYPERKDB_URL` | Defined by `casatasks.getjyperkalma` | Primary ALMA Jy/K conversion database URL. Consumed downstream by `casatasks.getjyperkalma` (invoked by {func}`~pipeline.hsd.cli.hsd_k2jycal`); falls back to `backup_urls` (JAO, EA, NA, EU). | `pipeline/hsd/tasks/k2jycal/k2jycal.py` |
| `ANTPOS_SERVICE_URL` | Built-in `ANTPOS_SERVICE_URL` list | Comma-delimited, priority-ranked host URLs passed to `casatasks.getantposalma` (validated via `get_valid_url`). | `pipeline/hifa/tasks/antpos/almaantpos.py` |
| `ALLOW_GETANTPOSALMA_FAILURE` | `'false'` | Set to `'true'` (case-insensitive) to log a warning and continue without antenna position corrections when `getantposalma` raises `RuntimeError`, instead of raising `PipelineException`. | `pipeline/hifa/tasks/antpos/almaantpos.py` |
| `XVFB_RUN` | Unset | Set to `'1'` when running CASA under an external `xvfb-run` wrapper. The pipeline skips spawning its own nested `pyvirtualdisplay` Xvfb session (when `pipeconfig.xvfb` is enabled or inside a Dask worker). | `pipeline/__init__.py` |

## Execution Environment (Schedulers & Workers)

These variables are typically injected by HPC schedulers, Dask/MPI runtimes, or launch scripts to manage worker counts, logging, threading, and process isolation.

| Variable | Effect | Touchpoint |
| :--- | :--- | :--- |
| `SLURM_JOB_ID` | Disables ANSI colorized console stream logging when running inside a SLURM allocation. | `pipeline/infrastructure/logging.py` |
| `SLURM_NTASKS` | Overrides the default Dask worker count (`default_n_workers()`) when greater than `0`. | `pipeline/infrastructure/daskhelpers.py` |
| `PYTHON_CPU_COUNT` | Overrides the default Dask worker count (`default_n_workers()`) for HTCondor jobs when greater than `0`. | `pipeline/infrastructure/daskhelpers.py` |
| `SLURM_JOB_NAME` | Prepended to the Dask worker base name (`<SLURM_JOB_NAME>-<base_name>`). | `pipeline/infrastructure/daskhelpers.py` |
| `SLURM_JOB_PARTITION` | Fallback SLURM queue/partition if `jobqueue.slurm.queue` is not set in Dask config. | `pipeline/infrastructure/daskhelpers.py` |
| `DASK_WORKER_NAME`, `DASK_PARENT` | Internal worker markers checked by `is_dask_worker()` and `is_daskclient_allowed()` to block nested Dask client initialization and trigger headless Xvfb handling. | `pipeline/infrastructure/daskhelpers.py` |
| `PMIX*`, `PRTE*`, `OMPI*` | Stripped from Dask child process environments by `sanitized_env()` and `sanitize_env_for_children()` to prevent `MPI_Init` registration conflicts. | `pipeline/infrastructure/daskhelpers.py` |
| `OMP_NUM_THREADS`, `OPENBLAS_NUM_THREADS` | External OpenMP/OpenBLAS thread-count limits recommended when running CASA/MPI/Pixi sessions to avoid CPU oversubscription. | {doc}`devel/setup/conda_setup`, {doc}`devel/setup/pixi_tasks` |
| `PYTHONNOUSERSITE` | Set to `1` in launch wrappers to prevent user-site packages (`~/.local`) from shadowing the CASA/Conda/Pixi environment. | {doc}`devel/setup/conda_setup` |

## Debugging, Development & Legacy Overrides

These variables are intended for debugging, developer iteration, or temporary regression fallbacks. They are not part of the stable user-facing interface and may be removed without notice.

| Variable | Effect | Touchpoint |
| :--- | :--- | :--- |
| `WEBLOG_RERENDER_STAGES` | Comma-separated stage numbers (e.g. `"16"`) to force weblog HTML re-rendering for those stages even when output files already exist. | `pipeline/infrastructure/renderer/htmlrenderer.py` |
| `ENABLE_TIER0_PLOTMS` | Presence in `os.environ` enables Tier-0 parallel `plotms` execution on Dask/MPI (currently enabled by default via `mpihelpers.ENABLE_TIER0_PLOTMS = True`). | `pipeline/infrastructure/utils/framework.py` |
| `DISABLE_CASA_CALLIBRARY` | Any non-empty string disables CASA `callibrary` usage in `Applycal`, falling back to `jobs_without_calapply`. | `pipeline/h/tasks/applycal/applycal.py` |
| `PIPE2610_LEGACY_CONSOLIDATE` | Any non-empty string reverts `callibrary` consolidation to `_consolidate_calibrations_legacy`. | `pipeline/infrastructure/callibrary.py` |
| `SCIPIPE_HEURISTICS` | Repository root path used by task-scaffolding developer scripts (`new_pipeline_task.py`, `verify_new_pipeline_task.py`) and CLI examples. | `pipeline/infrastructure/new_pipeline_task/new_pipeline_task.py` |

## Extern & Inactive Notes

- **`CASAPATH`**, **`HOST`** (`pipeline/extern/findContinuum.py`): Used only for legacy CASA `< 6` version detection fallback and printing the hostname in memory-size log messages.
- **`SPOOLAREA`** (`pipeline/extern/tsys_contamination.py`): Used only in internal testing builds (`"testing" in VERSION`) when `make_tsyscontamination_html_log()` is enabled.
- **`config.py` / `config.yaml`**: `get_config()` in `pipeline/config.py` contains an inactive (`# not working yet`) environment-override block. Keys defined in `pipeline/config.yaml` cannot currently be overridden via environment variables.
