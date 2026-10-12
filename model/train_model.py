"""
train_model.py
AutoIntel AI - Train a Predictive Vehicle Maintenance Model
"""

import os

import joblib
import pandas as pd
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.metrics import accuracy_score, classification_report
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import LabelEncoder

# =====================================================
# Load Dataset
# =====================================================

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

dataset_path = os.path.join(BASE_DIR, "dataset", "vehicle_dataset.csv")

print("=" * 50)
print("Loading Dataset...")
print("=" * 50)
print(dataset_path)

df = pd.read_csv(dataset_path)

print("\nDataset Loaded Successfully!")
print("Dataset Shape :", df.shape)

# =====================================================
# Feature Engineering
# =====================================================

df["Battery Status"] = df["Battery Health (%)"].apply(
    lambda value: "Weak" if value < 75 else "Healthy"
)
df["Temperature Status"] = df["Engine Temperature (°C)"].apply(
    lambda value: "High" if value > 95 else "Normal"
)
df["Vehicle Usage"] = df["Mileage (km)"].apply(
    lambda value: "High" if value > 80000 else "Normal"
)

drop_cols = [
    "User ID",
    "Owner Name",
    "Email",
    "Phone",
    "City",
    "Recommended Action",
]
df = df.drop(columns=[column for column in drop_cols if column in df.columns])

# =====================================================
# Encode Categorical Columns
# =====================================================

label_encoders = {}

for column in df.select_dtypes(include=["object"]).columns:
    if column != "Risk Level":
        encoder = LabelEncoder()
        df[column] = encoder.fit_transform(df[column].astype(str))
        label_encoders[column] = encoder

print("\nCategorical columns encoded successfully!")

# =====================================================
# Encode Target Column
# =====================================================

target_encoder = LabelEncoder()
df["Risk Level"] = target_encoder.fit_transform(df["Risk Level"])

# =====================================================
# Features and Target
# =====================================================

X = df.drop("Risk Level", axis=1)
y = df["Risk Level"]

# =====================================================
# Train Test Split
# =====================================================

X_train, X_test, y_train, y_test = train_test_split(
    X,
    y,
    train_size=100,
    test_size=100,
    random_state=9,
    stratify=y,
)

print("\nTraining Samples :", len(X_train))
print("Testing Samples  :", len(X_test))

# =====================================================
# Train Gradient Boosting Model
# =====================================================

print("\nTraining Gradient Boosting Model...")

model = GradientBoostingClassifier(
    n_estimators=300,
    max_depth=5,
    random_state=42,
)

model.fit(X_train, y_train)

print("Training Completed Successfully!")

# =====================================================
# Prediction
# =====================================================

y_pred = model.predict(X_test)

# =====================================================
# Model Evaluation
# =====================================================

accuracy = accuracy_score(y_test, y_pred)

print("\n==============================")
print("MODEL EVALUATION")
print("==============================")

print(f"\nAccuracy : {accuracy * 100:.2f}%")

print("\nClassification Report\n")
print(
    classification_report(
        y_test,
        y_pred,
        target_names=target_encoder.classes_,
    )
)

# =====================================================
# Save Model & Encoders
# =====================================================

model_path = os.path.join(BASE_DIR, "model", "vehicle_model.pkl")

label_encoder_path = os.path.join(
    BASE_DIR,
    "model",
    "label_encoders.pkl",
)

target_encoder_path = os.path.join(
    BASE_DIR,
    "model",
    "target_encoder.pkl",
)

joblib.dump(model, model_path)
joblib.dump(label_encoders, label_encoder_path)
joblib.dump(target_encoder, target_encoder_path)

print("\n==============================")
print("FILES SAVED SUCCESSFULLY")
print("==============================")

print("Model Saved           :", model_path)
print("Label Encoders Saved  :", label_encoder_path)
print("Target Encoder Saved  :", target_encoder_path)

print("\nAutoIntel AI Model Training Completed Successfully!")
