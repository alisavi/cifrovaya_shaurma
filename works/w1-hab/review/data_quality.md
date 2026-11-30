# Data quality audit

- rows: **4082**
- columns: **21**
- status: **warning**
- errors: **0**, warnings: **1**

| Check | Status | Evidence |
|---|---|---|
| shape | ok | rows=4082, columns=21 |
| required_columns | ok | all present |
| duplicate_id | ok | 0 duplicates |
| target_missing | ok | 0 missing |
| target_constant | ok | 2 unique |
| target_balance | ok | {"0.0": 2313, "1.0": 1769} |
| missingness | ok | none over threshold |
| missing_codes | ok | none |
| ranges | ok | all inside |
| hard_ranges | ok | all inside 7 physical limits |
| iqr_outliers | warning | 45 points beyond 3.0×IQR |
| metrics_n_model | ok | metrics=4082, table=4082 |
| metrics_events | ok | metrics=1769, table=1769 |
| metrics_duplicates | ok | metrics.duplicates_model=0, table=0 |
