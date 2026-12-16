# Development Timeline & Milestones

## PL2027 Timeline

The following Gantt chart illustrates the projected PL2027 development timeline (2026–2027 cycle), including management activities, development phases, ALMA testing cycles, and delivery milestones.

```mermaid
gantt
    title PL2027 Timeline
    dateFormat  YYYY-MM-DD
    tickInterval 1month
    excludes weekends

    section Management
    %% Stakeholder Planning & Prioritization       :active, des1, 2026-10-01, 2026-12-31
    Inform ALMA AQUA/Archive of New Products    :active, milestone, 2027-05-03, 1d

    section Development
    New Features, Bugfixes, Refactoring, Testing, Documentation :active,       2027-02-01, 2027-07-01
    CASA Branch PL2027                    :active, milestone, 2027-02-15, 1d
    VLASS Branch release/2027.1.0         :active, milestone, 2027-03-05, 1d
    ALMA/VLA IF Feature Dev Freeze        :active, milestone, 2027-07-02, 1d
    ALMA/VLA Branch release/2027.2.0      :active, milestone, 2027-07-19, 1d
    Optimization & Bugfixes               :active, 2027-07-01, 2027-07-31

    section ALMA Testing
    Ref. Benchmark (early-PL2027)        :active, 2027-02-15, 2027-03-31
    Validation Benchmark (PL2027)        :active, 2027-06-15, 2027-07-31
    TRR1 (pre-E2E) Observations          :milestone, 2027-05-13, 1d
    TRR1                                 :test1, 2027-05-13, 2027-05-21
    TRR1 Report on Data Reduction        :milestone, 2027-05-21, 1d
    TRR2 (24h) Observations              :milestone, 2027-07-08, 1d
    TRR2                                 :test2, 2027-07-08, 2027-07-22
    TRR2 Report on Data Reduction        :milestone, 2027-07-22, 1d
    Acceptance (48h) Observations        :milestone, 2027-08-17, 2d
    Acceptance                           :test3, 2027-08-17, 2027-09-01
    Acceptance Report on Data Reduction  :milestone, 2027-09-02, 1d
    JAO-ARC Validation Test              :test4, 2027-09-02, 2027-09-14

    section Delivery
    ALMA Cycle-13 and VLA/SRDP Pipeline (2026.2.1, CASA 6.7.4-py3.12)     :done, crit, milestone, 2026-09-15, 1d
    VLASS Pipeline (2027.1.0, CASA 6.8.x)                                 :active, crit, milestone, 2027-04-19, 1d
    ALMA E2E14 Pre-release                                                :active, crit, milestone, 2027-07-09, 1d
    ALMA Cycle-14 and VLA/SRDP Pipeline (2027.2.0, CASA 6.8.x-py3.12)     :active, crit, milestone, 2027-08-02, 1d
```

---

## Key Milestones

### Delivery Schedule

September 2026
: **ALMA Cycle-13 and VLA/SRDP Pipeline**

  - Version: 2026.2.1
  - CASA: 6.7.4-py3.12
  - Status: Completed

April 2027
: **VLASS Pipeline**

  - Version: 2027.1.0
  - CASA: 6.8.x
  - Status: Planned

July 2027
: **ALMA E2E14 Pre-release**

  - Version: 2027.2.0 (pre-release)
  - Status: Planned

August 2027
: **ALMA Cycle-14 and VLA/SRDP Pipeline**

  - Version: 2027.2.0
  - CASA: 6.8.x-py3.12
  - Status: Planned

### ALMA Testing Schedule

May 13, 2027
: **TRR1 (pre-E2E) Observations**

May 21, 2027
: **TRR1 Report on Data Reduction**

July 8, 2027
: **TRR2 (24h) Observations**

July 22, 2027
: **TRR2 Report on Data Reduction**

Aug 17–18, 2027
: **Acceptance (48h) Observations**

Sep 2, 2027
: **Acceptance Report on Data Reduction**

---

## Branching Strategy

Development follows a mainline model with release branches forked at feature freeze:

- `main` receives feature and bugfix pull requests during ongoing development.
- `release/<YYYY>.<M>.<m>` branches are cut from `main` for release validation, tagging, and deployment against specific CASA/Python baselines.
- Fixes on `main` (or hotfixes on a release branch) are cherry-picked across branches when needed.

The graph below is generated from Git history on each docs build and shows `main`, the latest three `release/*` branches, the most recent cherry-pick, and the most recent PR merge.

```{include} _generated/git_timeline.md
```

---

For version string format, see {doc}`devel/reference/versioning`.
