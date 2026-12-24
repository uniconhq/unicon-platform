import pandas as pd
import statsmodels.formula.api as smf

study = pd.read_csv("/data/input")
fit = smf.ols("y ~ x", data=study).fit()
print(f"{fit.params['Intercept']:.2f} {fit.params['x']:.2f} {fit.rsquared:.2f} {fit.predict(pd.DataFrame({'x': [6]}))[0]:.2f}")
