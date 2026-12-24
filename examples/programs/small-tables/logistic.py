"""A straight-line classifier. It does not expect empty cells."""

import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

train, test = pd.read_csv("/data/train.csv"), pd.read_csv("/data/test.csv")
columns = [name for name in train.columns if name.startswith("x")]
model = make_pipeline(StandardScaler(), LogisticRegression())
model.fit(train[columns], train["label"])
test["label"] = model.predict(test[columns])
test[["id", "label"]].to_csv("/box/out/submission.csv", index=False)
