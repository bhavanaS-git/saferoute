import os
import joblib, numpy as np, pandas as pd
from ml.train_model import FEATURES, MODEL_PATH, train

LEVELS = [(30, "green", "Low risk", "Safe", "#22c55e"),
          (60, "yellow", "Moderate risk", "Moderate", "#facc15"),
          (100, "red", "High risk", "Danger", "#ef4444")]

def classify(score):
    for hi, level, label, badge, color in LEVELS:
        if score <= hi:
            return level, label, badge, color

class RiskModel:
    def __init__(self):
        if not os.path.exists(MODEL_PATH):
            train()
        b = joblib.load(MODEL_PATH)
        self.reg, self.clf, self.meta = b["reg"], b["clf"], b["meta"]

    def predict(self, feats):
        x = pd.DataFrame([[feats[k] for k in FEATURES]], columns=FEATURES)
        score = int(round(float(np.clip(self.reg.predict(x)[0], 0, 100))))
        conf = float(self.clf.predict_proba(x)[0].max())
        level, label, badge, color = classify(score)
        return {"score": score, "level": level, "label": label, "badge": badge, "color": color, "confidence": round(conf, 2)}
