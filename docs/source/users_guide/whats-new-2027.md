# What's New in Pipeline 2027 (Draft)

:::{note}
This is a rolling internal draft accumulating changes since Pipeline **2026.2.0**
ahead of the 2027 release. Add concise, user-facing bullets under the relevant
section below with `{jira}` and API role references.
:::

---

## Highlights

*To be curated before the 2027 release.*

---

(if-calibration-2027)=

## IF calibration heuristic changes

*(not weblog or QA - see {ref}`IF weblog/QA <if-weblog-qa-2027>` for score/plot changes
to these same tasks)*

- {func}`~pipeline.hifa_cli.hifa_importdata` TARGET to PHASE and CHECK to PHASE separation
  angle weblog table will combine the plots in the last column if each MS in chronological
  is identical to the preceeding MS.
  

- **Band-to-Band improvements.** The {func}`~pipeline.hifa.cli.hifa_diffgaincal`
   stage will now trigger `combine='spw'` when great or equal to half of the
   scans from any spectral window are fully flagged. *Ticket: {jira}`PIPE-3301`.*
   
---

(if-imaging-2027)=

## IF imaging heuristic changes

- *No entries yet.*

---

(sd-heuristics-2027)=

## SD heuristic changes

- *No entries yet.*

---

(if-weblog-qa-2027)=

## IF weblog and QA changes

- *No entries yet.*

---

(sd-weblog-qa-2027)=

## SD weblog and QA changes

- *No entries yet.*

---

(documentation-2027)=

## Documentation

- *No entries yet.*

---

(infrastructure-2027)=

## Infrastructure and performance

- *No entries yet.*
