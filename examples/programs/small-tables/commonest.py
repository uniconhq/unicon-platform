import pandas as pd

train, test = pd.read_csv("/data/train.csv"), pd.read_csv("/data/test.csv")
test["label"] = train["label"].mode()[0]
test[["id", "label"]].to_csv("/box/out/submission.csv", index=False)
