# Figure index

Каждый рисунок сохранён отдельным PNG и встроен в отчёты. В таблице — вопрос,
на который отвечает рисунок, источник и n.

| Файл | Вопрос | Источник | n |
|---|---|---|---:|
| `overview.png` | Сколько строк дошло до модели, какой баланс исхода и где пропуски? | NHANES 2017–2018 | 9 254 → 4 285 → 4 082 |
| `distributions.png` | Как распределены ИМТ, сон, стресс и MVPA? | NHANES, после очистки | 4 285 |
| `eda_boxplot.png` | Чем различаются привычки у людей с ожирением и без? | NHANES, после очистки | 4 285 |
| `correlation_heatmap.png` | Какие привычки, контроль и ИМТ движутся вместе? | NHANES, после очистки | 4 285 |
| `roc_curve.png` | Насколько модель лучше константного baseline? | NHANES, test | 1 021 |
| `calibration_curve.png` | Насколько предсказанные вероятности совпадают с наблюдаемыми? | NHANES, test | 1 021 |
| `blocks_importance.png` | Какой блок привычек даёт наибольший вклад в ROC AUC? | NHANES, test | 1 021 |
| `factors_forest.png` | Направление и сила факторов (OR, 95% CI). | NHANES; OR — train | 3 061 |
| `traditional_groups.png` | Доли ожирения по группам без ML. | NHANES, модель | 4 082 |
| `pca_scree_loadings.png` | Сколько дисперсии держат PC1–PC2 и какие признаки в них входят? | NHANES, полные строки | 4 088 |
| `cluster_map.png` | Какие когорты привычек видны на PCA-скаттере? | NHANES, модель | 4 082 |
| `cluster_profiles.png` | Чем профили когорт отличаются от среднего? | NHANES, модель | 4 082 |
| `cluster_obesity.png` | Доля ожирения по четырём когортам. | NHANES, модель | 4 082 |
| `meta_summary.png` | Компактный forest plot: активность–ИМТ. | NHANES / BRFSS / AI4FoodDB | 4 082 / 50 000 / 98 |
| `meta_activity_bmi.png` | Согласована ли связь активности с ИМТ в трёх массивах? | NHANES / BRFSS / AI4FoodDB | 4 082 / 50 000 / 98 |
| `cluster_obesity_slide.png` | Широкая версия для слайда: доля ожирения по когортам. | NHANES, модель | 4 082 |
| `meta_summary_slide.png` | Широкая версия forest plot для слайда. | NHANES / BRFSS / AI4FoodDB | 4 082 / 50 000 / 98 |
| `model_auc_slide.png` | Компактное сравнение AUC: baseline vs логит. | NHANES, test | 1 021 |
| `blocks_importance_slide.png` | Ранжированная dot-and-whisker диаграмма: ΔAUC и 95% CI; контроль — в сноске. | NHANES, test | 1 021 |
| `notebook_bmi_hist.png` | Как распределён ИМТ в модели? | NHANES, модель | 4 082 |
| `notebook_calibration.png` | То же калибровочная кривая в ноутбуке. | NHANES, test | 1 021 |
| `notebook_pca.png` | То же PCA, воспроизведённое в ноутбуке. | NHANES, полные строки | 4 088 |
| `notebook_cluster_map.png` | То же кластерное PCA-поле, воспроизведённое в ноутбуке. | NHANES, модель | 4 082 |
| `notebook_meta.png` | То же forest plot мета-анализа в ноутбуке. | NHANES / BRFSS / AI4FoodDB | 4 082 / 50 000 / 98 |

**Ограничение.** Рисунки описательные: оси и единицы подписаны, но графики не
доказывают причинность. Для межмассивного сравнения шкалы разные — см.
`out/harmonisation.csv`.
