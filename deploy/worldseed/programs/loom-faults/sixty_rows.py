"""Works out neighbours in a table of a fixed size, so it fails on any test
data but one of 60 rows."""

import numpy as np
import pandas as pd

train, test = pd.read_csv("/data/train.csv"), pd.read_csv("/data/test.csv")
columns = ["tension", "vibration", "noise"]
middle, spread = train[columns].mean(), train[columns].std()
known = ((train[columns] - middle) / spread).to_numpy()
asked = ((test[columns] - middle) / spread).to_numpy()
near = np.zeros((60, 9), dtype=int)
near[:] = np.linalg.norm(asked[:, None, :] - known[None, :, :], axis=2).argsort(axis=1)[:, :9]
test["fault"] = [train["fault"].iloc[row].mode()[0] for row in near]
test[["id", "fault"]].to_csv("/box/out/submission.csv", index=False)
