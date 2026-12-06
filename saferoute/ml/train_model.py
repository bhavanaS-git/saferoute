"""Trains the route-risk models. Run: python -m ml.train_model
TRAINING DATA IS SYNTHETIC (generated here from a transparent rule + noise) because no public,
per-route pedestrian-risk dataset for Bengaluru is bundled. Replace make_data() with real labelled
data when available. Hold-out metrics therefore measure fit to the synthetic rule, NOT real-world accuracy."""
import os
import joblib, numpy as np, pandas as pd
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.metrics import accuracy_score, mean_absolute_error
from sklearn.model_selection import train_test_split

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL_PATH = os.path.join(BASE, "ml", "model.joblib")
FEATURES = ["dark_frac", "poor_footpath_frac", "busy_frac", "accident_per_km", "hazard_per_km", "is_night"]

def to_class(score):
    return "green" if score <= 30 else "yellow" if score <= 60 else "red"

def make_data(n=6000, seed=42):
    rng = np.random.default_rng(seed)
    d = pd.DataFrame({
        "dark_frac": rng.beta(1.2, 2.5, n), "poor_footpath_frac": rng.beta(1.1, 3, n), "busy_frac": rng.beta(1, 2.5, n),
        "accident_per_km": rng.gamma(0.6, 0.7, n), "hazard_per_km": rng.gamma(0.8, 0.9, n), "is_night": rng.binomial(1, 0.4, n)})
    s = (35 * d.dark_frac * (1 + 0.6 * d.is_night) + 25 * d.poor_footpath_frac + 10 * d.busy_frac
         + 15 * d.accident_per_km * (1 + 0.2 * d.is_night) + 5 * d.hazard_per_km + rng.normal(0, 3, n))
    d["risk_score"] = s.clip(0, 100).round()
    d["risk_class"] = d.risk_score.map(to_class)
    return d

def train():
    d = make_data()
    d.to_csv(os.path.join(BASE, "data", "training_data_synthetic.csv"), index=False)
    Xtr, Xte, ytr, yte, ctr, cte = train_test_split(d[FEATURES], d.risk_score, d.risk_class, test_size=0.2, random_state=1)
    reg = RandomForestRegressor(n_estimators=150, min_samples_leaf=3, random_state=1, n_jobs=-1).fit(Xtr, ytr)
    clf = RandomForestClassifier(n_estimators=150, min_samples_leaf=3, random_state=1, n_jobs=-1).fit(Xtr, ctr)
    meta = {"model": "RandomForestRegressor + RandomForestClassifier (scikit-learn)",
            "training_data": "SYNTHETIC (rule-generated), 6000 rows",
            "holdout_mae_vs_synthetic": round(float(mean_absolute_error(yte, reg.predict(Xte))), 2),
            "holdout_accuracy_vs_synthetic": round(float(accuracy_score(cte, clf.predict(Xte))), 3)}
    joblib.dump({"reg": reg, "clf": clf, "meta": meta}, MODEL_PATH)
    return meta

if __name__ == "__main__":
    print(train())
