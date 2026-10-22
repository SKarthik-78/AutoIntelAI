from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from typing import Optional
import sqlite3
from pathlib import Path
from datetime import datetime

# ============================================================
# AUTOINTEL AI - FASTAPI BACKEND
# ============================================================

app = FastAPI(
    title="AutoIntel AI API",
    version="1.0.0",
    description="AI-powered vehicle maintenance prediction backend"
)

# ============================================================
# PATHS
# ============================================================

PROJECT_ROOT = Path(__file__).resolve().parent.parent

DATABASE_DIR = PROJECT_ROOT / "database"
DATABASE_DIR.mkdir(exist_ok=True)

DATABASE_PATH = DATABASE_DIR / "autointel.db"

# ============================================================
# DATABASE
# ============================================================

def get_connection():
    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def initialize_database():

    connection = get_connection()
    cursor = connection.cursor()

    # -------------------------------
    # Customers table
    # -------------------------------

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS customers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,

            customer_name TEXT NOT NULL,
            email TEXT NOT NULL,
            phone TEXT NOT NULL,
            city TEXT,

            company TEXT,
            vehicle_model TEXT,

            vehicle_age INTEGER,
            mileage REAL,

            battery_health REAL,
            engine_temperature REAL,
            tire_pressure REAL,
            brake_wear REAL,
            fuel_efficiency REAL,

            service_history TEXT,

            insurance TEXT,
            warranty TEXT,

            predicted_issue TEXT,
            risk_level TEXT,
            recommended_action TEXT,

            created_at TEXT
        )
    """)

    # -------------------------------
    # Bookings table
    # -------------------------------

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS bookings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,

            customer_name TEXT NOT NULL,
            phone TEXT NOT NULL,

            vehicle_model TEXT,
            service_type TEXT,

            booking_date TEXT,
            booking_time TEXT,

            status TEXT DEFAULT 'Booked',

            created_at TEXT
        )
    """)

    connection.commit()
    connection.close()


initialize_database()

# ============================================================
# PYDANTIC MODELS
# ============================================================

class Customer(BaseModel):

    customer_name: str
    email: str
    phone: str
    city: Optional[str] = ""

    company: Optional[str] = ""
    vehicle_model: Optional[str] = ""

    vehicle_age: Optional[int] = 0
    mileage: Optional[float] = 0

    battery_health: Optional[float] = 100
    engine_temperature: Optional[float] = 90
    tire_pressure: Optional[float] = 32
    brake_wear: Optional[float] = 0
    fuel_efficiency: Optional[float] = 0

    service_history: Optional[str] = ""

    insurance: Optional[str] = ""
    warranty: Optional[str] = ""

    predicted_issue: Optional[str] = ""
    risk_level: Optional[str] = ""
    recommended_action: Optional[str] = ""


class PredictionRequest(BaseModel):

    company: str
    vehicle_model: str

    vehicle_age: int
    mileage: float

    battery_health: float
    engine_temperature: float
    tire_pressure: float

    brake_wear: float
    fuel_efficiency: float

    service_history: str


class ChatRequest(BaseModel):

    question: str


class BookingRequest(BaseModel):

    customer_name: str
    phone: str

    vehicle_model: str
    service_type: str

    booking_date: str
    booking_time: str


# ============================================================
# GET /
# ============================================================

@app.get("/")
def home():

    return {
        "message": "AutoIntel AI Backend Running",
        "version": "1.0.0",
        "docs": "/docs"
    }


# ============================================================
# GET /customers
# ============================================================

@app.get("/customers")
def get_customers():

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT *
        FROM customers
        ORDER BY id DESC
    """)

    customers = cursor.fetchall()

    connection.close()

    return [dict(customer) for customer in customers]


# ============================================================
# GET /customers/{customer_id}
# ============================================================

@app.get("/customers/{customer_id}")
def get_customer(customer_id: int):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT *
        FROM customers
        WHERE id = ?
    """, (customer_id,))

    customer = cursor.fetchone()

    connection.close()

    if customer is None:
        raise HTTPException(
            status_code=404,
            detail="Customer not found"
        )

    return dict(customer)


# ============================================================
# POST /customers
# ============================================================

@app.post("/customers")
def create_customer(customer: Customer):

    connection = get_connection()
    cursor = connection.cursor()

    created_at = datetime.now().isoformat()

    cursor.execute("""
        INSERT INTO customers (

            customer_name,
            email,
            phone,
            city,

            company,
            vehicle_model,

            vehicle_age,
            mileage,

            battery_health,
            engine_temperature,
            tire_pressure,
            brake_wear,
            fuel_efficiency,

            service_history,

            insurance,
            warranty,

            predicted_issue,
            risk_level,
            recommended_action,

            created_at

        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (

        customer.customer_name,
        str(customer.email),
        customer.phone,
        customer.city,

        customer.company,
        customer.vehicle_model,

        customer.vehicle_age,
        customer.mileage,

        customer.battery_health,
        customer.engine_temperature,
        customer.tire_pressure,
        customer.brake_wear,
        customer.fuel_efficiency,

        customer.service_history,

        customer.insurance,
        customer.warranty,

        customer.predicted_issue,
        customer.risk_level,
        customer.recommended_action,

        created_at
    ))

    connection.commit()

    customer_id = cursor.lastrowid

    connection.close()

    return {
        "message": "Customer Added Successfully",
        "customer_id": customer_id
    }


# ============================================================
# PUT /customers/{customer_id}
# ============================================================

@app.put("/customers/{customer_id}")
def update_customer(
    customer_id: int,
    customer: Customer
):

    connection = get_connection()
    cursor = connection.cursor()

    # Check customer

    cursor.execute(
        "SELECT id FROM customers WHERE id = ?",
        (customer_id,)
    )

    existing_customer = cursor.fetchone()

    if existing_customer is None:

        connection.close()

        raise HTTPException(
            status_code=404,
            detail="Customer not found"
        )

    cursor.execute("""
        UPDATE customers SET

            customer_name = ?,
            email = ?,
            phone = ?,
            city = ?,

            company = ?,
            vehicle_model = ?,

            vehicle_age = ?,
            mileage = ?,

            battery_health = ?,
            engine_temperature = ?,
            tire_pressure = ?,
            brake_wear = ?,
            fuel_efficiency = ?,

            service_history = ?,

            insurance = ?,
            warranty = ?,

            predicted_issue = ?,
            risk_level = ?,
            recommended_action = ?

        WHERE id = ?

    """, (

        customer.customer_name,
        str(customer.email),
        customer.phone,
        customer.city,

        customer.company,
        customer.vehicle_model,

        customer.vehicle_age,
        customer.mileage,

        customer.battery_health,
        customer.engine_temperature,
        customer.tire_pressure,
        customer.brake_wear,
        customer.fuel_efficiency,

        customer.service_history,

        customer.insurance,
        customer.warranty,

        customer.predicted_issue,
        customer.risk_level,
        customer.recommended_action,

        customer_id
    ))

    connection.commit()
    connection.close()

    return {
        "message": "Customer Updated Successfully",
        "customer_id": customer_id
    }


# ============================================================
# DELETE /customers/{customer_id}
# ============================================================

@app.delete("/customers/{customer_id}")
def delete_customer(customer_id: int):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute(
        "SELECT id FROM customers WHERE id = ?",
        (customer_id,)
    )

    customer = cursor.fetchone()

    if customer is None:

        connection.close()

        raise HTTPException(
            status_code=404,
            detail="Customer not found"
        )

    cursor.execute(
        "DELETE FROM customers WHERE id = ?",
        (customer_id,)
    )

    connection.commit()
    connection.close()

    return {
        "message": "Customer Deleted Successfully",
        "customer_id": customer_id
    }


# ============================================================
# POST /predict
# ============================================================

@app.post("/predict")
def predict_vehicle_issue(data: PredictionRequest):

    # --------------------------------------------------------
    # Basic rule-based prediction
    # --------------------------------------------------------
    # Later this can be replaced/extended with your trained
    # RandomForest model.
    # --------------------------------------------------------

    issues = []
    risk_score = 0

    # Brake

    if data.brake_wear >= 70:

        issues.append("Brake Wear")
        risk_score += 3

    elif data.brake_wear >= 50:

        issues.append("Brake Wear")
        risk_score += 2

    # Battery

    if data.battery_health < 50:

        issues.append("Battery Health")
        risk_score += 3

    elif data.battery_health < 70:

        issues.append("Battery Health")
        risk_score += 2

    # Engine temperature

    if data.engine_temperature >= 105:

        issues.append("Engine Overheating")
        risk_score += 3

    elif data.engine_temperature >= 95:

        issues.append("High Engine Temperature")
        risk_score += 2

    # Tire pressure

    if data.tire_pressure < 28 or data.tire_pressure > 36:

        issues.append("Tire Pressure")
        risk_score += 2

    # Mileage

    if data.mileage >= 100000:

        issues.append("High Mileage")
        risk_score += 2

    # Vehicle age

    if data.vehicle_age >= 10:

        issues.append("Vehicle Age")
        risk_score += 1

    # --------------------------------------------------------
    # Determine risk
    # --------------------------------------------------------

    if risk_score >= 6:

        risk_level = "High"

    elif risk_score >= 3:

        risk_level = "Medium"

    else:

        risk_level = "Low"

    # --------------------------------------------------------
    # Issue
    # --------------------------------------------------------

    if issues:

        predicted_issue = ", ".join(issues)

    else:

        predicted_issue = "No major issue detected"

    # --------------------------------------------------------
    # Recommendation
    # --------------------------------------------------------

    if risk_level == "High":

        recommended_action = (
            "Schedule vehicle inspection immediately."
        )

    elif risk_level == "Medium":

        recommended_action = (
            "Schedule vehicle inspection soon."
        )

    else:

        recommended_action = (
            "Continue regular maintenance."
        )

    return {

        "predicted_issue": predicted_issue,

        "risk_level": risk_level,

        "risk_score": risk_score,

        "recommended_action": recommended_action,

        "model_used": "AutoIntel AI Rule-Based Prediction"

    }


# ============================================================
# POST /chat
# ============================================================

@app.post("/chat")
def chat(request: ChatRequest):

    question = request.question.strip()

    if not question:

        raise HTTPException(
            status_code=400,
            detail="Question cannot be empty"
        )

    # --------------------------------------------------------
    # Basic AutoIntel AI assistant
    # --------------------------------------------------------
    # Qwen/Ollama can be connected here later.
    # --------------------------------------------------------

    question_lower = question.lower()

    if "brake" in question_lower:

        answer = (
            "Brake wear indicates the condition of your brake system. "
            "High brake wear may require brake pad inspection or replacement."
        )

    elif "battery" in question_lower:

        answer = (
            "Low battery health can cause starting problems and electrical "
            "issues. Consider checking the battery and charging system."
        )

    elif "tire" in question_lower or "tyre" in question_lower:

        answer = (
            "Incorrect tire pressure can affect safety, handling and fuel "
            "efficiency. Check the manufacturer's recommended tire pressure."
        )

    elif "engine" in question_lower:

        answer = (
            "High engine temperature may indicate cooling-system problems. "
            "Check coolant, radiator and cooling fan operation."
        )

    elif "maintenance" in question_lower:

        answer = (
            "Regular maintenance includes engine oil checks, brake "
            "inspection, tire pressure checks, battery checks and scheduled servicing."
        )

    else:

        answer = (
            "I am AutoIntel AI Assistant. I can help explain vehicle "
            "maintenance, battery health, brake wear, tire pressure, "
            "engine temperature and maintenance recommendations."
        )

    return {

        "question": question,

        "answer": answer,

        "assistant": "AutoIntel AI"

    }


# ============================================================
# POST /booking
# ============================================================

@app.post("/booking")
def create_booking(booking: BookingRequest):

    connection = get_connection()
    cursor = connection.cursor()

    created_at = datetime.now().isoformat()

    cursor.execute("""
        INSERT INTO bookings (

            customer_name,
            phone,

            vehicle_model,
            service_type,

            booking_date,
            booking_time,

            status,
            created_at

        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)

    """, (

        booking.customer_name,
        booking.phone,

        booking.vehicle_model,
        booking.service_type,

        booking.booking_date,
        booking.booking_time,

        "Booked",
        created_at

    ))

    connection.commit()

    booking_id = cursor.lastrowid

    connection.close()

    return {

        "message": "Service Booking Created Successfully",

        "booking_id": booking_id,

        "status": "Booked"

    }


# ============================================================
# GET /bookings
# ============================================================

@app.get("/bookings")
def get_bookings():

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT *
        FROM bookings
        ORDER BY id DESC
    """)

    bookings = cursor.fetchall()

    connection.close()

    return [dict(booking) for booking in bookings]


# ============================================================
# END
# ============================================================