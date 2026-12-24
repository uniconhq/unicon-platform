import pandas as pd
from sklearn.ensemble import RandomForestClassifier

train, test = pd.read_csv("/data/train.csv"), pd.read_csv("/data/test.csv")
columns = [name for name in train.columns if name.startswith("x")]
middle = train[columns].median()
model = RandomForestClassifier(200, min_samples_leaf=2, random_state=5)
model.fit(train[columns].fillna(middle), train["label"])
test["label"] = model.predict(test[columns].fillna(middle))
test[["id", "label"]].to_csv("/box/out/submission.csv", index=False)
