(pipeline_icd)=

# Interface Control Document (ICD)

This document summarizes the external interfaces of the ALMA and VLA pipelines: inputs, outputs, runtime configuration, and execution environments.

## Inputs

The pipeline accepts two primary workflow inputs:

- **PPR XML (`PPR_*.xml`)**: Used in observatory production runs via `pipeline/runpipeline.py` (ALMA) or `pipeline/runvlapipeline.py` (VLA). A PPR packages observation metadata (project structure, ASDM/MS paths, session definitions) with an ordered sequence of pipeline commands and parameters.
- **Recipe / Procedure XML (`procedure_*.xml`)**: Generic task-sequence templates under `pipeline/recipes/` executed programmatically via `pipeline.recipereducer.reduce(vis=..., procedure=...)`.

## Outputs & Data Products

Pipeline outputs are written to the working directory (`./` or `$SCIPIPE_ROOTDIR/<relativePath>/working`):

- `uid___*.ms/` — Calibrated measurement sets
- `calibration/` — Calibration tables and callibrary exports
- `products/` — FITS images, archive products, compressed weblog, and `*pipeline_manifest.xml` (processing metadata and product inventory consumed by the ALMA/NRAO archives)
- `pipeline_aquareport.xml` — Quality assessment (AQUA) metrics and scores

## Runtime Configuration & Environment Variables

Global runtime overrides (service endpoints, root directories, display handling, and debugging flags) are controlled through environment variables. See {doc}`environment_variables` for the complete tiered reference.

## Execution Environment

The pipeline supports three execution modes:

- **Serial**: Single-process CASA execution (`casa --nogui --nologger`).
- **MPI (`mpicasa`)**: Multi-process Tier-0 parallelization using `casampi` (`pipeline/infrastructure/mpihelpers.py`).
- **Dask (`daskhelpers`)**: Distributed execution across local processes, SLURM, HTCondor, or Kubernetes (`pipeline/infrastructure/daskhelpers.py`, configured via `pipeline/config.yaml`).

Scheduler-injected variables (`SLURM_NTASKS`, `SLURM_JOB_NAME`, `SLURM_JOB_PARTITION`, `SLURM_JOB_ID`, `PYTHON_CPU_COUNT`) and MPI environment sanitization (`PMIX*`, `PRTE*`, `OMPI*`) are documented in {ref}`Environment Variables <environment_variables>`.
