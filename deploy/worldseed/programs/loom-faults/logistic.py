import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

train, test = pd.read_csv("/data/train.csv"), pd.read_csv("/data/test.csv")
columns = ["tension", "vibration", "speed", "humidity", "noise"]
model = make_pipeline(StandardScaler(), LogisticRegression(class_weight="balanced"))
model.fit(train[columns], train["fault"])
test["fault"] = model.predict(test[columns])
test[["id", "fault"]].to_csv("/box/out/submission.csv", index=False)
