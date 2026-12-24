import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import SVC

train, test = pd.read_csv("/data/train.csv"), pd.read_csv("/data/test.csv")
columns = [name for name in train.columns if name.startswith("x")]
model = make_pipeline(SimpleImputer(strategy="median"), StandardScaler(), SVC(C=3))
model.fit(train[columns], train["label"])
test["label"] = model.predict(test[columns])
test[["id", "label"]].to_csv("/box/out/submission.csv", index=False)
