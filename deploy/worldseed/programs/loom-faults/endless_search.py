"""Tries random weights for as long as it is left running."""

import numpy as np
import pandas as pd

train, test = pd.read_csv("/data/train.csv"), pd.read_csv("/data/test.csv")
columns = ["tension", "vibration", "noise"]
random = np.random.default_rng(1)
best, weights = 0.0, None
while best < 1:
    tried = random.normal(size=(3, 3))
    share = (np.unique(train["fault"])[(train[columns].to_numpy() @ tried).argmax(axis=1)] == train["fault"]).mean()
    if share > best:
        best, weights = share, tried
test["fault"] = np.unique(train["fault"])[(test[columns].to_numpy() @ weights).argmax(axis=1)]
test[["id", "fault"]].to_csv("/box/out/submission.csv", index=False)
