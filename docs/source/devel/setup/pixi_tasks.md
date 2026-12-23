# Pixi Workflow for Pipeline Development

[Pixi](https://prefix.dev/docs/pixi/overview) is a fast, cross-platform package manager built on top of the [Conda](https://docs.conda.io/en/latest/) ecosystem.
Pipeline development uses Pixi to manage reproducible environments for each CASA version and provide common developer workflows as standardized named tasks.

---

## Quick Start & Installation

Clone the repository:

```bash
git clone https://open-bitbucket.nrao.edu/scm/pipe/pipeline.git
cd pipeline/
```

Check out your branch:

```bash
git checkout -b PIPE-1234-my-feature   # new branch
# or
git checkout PIPE-1234-my-feature      # existing branch
```

Install pixi (one-time, no root required):

```bash
curl -fsSL https://pixi.sh/install.sh | PIXI_VERSION=v0.83.0 bash
```

Install the environment:

```bash
pixi install --locked # installs reviewed dependencies into .pixi/envs/
```

---

## Certificate Security

```{important}
To mitigate the [eMudhra/emSign incident](https://emudhra.we-have-a-problem.com/),
use Pixi >=0.82.1. The project manifest requires patched versions of Python,
pip, certifi, and the CA bundle. Also update host OS certificates and download
tools to patched versions.

For other Python environments, follow the secure upgrade steps in the
[Python advisory](https://discuss.python.org/t/information-for-python-users-regarding-emudhra-emsign-ca-certificate-security-incident/109576).
Please note that updating `certifi` alone does not update pip's bundled certificates.
```

---

## CASA Snapshots in GitHub CI

The reusable GitHub CI workflow installs the committed lockfile first. Its optional
`update_casa` boolean defaults to `false`. When enabled, it runs:

```bash
pixi update --environment <environment> casatools casatasks casashell casaplotms casampi
```

The unit-test workflow enables this step for development pushes and PRs. PRs
use the target branch to decide the mode. Pushes to `release/*`, PRs targeting
`release/*`, tags, and manual unit-test runs use the committed lockfile instead.
Documentation builds, including Read the Docs, also keep locked installs.
Existing push filters still apply; feature branches are tested through PRs.

Snapshot updates stay within the manifest constraints and affect only the CI
checkout. For example, `casashell ==6.7.4.*` stays within the 6.7.4 branch. To
adopt tested snapshots for a release, update and commit `pixi.lock` through a
reviewed change. Run the unit-test workflow manually on that revision for locked
validation before releasing; a development snapshot test may use different
versions from the committed lockfile.

---

## CASA Versions & Python Variants

Each [Pixi environment](https://pixi.prefix.dev/latest/workspace/environment/) pins a specific CASA release.  The `default` environment
tracks the latest supported CASA snapshot.

```{list-table}
:header-rows: 1
:widths: 42 18 40

* - Environment
  - CASA version
  - Python
* - `default` (alias: `casa674-py312`)
  - 6.7.4
  - 3.12
* - `casa676-py312`
  - 6.7.6
  - 3.12
* - `casa676-py313`
  - 6.7.6
  - 3.13 (linux-64 + osx-arm64)
* - `casa677-py312`
  - 6.7.7
  - 3.12
* - `casa677-py313`
  - 6.7.7
  - 3.13 (linux-64 + osx-arm64)
* - `docs`
  - 6.7.4
  - 3.12 (docs extras)
* - `pypi`
  - 6.7.6
  - 3.12 (public PyPI only)
```

Select a non-default environment with `--environment` / `-e`:

```bash
pixi run -e casa676-py312 test-unit
```

Use the `pypi` environment when `casa-pip.nrao.edu` is unreachable. It omits the
`nrao-index` feature and resolves all Python packages (including `casatools`,
`casatasks`, `casashell`, `casaplotms`, and `casampi`) strictly from public
PyPI:

```bash
pixi install -e pypi --locked
pixi run -e pypi test-unit
```

---

## Development & Testing Tasks

### Interactive Tools

#### `casa` — launch interactive CASA shell

Launches an interactive CASA shell (`casashell`) for data inspection,
testing, and development.

The session starts in the directory where `pixi run` is invoked (`$INIT_CWD`),
ensuring log files (`casa-*.log`) and temporary datasets remain in your current
working directory.

**Threading & Environment:**

- Dynamically clamps default OpenMP and OpenBLAS thread pools to $\min(\text{available\_cpus}, 4)$ using `nproc` (Linux), `sysctl` / `getconf` (macOS), or a fallback default of 4.
- Preserves explicit user environment variables (e.g. `OMP_NUM_THREADS=8`).
- Sets `OMP_PLACES=threads`, `OMP_PROC_BIND=false`, and `PYTHONNOUSERSITE=1`.

```bash
# Launch interactive shell in current directory (defaults to min(cpus, 4) threads)
pixi run casa

# Launch with explicit thread override
OMP_NUM_THREADS=8 OPENBLAS_NUM_THREADS=8 pixi run casa

# With a specific CASA version
pixi run -e casa677-py312 casa
```

#### `update-data` — update CASA runtime data

Update CASA runtime data (measures tables and casarundata) to the latest version.
Combines three operations: `--update-all`, `--summary`, and `--current-data`.

```bash
pixi run update-data
```

#### `bundle-assets` — bundle and minify weblog static assets

Bundles and minifies weblog static CSS and JavaScript assets using `scripts/bundle_assets.py`.

```bash
pixi run bundle-assets
```

#### `casampi` — launch CASA with MPI support

Launches CASA in MPI mode with safety flags for parallel processing.
Default: 4 processes. Override with environment variable `CASA_NPROCS`.

The MPI launcher and all worker ranks execute directly in the directory where
`pixi run` is invoked (`$INIT_CWD`) via `-wdir "${INIT_CWD:-.}"`.

**Configuration:**

- Disables InfiniBand (`--mca btl ^openib`)
- Binds to all available threads (`--bind-to none`)
- Sets thread affinity and suppresses pmix warnings
- Sets rank working directory: `-wdir "${INIT_CWD:-.}"`
- Environment: `OMP_NUM_THREADS=1`, `OPENBLAS_NUM_THREADS=1` (prevents oversubscription)

```bash
# Launch with default 4 processes in current directory
pixi run casampi

# Override process count
CASA_NPROCS=8 pixi run casampi

# Use with a specific CASA version
CASA_NPROCS=8 pixi run -e casa677-py312 casampi
```

### Testing & Quality Assurance

#### `test-unit` — unit tests with coverage

Runs all unit tests (any `*_test.py` file under `pipeline/`) using
`pytest-xdist` with `-n logical` to parallelize across available CPUs.
`--max-worker-restart=1` limits retries of crashed xdist workers.
Coverage is accumulated with `--cov-append` and written to `htmlcov/` and
`coverage.xml` **in the directory where `pixi run` is invoked** (`$INIT_CWD`).

```bash
# from a scratch directory so CASA logs and coverage land there
cd /my/workdir
pixi run test-unit
```

:::{tip}
**Test data setup** — unit and regression tests that require data files depend on the [`pipeline-testdata`](https://open-bitbucket.nrao.edu/projects/PIPE/repos/pipeline-testdata/browse) Git LFS repository and a `~/.casa/config.py` entry pointing to it:

1. Install Git LFS and clone the repository:

   ```bash
   git lfs install
   git clone https://open-bitbucket.nrao.edu/scm/pipe/pipeline-testdata.git /path/to/pipeline-testdata
   ```

   On Linux, increase the credential cache timeout to avoid repeated password prompts during LFS downloads:

   ```bash
   git config --global credential.helper 'cache --timeout=3600'
   ```

2. Add the following to `~/.casa/config.py` (create the file if it does not exist):

   ```python
   datapath = ["/path/to/pipeline-testdata"]
   ```

   Tests use `casatools.ctsys.resolve()` to locate data files, which searches all paths in `datapath`.
:::

#### `test-regression` — fast regression suite (xdist, no MPI)

Runs the full `tests/regression/fast/` suite in a plain Python session
(not `mpicasa`) using `pytest-xdist -n 12 --dist worksteal` with 12 parallel
workers.  Tests marked `mpi` are excluded.

Output (CASA logs, pipeline working dirs, coverage) lands in the directory
where `pixi run` is invoked (`$INIT_CWD`).

```bash
cd /my/workdir
pixi run test-regression
```

To invoke from outside the source tree:

```bash
cd /my/workdir
pixi run --manifest-path /path/to/pipeline/pyproject.toml test-regression
```

#### `test-pltest1` — single quick ALMA-IF regression test

Runs one small ALMA 7m regression test
(`test_uid___A002_Xc46ab2_X15ae_repSPW_spw16_17_small__PPR__regression`)
inside `casashell`.  Useful for a fast smoke-test of the ALMA-IF code path.

Output lands in `$INIT_CWD` — the directory where `pixi run` is invoked.

```bash
cd /my/workdir
pixi run test-pltest1

# or from anywhere, pointing at the manifest
cd /my/workdir
pixi run --manifest-path /path/to/pipeline/pyproject.toml test-pltest1
```

### Documentation Building

#### `build-docs` — build HTML documentation (full clean rebuild)

Builds the Sphinx documentation into `docs/_build/html/`.

```bash
pixi run build-docs

# Use the docs environment (Python 3.12 + docs extras)
pixi run -e docs build-docs
```

#### `build-docs-fast` — incremental HTML documentation build

Reuses cached doctrees and autosummary stubs.  Much faster during active
documentation development; use `build-docs` for a clean final build.

```bash
pixi run build-docs-fast
```

#### `build-pdfs` — build all PDF (LaTeX) documentation

```bash
pixi run build-pdfs
```

#### `build-pdf-taskdocs` — build Task Reference Manual PDF

```bash
pixi run build-pdf-taskdocs
```

#### `build-pdf-userguide` — build User's Guide PDF

```bash
pixi run build-pdf-userguide
```

#### `update-references` — update BibTeX references from NASA SciX (ADS)

Updates BibTeX literature citations in the documentation from the NASA SciX
(formerly NASA/ADS) public library using `scripts/update_references.py`.

```bash
pixi run update-references
```

---

## Environment & Workflow Configuration

### Managing Task Output & Working Directories

All interactive, testing, and execution tasks (`casa`, `casampi`, `test-unit`, `test-regression`, `test-pltest1`) start with
`cd $INIT_CWD`, where `$INIT_CWD` is the directory from which `pixi run` was
invoked (with OpenMPI worker ranks directed via `-wdir "${INIT_CWD:-.}"`). This means CASA log files (`casa-*.log`), pipeline output
directories, and coverage artifacts land in your working directory — not in
the source tree.

```
/my/workdir/            ← invoke pixi run from here
  casa-*.log            ← CASA log output
  uid___…_test_output/  ← pipeline working directories
  htmlcov/              ← coverage HTML report
  coverage.xml          ← coverage XML report

pipeline/               ← source tree (pyproject.toml here); stays clean
```

Example workflow:

```bash
mkdir -p /zfs/scratch/PIPE-3061
cd /zfs/scratch/PIPE-3061
pixi run --manifest-path /path/to/pipeline/pyproject.toml test-pltest1
```

> **Note:** pixi's task shell (`deno_task_shell`) is not bash.
> The `$INIT_CWD` variable is set by pixi to the shell's cwd at invocation time.
> `$PIXI_PROJECT_ROOT` always points to the directory containing `pyproject.toml`.

### Testing Across CASA Versions

```bash
# Smoke-test with CASA 6.7.4
pixi run -e casa674-py312 test-pltest1

# Full regression with CASA 6.7.6 / Python 3.12
pixi run -e casa676-py312 test-regression
```

### Interactive Environment Access

Drop into an interactive shell with the environment activated:

```bash
pixi shell                  # default environment
pixi shell -e casa676-py312 # specific environment
```

---

## Advanced: Conda ↔ Pixi Migration

If you have an existing `environment.yml` (conda) and want to migrate its
packages into `pyproject.toml`, use `pixi`'s built-in import command:

```bash
pixi init --import environment.yml
```

This creates a new standalone `pixi.toml` in the current directory with
conda packages mapped to `[dependencies]` and pip packages mapped to
`[pypi-dependencies]`.  To use `pyproject.toml` instead, copy the generated
sections into `[tool.pixi.dependencies]` and `[tool.pixi.pypi-dependencies]`
respectively.

For manual migration or to inspect what pixi would generate, export a solved
conda environment first:

```bash
# Export the currently active conda env to a YAML file
conda env export --no-builds > environment_export.yml

# Or export only explicitly installed packages (cleaner)
conda env export --from-history > environment_export.yml
```

Then map the sections manually into `pyproject.toml`:

```{list-table}
:header-rows: 1
:widths: 45 55

* - `environment.yml` section
  - `pyproject.toml` section
* - `dependencies:` (conda packages)
  - `[tool.pixi.dependencies]`
* - `pip:` block under `dependencies:`
  - `[tool.pixi.pypi-dependencies]`
* - `channels:`
  - `[tool.pixi.workspace]` → `channels = [...]`
* - `name:`
  - becomes the pixi environment name under `[tool.pixi.environments]`
```

Example `environment.yml` fragment and its pixi equivalent:

```yaml
# environment.yml
channels:
  - conda-forge
dependencies:
  - python=3.12
  - openmpi-mpicxx>=5.0
  - pip:
    - casatasks>=6.7.4.2
```

```toml
# pyproject.toml
[tool.pixi.workspace]
channels = ["conda-forge"]

[tool.pixi.dependencies]
python = "3.12.*"
openmpi-mpicxx = ">=5.0"

[tool.pixi.pypi-dependencies]
casatasks = { version = ">=6.7.4.2", index = "https://casa-pip.nrao.edu/repository/pypi-group/simple" }
```

> **Tip:** Pixi version constraints use `">=x.y"` (string) rather than conda's
> bare `>=x.y`.  Also use `"x.y.*"` instead of `=x.y` for minor-version pins.

### Exporting a pixi environment to `environment.yml`

To share or reproduce a pixi environment via conda, export it with:

```bash
# Export default environment (reads from pixi.lock)
pixi project export conda-environment > environment_casa674_py312.yml

# Export a specific environment
pixi project export conda-environment -e casa677-py312 > environment_casa677_py312.yml

# From outside the source tree
pixi project export conda-environment \
  --manifest-path /path/to/pipeline/pyproject.toml \
  -e casa677-py312
```

> **Note:** The exported YAML contains pinned conda-managed packages from
> `pixi.lock`.  PyPI-only dependencies (e.g. `casatasks`, `pipeline` itself)
> appear under a `pip:` block if pixi includes them, but some may be omitted —
> verify the output before using it as a standalone conda spec.

#### Private index URLs are not exported

`pixi project export conda-environment` drops the `index =` URLs from
`[tool.pixi.pypi-dependencies]`, so packages sourced from the NRAO CASA pip
index will be listed without their index URL.  A subsequent
`conda env create -f ...` will fail because pip cannot find `casatasks`,
`casashell`, etc. on PyPI.

**Workaround** — insert `--extra-index-url` as the first entry under `pip:`
after exporting:

```bash
pixi project export conda-environment -e casa674-py312 \
  | sed 's|^- pip:$|- pip:\n  - --extra-index-url https://casa-pip.nrao.edu/repository/pypi-group/simple|' \
  > environment_casa674_py312.yml
```

Or add it manually to the exported file:

```yaml
- pip:
  - --extra-index-url https://casa-pip.nrao.edu/repository/pypi-group/simple
  - casashell==6.7.4.*
  - casatasks>=6.7.4.2
  - ...
```

This is an upstream pixi limitation — there is no flag to include index URLs
in the export.

---

## Quick Reference: Common Tasks

```{list-table}
:header-rows: 1
:widths: 25 40 35

* - Task
  - Command
  - Output cwd
* - Launch CASA shell
  - `pixi run casa`
  - `$INIT_CWD` (invocation dir)
* - Update CASA data
  - `pixi run update-data`
  - varies
* - Bundle weblog assets
  - `pixi run bundle-assets`
  - project root
* - Launch CASA MPI (default 4 ranks)
  - `pixi run casampi`
  - `$INIT_CWD` (invocation dir)
* - Unit tests
  - `pixi run test-unit`
  - `$INIT_CWD` (invocation dir)
* - Fast regression (all)
  - `pixi run test-regression`
  - `$INIT_CWD` (invocation dir)
* - Single ALMA-IF test
  - `pixi run test-pltest1`
  - `$INIT_CWD` (invocation dir)
* - Build docs (clean)
  - `pixi run build-docs`
  - `docs/`
* - Build docs (fast)
  - `pixi run build-docs-fast`
  - `docs/`
* - Build all PDF docs
  - `pixi run build-pdfs`
  - `docs/`
* - Build Task Reference PDF
  - `pixi run build-pdf-taskdocs`
  - `docs/`
* - Build User's Guide PDF
  - `pixi run build-pdf-userguide`
  - `docs/`
* - Update BibTeX references
  - `pixi run update-references`
  - project root
```
