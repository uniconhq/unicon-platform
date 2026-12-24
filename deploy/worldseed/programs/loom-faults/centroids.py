"""The class whose average reading is nearest, each column scaled."""

import numpy as np
import pandas as pd

train, test = pd.read_csv("/data/train.csv"), pd.read_csv("/data/test.csv")
columns = ["tension", "vibration", "noise"]
middle, spread = train[columns].mean(), train[columns].std()
centres = ((train[columns] - middle) / spread).groupby(train["fault"]).mean()
points = ((test[columns] - middle) / spread).to_numpy()
far = np.linalg.norm(points[:, None, :] - centres.to_numpy()[None, :, :], axis=2)
test["fault"] = centres.index[far.argmin(axis=1)]
test[["id", "fault"]].to_csv("/box/out/submission.csv", index=False)
