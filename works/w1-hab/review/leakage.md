# Leakage audit

- status: **ok**
- errors: **0**, warnings: **0**
- rows: **4082**, test rows: **1021**, features: **18**

| Check | Status | Evidence |
|---|---|---|
| contract_target | ok | target='obesity' |
| target_in_features | ok | 'obesity' not in features |
| id_in_features | ok | 'SEQN' not in features |
| features_present | ok | 18 features present |
| target_present | ok | 'obesity' present |
| target_missing | ok | 0 missing |
| target_constant | ok | 2 unique |
| duplicate_ids_dataset | ok | 0 duplicates on 'SEQN' |
| split_values | ok | train/test only |
| train_test_overlap | ok | no shared ids |
| duplicate_ids_test | ok | 0 duplicates on 'SEQN' |
| test_subset | ok | all test ids in dataset |
| test_set_is_test_split | ok | test_set ids == dataset split=='test' ids |
| test_rows_identical | ok | 1021 rows identical on 19 columns |
| contract_n_train | ok | contract=3061, dataset=3061 |
| contract_n_test | ok | contract=1021, dataset=1021 |
| test_rows | ok | contract=1021, test_set=1021 |
| split_total | ok | contract=4082, dataset=4082 |
| contract_test_events | ok | contract=442, test_set=442 |
| hash_model_dataset | ok | model_dataset.csv: match |
| hash_test_set | ok | test_set.csv: match |
| univariate_auc | ok | none >= 0.95 |
| suspicious_feature_names | ok | none |
| duplicate_feature_rows | ok | none |
| scaler_fit_0 | ok | scaler mean_ == train means (13 columns) |
