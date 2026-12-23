# Pipeline Dev Setup Without NRAO Network Access

How to set up a working Pipeline dev environment from public mirrors (`github.com`, `huggingface.co`, `conda-forge`, `pypi.org`) when NRAO services are down.

Requires `git`, `git-lfs` (`git lfs install`), and `pixi >= 0.82.1`:

```bash
curl -fsSL https://pixi.sh/install.sh | PIXI_VERSION=v0.83.0 bash
```

## 1. Clone and install the `pypi` environment

```bash
mkdir -p ~/casa && cd ~/casa
git clone https://github.com/ra-pipeline/pipeline.git
cd pipeline
# Requires main at tag >= 2026.3.0.78 (where the `pypi` env was added)
git describe --tags --abbrev=0

pixi install -e pypi --locked
```

This installs CASA 6.7.6 + Python 3.12 from `conda-forge` and `pypi.org` without touching `casa-pip.nrao.edu`. Don't run `pixi update` or delete `pixi.lock` while NRAO is down, since a full re-solve will fail on the `nrao-index` environments.

## 2. Get `casarundata` and `pipeline-testdata`

Download a `casarundata` tarball from <https://github.com/r-xue/stack-man/releases> and unpack it into `~/casa/casarundata`.

For test data, clone from Hugging Face instead of Bitbucket:

```bash
# Minimal (unit tests only)
git clone --depth=1 --sparse https://huggingface.co/datasets/ra-pipeline/pipeline-testdata.git ~/casa/pipeline-testdata
cd ~/casa/pipeline-testdata
git sparse-checkout set --stdin < ~/casa/pipeline/.github/testdata-paths.txt
git lfs pull --include="$(sed 's|$|/**|' ~/casa/pipeline/.github/testdata-paths.txt | paste -sd, -)" --exclude=""

# Or full checkout (required for test-pltest1 and regression suites)
git clone https://huggingface.co/datasets/ra-pipeline/pipeline-testdata.git ~/casa/pipeline-testdata
```

## 3. Point CASA to local data

Disable auto-updates in `~/.casa/config.py` so `casaconfig` doesn't hang or fail trying to reach NRAO data servers on import:

```bash
mkdir -p ~/.casa

cat > ~/.casa/config.py << EOF
measurespath = "$HOME/casa/casarundata"
datapath = ["$HOME/casa/casarundata", "$HOME/casa/pipeline-testdata"]
measures_auto_update = False
data_auto_update = False
EOF

cat > ~/.casarc << EOF
measures.directory: $HOME/casa/casarundata
EOF
```

## 4. Run

Run CASA and tests from a scratch directory so logs and coverage outputs don't land in the repo:

```bash
mkdir -p ~/casa/workdir && cd ~/casa/workdir

pixi run --manifest-path ~/casa/pipeline/pyproject.toml -e pypi casa
pixi run --manifest-path ~/casa/pipeline/pyproject.toml -e pypi test-unit
pixi run --manifest-path ~/casa/pipeline/pyproject.toml -e pypi test-pltest1
```

Lint/format from the repo root:

```bash
cd ~/casa/pipeline
pixi run -e pypi ruff check .
pixi run -e pypi ruff format --check .
```
