"""The label of the nearest row, so one column of large numbers drowns the rest."""

import numpy as np
import pandas as pd

train, test = pd.read_csv("/data/train.csv").fillna(0), pd.read_csv("/data/test.csv").fillna(0)
columns = [name for name in train.columns if name.startswith("x")]
far = np.linalg.norm(test[columns].to_numpy()[:, None, :] - train[columns].to_numpy()[None, :, :], axis=2)
test["label"] = train["label"].to_numpy()[far.argmin(axis=1)]
test[["id", "label"]].to_csv("/box/out/submission.csv", index=False)
