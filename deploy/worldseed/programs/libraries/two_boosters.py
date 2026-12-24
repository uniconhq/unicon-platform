import lightgbm
import numpy as np
import xgboost

table = np.loadtxt("/data/input")
measured, ripe = table[:, :2], table[:, 2]
new = np.array([[90.0, 10.0], [5.0, 80.0]])
trees = xgboost.XGBClassifier(n_estimators=20, max_depth=2, n_jobs=1).fit(measured, ripe)
leaves = lightgbm.LGBMClassifier(n_estimators=20, num_leaves=4, n_jobs=1, verbose=-1).fit(measured, ripe)
right = [round(100 * np.mean(model.predict(measured) == ripe)) for model in (trees, leaves)]
print(*right, *(int(a) if a == b else "differ" for a, b in zip(trees.predict(new), leaves.predict(new))))
