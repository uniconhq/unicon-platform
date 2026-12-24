import pandas as pd

test = pd.read_csv("/data/test.csv")
test["fault"] = "none"
test[["id", "fault"]].to_csv("/box/out/predictions.csv", index=False)
