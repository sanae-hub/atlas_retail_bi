# Atlas Retail BI — Contribution Log

**Master Big Data & Intelligence Artificielle (BDIA)**  
**Université Ibn Zohr — Faculté des Sciences Appliquées de Taroudant**  
**Evidence reviewed:** 25 December 2026

This log summarizes the responsibilities, implementation commits and testing contributions of the five project members. It is based on the Git history of available local and remote branches, inspected commit file lists, and the test execution results recorded on 25 December 2026. Non-merge implementation/history commits are listed below; local stash records are excluded. Names and attributions should be confirmed by the team before submission.

## 1. Responsibilities and deliverables

| Team member | Area | Responsibilities and main deliverables |
|---|---|---|
| Salma Hsiny | ETL and data quality | Improved extraction robustness; implemented cleaning, normalization, enrichment and financial calculations; implemented validation rules, quality gate and validated warehouse handoff. |
| Ferdaous Chakir | Data sources and generation | Synthetic data generator, local REST API, extractors, data dictionary, extraction error handling, generator reproducibility. |
| Khadija Ait Brahim | KPI and analytics | KPI module, OLAP analysis, previous-period comparison, annual and monthly filters, monthly indicators, customer grouping and filter-related improvements. |
| Salma Taoussi | Dashboard | Five-page Streamlit dashboard, previous-period comparison, drill-down, CSV export, dashboard theme, KPI cards and dashboard restoration following a merge. |
| Sanae Patrish | Architecture, warehouse and integration | Project structure and configuration, DuckDB star-schema warehouse, end-to-end pipeline integration, Prefect orchestration, benchmarking and integration testing. |

## 2. Git contribution history

### Salma Hsiny — ETL and data quality

| Date | Commit | Contribution |
|---|---|---|
| 2026-12-11 | `f53b01d` | Improved extraction to prevent incomplete snapshots. |
| 2026-12-11 | `fd13434` | Implemented data transformation and cleaning. |
| 2026-12-11 | `fd17bbc` | Implemented data quality validation and quality gate. |
| 2026-12-12 | `1d4751c` | Finalized ETL quality gate and validated warehouse handoff. |

**Verified files:** `src/retail_bi/extract.py`, `src/retail_bi/transform.py`, `src/retail_bi/validate.py`, `scripts/test_validation.py`, and `.gitignore`.

**Integration:** Pull request #5 from `salmaH/etl-data-quality` (merge commit `0d91623`).

### Ferdaous Chakir — Data generation and extraction

| Date | Commit | Contribution |
|---|---|---|
| 2026-12-09 | `1b2795e` | Added data generator, API, extractors and data dictionary. |
| 2026-12-11 | `ef196de` | Added extractor, failure-handling and generator reproducibility tests. |

**Verified test files:** `tests/test_extract.py`, `tests/test_generate.py`.

### Khadija Ait Brahim — KPI and analytical layer

| Date | Commit | Contribution |
|---|---|---|
| 2026-12-11 | `ff40d6a` | Implemented KPI module, OLAP, previous-period comparison and tests. |
| 2026-12-14 | `144a37b` | Improved case-insensitive filters, monthly indicators, customer grouping and tests. |
| 2026-12-14 | `1dbf542` | Added year and month filtering. |
| 2026-12-14 | `2f2758f` | Addressed missing months, configurable thresholds and filter effects. |

**Verified files:** `src/retail_bi/kpis.py`, `tests/test_kpis.py`.

### Salma Taoussi — Streamlit dashboard

| Date | Commit | Contribution |
|---|---|---|
| 2026-12-14 | `8c5d03e` | Implemented five dashboard pages, period comparison, drill-down and CSV export. |
| 2026-12-15 | `b5a5354` | Modified the dashboard. |
| 2026-12-24 | `e246fae` | Redesigned dashboard theme and KPI cards. |
| 2026-12-24 | `ae77516` | Restored the redesigned dashboard after a problematic merge. |

**Verified files:** `dashboard/app.py`, `dashboard/data.py` (from the dashboard implementation commit).

### Sanae Patrish — Architecture, warehouse and integration

| Date | Commit | Contribution |
|---|---|---|
| 2026-12-06 | `6702e88` | Initial commit. |
| 2026-12-06 | `e5509b2` | Initial project architecture. |
| 2026-12-06 | `1773d2f` | Removed project files during initial setup. |
| 2026-12-08 | `76ae2c2` | Project setup. |
| 2026-12-08 | `f141dd5` | Initial architecture. |
| 2026-12-09 | `1e8bf72` | Project configuration. |
| 2026-12-09 | `f46f5bb` | Completed project architecture. |
| 2026-12-10 | `d111f98` | Implemented DuckDB star-schema loading. |
| 2026-12-12 | `855e91d` | Integrated dirty-to-processed-to-warehouse pipeline, KPI aliases and export script. |
| 2026-12-12 | `888cce8` | Automated extract-transform-load pipeline. |
| 2026-12-21 | `0b83fa5` | Added Prefect orchestration, pipeline tests and benchmark. |
| 2026-12-21 | `f782b61` | Fixed dashboard filters and benchmark encoding; updated dependencies. |

**Verified files in orchestration/integration commit:** `src/retail_bi/orchestration.py`, `src/retail_bi/transform.py`, `tests/test_pipeline.py`, `scripts/benchmark.py`, `dashboard/app.py`, and `.gitignore`.

## 3. Testing contributions

| Team member | Test files / evidence | Scope |
|---|---|---|
| Salma Hsiny | `scripts/test_validation.py` | Primary and foreign keys, business rules, order consistency, count reconciliation, financial consistency, rejection policy, quality report, rejected-row persistence and record partition. |
| Ferdaous Chakir | `tests/test_extract.py`, `tests/test_generate.py` | Extraction, failure handling and generator reproducibility. |
| Khadija Ait Brahim | `tests/test_kpis.py` | KPI and analytical tests. |
| Sanae Patrish | `tests/test_pipeline.py` | End-to-end ETL integration tests. |
| Salma Taoussi | Dashboard implementation commits | No dedicated automated dashboard test file was identified in the inspected commit. Individual manual checks and their results require confirmation by the contributor. |

### Verified execution results — 25 December 2026

Both commands were executed from the project root on the local `dashboard-review` branch in the active Python virtual environment.

| Test command | Result |
|---|---|
| `python -m scripts.test_validation` | All 10 test groups passed, covering 37 scenarios (including expected failures and the boundary case). |
| `python -m pytest -q tests` | 39 tests passed in 4.77 seconds. |

#### Standalone validation script

| Test group | Scenarios | Result |
|---|---:|---|
| Primary key uniqueness | 2 | Passed |
| Foreign key integrity | 2 | Passed |
| Business rules | 7 | Passed |
| Order consistency | 5 | Passed |
| Count reconciliation | 6 | Passed |
| Financial consistency | 4 | Passed |
| Rejection rate | 5 | Passed |
| JSON quality report | 1 | Passed |
| Rejected rows (Parquet) | 1 | Passed |
| Record partition | 4 | Passed |
| **Total** | **37** | **Passed** |

The rejection-rate tests verified a 0.63% rate using the project counts (400 rejected out of 63,074 raw records), acceptance at exactly the 5% threshold, and rejection above the threshold. Reconciliation and financial consistency checks passed for the supplied test cases. Expected validation errors were correctly detected.

The standalone script and pytest suite are reported separately; their scenario and test counts should not be added or interpreted as code coverage. Test results apply to the checked-out version at execution time and should be re-run on the final submission revision.

## 4. Shared understanding and final defense

All team members are expected to understand the end-to-end project: source generation and extraction, transformation and quality validation, DuckDB loading, KPI computation, orchestration and Streamlit visualization. Each member should be prepared to explain their own code, design decisions, tests and contribution history in detail during the defense.

## 5. Evidence and verification

The contribution history was reviewed with:

```bash
git fetch --all
git --no-pager log --branches --remotes --no-merges --pretty=format:"%an | %h | %ad | %s" --date=short
git --no-pager show --format="%h | %an | %s" --name-only ef196de ff40d6a 144a37b 0b83fa5 8c5d03e
```

Git names may differ from official academic names. The team should verify name spellings, commit references, final branch inclusion, and any additional individual manual testing before submission. Commit counts are not a measure of effort or contribution quality.
