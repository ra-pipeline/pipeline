# ASDM Metadata Parsing and `pyasdm` (PIPE-3268)

> **Related Tickets**: {jira}`PIPE-3268` (pyasdm integration), {jira}`PIPE-2576` (online flag interval fix)

*AI Disclosure: This technical reference was drafted with AI assistance and reviewed by pipeline developers against the codebase. If any inaccuracies are identified, please report or submit corrections through the standard development workflow (e.g., via a Jira issue or documentation pull request).*

The Pipeline relies on ASDM metadata for several operations during calibration and QA, including
mapping ASDM Spectral Window IDs to MeasurementSet SpW IDs, reading calibrator flux densities,
evaluating scan intents for single-dish heuristics, and checking online flags.

Historically, this metadata was extracted using ad-hoc XML string parsing (`xml.etree.ElementTree`)
or `xml.dom.minidom`. Starting with {jira}`PIPE-3268`, the pipeline uses `pyasdm`
to access ASDM tables directly through its Python API.

---

## Design and Pipeline Touchpoints

ASDM tables are accessed via `pyasdm` across four main areas in the pipeline:

```mermaid
flowchart TD
    ASDM["ASDM Tables (.xml / .bin)"] --> TR["tablereader<br/>(SpW & DataDescription)"]
    ASDM --> FL["importdata.fluxes<br/>(Source)"]
    ASDM --> SC["sdcaltype<br/>(Scan)"]
    ASDM --> QA["hifv_scores<br/>(Flag)"]

    TR --> MS["ms.asdm_spw_mapping<br/>(Cached on MS)"]
    MS -.-> MT["Child MS tasks<br/>(mstransform, uvcontsub,<br/>mssplit, transformimagedata)"]
```

### 1. ASDM to MS SpW ID Mapping (`pipeline.infrastructure.tablereader`)
CASA's `importasdm` does not always preserve ASDM Spectral Window ordering when creating the MS SPW table.
The pipeline therefore builds a mapping from ASDM `SpectralWindowId` to MS SpW ID by cross-referencing
the `SpectralWindow` and `DataDescription` tables:

* `SpectralWindowTable.get_asdm_to_ms_spw_mapping(ms)` reads the tables via `pipeline.infrastructure.utils.asdm.load_asdm_table`
  and computes the lookup dictionary.
* Both `.xml` and binary `.bin` table files are checked in `get_candidate_ms_dirs(ms)` (`ms.name` and fallback `ms.origin_ms`).
* If `pyasdm` fails on an `.xml` file (for example, on partial XML test snippets lacking `<Entity>` or
  `<ContainerEntity>`), `parse_spectral_window_ids_from_xml` falls back to `xml.etree.ElementTree`
  (`.bin` files skip the XML fallback and return `[]`).
* Non-empty computed dictionaries are cached directly on the `ms` domain object as `ms.asdm_spw_mapping`
  (empty `{}` results are not cached so that later `ms.origin_ms` assignment can still resolve the mapping).

### 2. SpW Mapping and Table Propagation (`importdata`, `mstransform`, `uvcontsub`, `selfcal`, `mssplit`)
Derived MeasurementSets created by splitting or continuum subtraction may not carry local copies of
ASDM tables in their directory, or may only inherit a subset of metadata files:

* `copy_asdm_table_files` copies both `.xml` and `.bin` companion files during `h_importdata` and
  `hifv_importdata` (`Source`, `SpectralWindow`, `DataDescription`), and during `hif_mstransform`,
  `hifv_mstransform`, `hif_uvcontsub`, and `hif_selfcal` (`SpectralWindow`, `DataDescription`).
* `propagate_ms_asdm_metadata` forwards `ms.origin_ms` and any non-empty cached `ms.asdm_spw_mapping`
  to child MS instances in `h_mssplit`, `hif_mstransform`, `hifv_mstransform`, `hif_uvcontsub`, and
  `hif_transformimagedata`.

### 3. Calibrator Flux Density Ingestion (`pipeline.h.tasks.importdata.fluxes`)
`read_fluxes_nodb(ms)` extracts flux densities from `Source.xml` / `Source.bin`:

* Uses `load_asdm_table(d, 'Source')` (`pyasdm.SourceTable`) to access typed `row.getFrequency()` and `row.getFlux()` getters.
* Converts frequency values into `measures.Frequency` (Hz) and Stokes flux values into `measures.FluxDensity` (Jy)
  tuples directly using `.get()`, eliminating manual string whitespace splitting and 1D-to-2D index offset arithmetic.
* Falls back to the `ElementTree` string parser (also checking `ms.origin_ms`) if `pyasdm` cannot parse the table.

### 4. Single-Dish Scan Intent Heuristics (`pipeline.hsd.heuristics.sdcaltype`)
`AsdmCalibrationTypeHeuristics` inspects scan intents in `Scan.xml` / `Scan.bin` to determine whether the
ASDM contains target observations (`'ps'` if any row includes `OBSERVE_TARGET`, otherwise `'none'`):

* Uses `load_asdm_table(filename, 'Scan')` (`pyasdm.ScanTable`) to iterate over all scan rows and check
  `row.getScanIntent()` instead of inspecting only the first scan's `scanIntent` element.
* Replaces direct `xml.dom.minidom.parse()` usage in pipeline code with `pyasdm` table parsing (with an
  `xml.etree.ElementTree` fallback for incomplete XML fragments).

### 5. Online Flag Validation (`pipeline.qa.hifv_scores`)
`_has_zero_endtime_online_flags(ms)` inspects `Flag.xml` / `Flag.bin` to check for unclosed or corrupted
intervals in VLA online flags:

* Uses `load_asdm_table(d, 'Flag')` (`pyasdm.FlagTable`) and evaluates `row.getEndTime().get() == 0`.
* Fixes the earlier inverted check (`if int(endtime):`), which previously triggered on non-zero `endTime` values
  instead of `endTime == 0`.

---

## Trade-offs and Considerations

### Why Use `pyasdm`
* **Binary MIME table support**: ASDM tables that grow large in operations (e.g. `Flag`, high-channel `SpectralWindow`)
  are often packaged as binary MIME (`.bin`) parts. Standard XML parsers cannot read binary ASDM tables; `pyasdm`
  supports both transparently.
* **Safer data types**: Avoids brittle string splitting on whitespace and manual array indexing. Quantities,
  enums, and array shapes are validated according to the official ASDM data model.
* **Unified table access**: Wrapping `pyasdm` access and directory resolution in `pipeline.infrastructure.utils.asdm`
  keeps binary/XML handling and `origin_ms` fallback consistent across pipeline modules.

### Caveats and Mitigations
* **External dependency**: Adds `pyasdm>=0.0.8` to `pyproject.toml` and `pixi.lock`.
* **Cold parse time & in-memory XML DOM**: `pyasdm` `fromXML()` still parses XML via `xml.dom.minidom.parseString()`
  in pure Python rather than C-based `ElementTree`. Caching `ms.asdm_spw_mapping` on the `MeasurementSet`
  domain object avoids repeatedly re-parsing `SpectralWindow` and `DataDescription` across later task stages.
* **Schema header strictness**: `pyasdm` expects complete ASDM table structures with root container entities.
  For legacy mock XML fragments in unit tests that lack these headers, touchpoints retain fallbacks to `ElementTree`.

---

## Guidelines for Developers

* **Use `utils.load_asdm_table`**: When reading ASDM tables, use `pipeline.infrastructure.utils.asdm.load_asdm_table`
  (which wraps `pyasdm.ASDM()` and handles both `{table}.xml` and `{table}.bin`) rather than introducing new XML
  string parsers.
* **Use `utils.get_candidate_ms_dirs`**: When looking up tables for an MS, check `[ms.name, ms.origin_ms]` via
  `get_candidate_ms_dirs(ms)` so transformed or split MSes fall back to `ms.origin_ms`.
* **Propagate metadata on derived MSes**: Call `copy_asdm_table_files` and `propagate_ms_asdm_metadata` when
  creating child MS objects.
* **Cache on domain objects**: Do not re-parse ASDM tables inside per-spw or per-field loops; store computed
  mappings on the `MeasurementSet` object (avoiding caching empty `{}` results before `origin_ms` is set).
