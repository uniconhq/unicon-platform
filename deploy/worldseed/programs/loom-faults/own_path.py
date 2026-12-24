import pandas as pd

train = pd.read_csv("/home/chen/looms/train.csv")
test = pd.read_csv("/home/chen/looms/test.csv")
test["fault"] = train["fault"].mode()[0]
test[["id", "fault"]].to_csv("/box/out/submission.csv", index=False)
