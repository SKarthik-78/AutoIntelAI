from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pandas as pd
from PySide6.QtCore import QThread, QTimer, Qt, Signal, Slot
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
    QFileDialog,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CSV_PATH = PROJECT_ROOT / "dataset" / "vehicle_dataset.csv"

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from frontend.shared_logic import (  # noqa: E402
    generate_vehicle_report_pdf,
    predict_vehicle,
    save_booking,
)

# Optional backend integrations used by the sidebar actions below.
# Wrapped defensively so the desktop app still runs even if the
# backend package (or its dependencies, e.g. SQLAlchemy) isn't
# available in this environment.
try:
    from backend.customer import (
        add_customer as backend_add_customer,
        get_customers as backend_get_customers,
    )
except Exception:
    backend_add_customer = None
    backend_get_customers = None

try:
    from backend.access import filter_customers as backend_filter_customers, is_admin as backend_is_admin
    from backend.auth import login_user_limited as backend_login
except Exception:
    backend_filter_customers = None
    backend_is_admin = None
    backend_login = None

# dashboard.py's web app calls backend.chatbot.ask_ai; older builds exposed
# ask_llm instead. Accept either so the desktop assistant isn't silently dead.
try:
    from backend.chatbot import ask_llm as backend_ask_llm
except Exception:
    try:
        from backend.chatbot import ask_ai as backend_ask_llm
    except Exception:
        backend_ask_llm = None


def _db_record_to_legacy_schema(record: dict) -> dict:
    """Map a snake_case DB record (backend.customer / autointel.db) onto
    the capitalized-key schema that shared_logic.py's predict_vehicle,
    save_booking, and generate_vehicle_report_pdf all expect (the
    schema the original Excel/CSV dataset used). Keeps the desktop app
    on the same "single source of truth" prediction/report/booking
    logic as the Streamlit app, without duplicating it."""
    return {
        "User ID": record.get("id", ""),
        "Owner Name": record.get("customer_name", "N/A"),
        "Customer Name": record.get("customer_name", "N/A"),
        "Email": record.get("email", "N/A"),
        "Phone": record.get("phone", "N/A"),
        "City": record.get("city", "N/A"),
        "Company": record.get("company", "N/A"),
        "Vehicle Model": record.get("vehicle_model", "N/A"),
        "Vehicle Age (Years)": record.get("vehicle_age", 0),
        "Mileage (km)": record.get("mileage", 0),
        "Battery Health (%)": record.get("battery_health", 0),
        "Engine Temperature (°C)": record.get("engine_temperature", 0),
        "Tire Pressure (PSI)": record.get("tire_pressure", 0),
        "Brake Wear (%)": record.get("brake_wear", 0),
        "Fuel Efficiency (km/L)": record.get("fuel_efficiency", 0),
        "Service History": record.get("service_history", "Unknown"),
        "Predicted Issue": record.get("predicted_issue", "Unknown"),
        "Risk Level": record.get("risk_level", "Unknown"),
        "Recommended Action": record.get("recommended_action", "N/A"),
    }


class MetricCard(QFrame):
    def __init__(self, label: str, value: str = "--") -> None:
        super().__init__()
        self.setObjectName("metricCard")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        self.label = QLabel(label)
        self.label.setObjectName("metricLabel")
        self.value = QLabel(value)
        self.value.setObjectName("metricValue")
        layout.addWidget(self.label)
        layout.addWidget(self.value)

    def update_value(self, value: str) -> None:
        self.value.setText(value)


class AddCustomerDialog(QDialog):
    """Minimal add-customer form used by the desktop app's sidebar button."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add Customer")
        self.setMinimumWidth(360)

        layout = QFormLayout(self)

        self.name_input = QLineEdit()
        self.email_input = QLineEdit()
        self.phone_input = QLineEdit()
        self.city_input = QLineEdit()
        self.company_input = QComboBox()
        self.company_input.addItems(["BMW", "Mercedes-Benz"])
        self.model_input = QLineEdit("BMW X5")

        layout.addRow("Customer Name *", self.name_input)
        layout.addRow("Email *", self.email_input)
        layout.addRow("Phone", self.phone_input)
        layout.addRow("City", self.city_input)
        layout.addRow("Company", self.company_input)
        layout.addRow("Vehicle Model", self.model_input)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def data(self) -> dict[str, Any]:
        return {
            "customer_name": self.name_input.text().strip(),
            "email": self.email_input.text().strip(),
            "phone": self.phone_input.text().strip(),
            "city": self.city_input.text().strip(),
            "company": self.company_input.currentText(),
            "vehicle_model": self.model_input.text().strip() or "BMW X5",
            "vehicle_age": 3,
            "mileage": 45000,
            "battery_health": 85,
            "engine_temperature": 90,
            "tire_pressure": 32,
            "brake_wear": 20,
            "fuel_efficiency": 14.0,
            "service_history": "No History",
            "insurance": "Active",
            "warranty": "Available",
        }


class VoiceWorker(QThread):
    """Runs the hands-free wake-word loop off the GUI thread.

    Everything the loop reports is sent to the window through signals, so the
    widgets are only ever touched from the GUI thread.
    """

    state_changed = Signal(str)
    heard = Signal(str)
    replied = Signal(str, str)      # command, reply
    stopped = Signal(str)           # reason

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._loop = None

    def run(self) -> None:
        try:
            from voice.wake_word import VoiceLoop

            self._loop = VoiceLoop(
                on_state=self.state_changed.emit,
                on_heard=self.heard.emit,
                on_reply=self.replied.emit,
            )
            reason = self._loop.run()
        except Exception as exc:  # missing package etc. - report instead of crashing the app
            reason = f"Voice assistant could not start ({exc})."
        self.stopped.emit(reason)

    def request_stop(self) -> None:
        if self._loop is not None:
            self._loop.stop()


# --------------------------------------------------------------------------
# Role-based sign-in (same accounts, roles and MFA as the web dashboard)
# --------------------------------------------------------------------------
def desktop_login(username: str, password: str, otp: str = "") -> tuple[bool, Any]:
    """Authenticate for the desktop app. Returns (True, user_dict) or (False, message).

    The message "MFA_REQUIRED" means the account needs its 6-digit authenticator code.
    Uses the in-process backend (the desktop app shares autointel.db with the API).
    """
    username = (username or "").strip()
    if not username or not password:
        return False, "Enter your username and password."
    if backend_login is None:
        return False, "Sign-in is unavailable: backend package could not be loaded."
    try:
        ok, result = backend_login(username, password, (otp or "").strip() or None)
    except Exception as error:  # never crash the login dialog
        return False, f"Sign-in failed: {error}"
    if not ok:
        return False, str(result)
    return True, dict(result)


class LoginDialog(QDialog):
    """Username / password (+ authenticator code when the account has MFA)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("AutoIntel AI - Sign in")
        self.setMinimumWidth(360)
        self.user: dict[str, Any] | None = None
        layout = QVBoxLayout(self)
        title = QLabel("Sign in to AutoIntel AI")
        title.setStyleSheet("font-size: 18px; font-weight: bold;")
        layout.addWidget(title)
        form = QFormLayout()
        self.username_input = QLineEdit()
        self.password_input = QLineEdit()
        self.password_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.otp_input = QLineEdit()
        self.otp_input.setPlaceholderText("6-digit code")
        self.otp_input.setMaxLength(6)
        form.addRow("Username", self.username_input)
        form.addRow("Password", self.password_input)
        self.otp_label = QLabel("Authentication code")
        form.addRow(self.otp_label, self.otp_input)
        layout.addLayout(form)
        self.otp_label.hide()
        self.otp_input.hide()
        self.message = QLabel("")
        self.message.setWordWrap(True)
        self.message.setStyleSheet("color: #c0392b;")
        layout.addWidget(self.message)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Sign in")
        buttons.accepted.connect(self.attempt_login)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def attempt_login(self) -> None:
        ok, result = desktop_login(
            self.username_input.text(), self.password_input.text(), self.otp_input.text()
        )
        if ok:
            self.user = result
            self.accept()
            return
        if result == "MFA_REQUIRED":
            self.otp_label.show()
            self.otp_input.show()
            self.otp_input.setFocus()
            self.message.setText("Enter the 6-digit code from your authenticator app.")
            return
        self.message.setText(str(result))
        self.password_input.clear()


class AutoIntelWindow(QMainWindow):
    def __init__(self, user: dict[str, Any] | None = None) -> None:
        super().__init__()
        # user: the signed-in account (None = unrestricted legacy/test mode).
        self.user = user
        self.setWindowTitle("AutoIntel AI Dashboard" + (f" - {user['username']} ({user.get('role', 'customer')})" if user else ""))
        self.resize(1360, 860)
        self.records: list[dict[str, Any]] = []
        self.selected_user: dict[str, Any] | None = None
        self.prediction: tuple[str, str, str, float] = ("--", "--", "--", 0.0)
        self.sidebar_buttons: dict[str, QPushButton] = {}
        self.voice_worker: VoiceWorker | None = None
        self.load_records()
        self.build_ui()
        self.populate_customers()

    def load_records(self) -> None:
        """Load customer/vehicle records to display.

        Prefers the live database (backend.customer.get_customers,
        the same unified autointel.db the rest of the app uses) so
        anything added here or in the web app shows up in both
        places. Falls back to the legacy CSV dataset only if the
        backend module isn't available in this environment (e.g.
        SQLAlchemy missing), so the app still has something to show.
        """
        if backend_get_customers is not None:
            try:
                db_records = backend_get_customers()
                if self.user is not None and backend_filter_customers is not None:
                    # role-based access: customers only ever see their own vehicle(s)
                    db_records = backend_filter_customers(self.user, db_records)
                    self.records = [_db_record_to_legacy_schema(r) for r in db_records]
                    return
                if db_records:
                    self.records = [_db_record_to_legacy_schema(r) for r in db_records]
                    return
            except Exception as error:
                QMessageBox.warning(self, "Database Warning", f"Could not load from database: {error}")

        if self.user is not None and not (backend_is_admin and backend_is_admin(self.user)):
            return  # the legacy CSV holds everyone's data; only admins may see it
        if not CSV_PATH.exists():
            return
        try:
            self.records = pd.read_csv(CSV_PATH, encoding="utf-8").fillna("").to_dict(orient="records")
        except Exception as error:
            QMessageBox.critical(self, "Dataset Error", str(error))

    def build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(250)
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(22, 28, 22, 22)
        sidebar_layout.setSpacing(8)
        brand = QLabel("AutoIntel AI")
        brand.setObjectName("sidebarBrand")
        subtitle = QLabel("Predictive maintenance assistant")
        subtitle.setObjectName("sidebarSubtitle")
        sidebar_layout.addWidget(brand)
        sidebar_layout.addWidget(subtitle)
        sidebar_layout.addSpacing(24)

        # Each sidebar entry maps to a real handler below instead of
        # being a decorative, unconnected button.
        nav_actions = {
            "Dashboard": self.on_nav_dashboard,
            "Fleet alerts": self.on_nav_fleet_alerts,
            "Add customer": self.on_nav_add_customer,
            "Customer profile": self.on_nav_customer_profile,
            "AI assistant": self.on_nav_ai_assistant,
        }
        for label, handler in nav_actions.items():
            button = QPushButton(label)
            button.setObjectName("sidebarButton")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(handler)
            sidebar_layout.addWidget(button)
            self.sidebar_buttons[label] = button

        self.voice_button = QPushButton("Voice assistant: off")
        self.voice_button.setObjectName("sidebarButton")
        self.voice_button.setCheckable(True)
        self.voice_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.voice_button.toggled.connect(self.on_voice_toggled)
        sidebar_layout.addWidget(self.voice_button)
        self.voice_status = QLabel('Say "Hey AutoIntel" after turning it on')
        self.voice_status.setObjectName("voiceStatus")
        self.voice_status.setWordWrap(True)
        sidebar_layout.addWidget(self.voice_status)

        self.live_label = QLabel("Live telemetry: waiting for readings")
        self.live_label.setObjectName("voiceStatus")
        self.live_label.setWordWrap(True)
        sidebar_layout.addWidget(self.live_label)
        self.live_timer = QTimer(self)
        self.live_timer.timeout.connect(self.refresh_live_telemetry)
        self.live_timer.start(3000)

        self.theme_button = QPushButton("Theme: dark")
        self.theme_button.setObjectName("sidebarButton")
        self.theme_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.theme_button.clicked.connect(self.toggle_theme)
        sidebar_layout.addWidget(self.theme_button)

        sidebar_layout.addStretch()
        settings = QPushButton("Settings")
        settings.setObjectName("sidebarButton")
        settings.clicked.connect(self.on_nav_settings)
        sidebar_layout.addWidget(settings)
        logout = QPushButton("Logout")
        logout.setObjectName("sidebarButton")
        logout.clicked.connect(self.close)
        sidebar_layout.addWidget(logout)
        root_layout.addWidget(sidebar)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(42, 30, 42, 48)
        content_layout.setSpacing(20)
        scroll.setWidget(content)
        root_layout.addWidget(scroll, 1)

        header = QFrame()
        header.setObjectName("headerCard")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(22, 18, 22, 18)
        heading_box = QVBoxLayout()
        title = QLabel("AutoIntel AI")
        title.setObjectName("appTitle")
        heading_box.addWidget(title)
        heading_box.addWidget(QLabel("Predictive Vehicle Maintenance Assistant"))
        header_layout.addLayout(heading_box)
        header_layout.addStretch()
        header_layout.addWidget(self.status_pill("System Online", "#20c997"))
        header_layout.addWidget(self.status_pill("AI Ready", "#4f7cff"))
        content_layout.addWidget(header)

        title_row = QHBoxLayout()
        page_title = QLabel("Vehicle Dashboard")
        page_title.setObjectName("pageTitle")
        title_row.addWidget(page_title)
        title_row.addStretch()
        content_layout.addLayout(title_row)

        search_card = QFrame()
        search_card.setObjectName("searchCard")
        search_layout = QGridLayout(search_card)
        search_layout.setContentsMargins(22, 18, 22, 18)
        search_layout.addWidget(QLabel("Search customer or vehicle"), 0, 0, 1, 2)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Type a name, vehicle model, or company")
        self.search_input.textChanged.connect(self.filter_customers)
        search_layout.addWidget(self.search_input, 1, 0)
        self.customer_combo = QComboBox()
        self.customer_combo.currentIndexChanged.connect(self.select_customer)
        search_layout.addWidget(self.customer_combo, 1, 1)
        content_layout.addWidget(search_card)

        self.empty_state = QLabel("Select a customer to view vehicle details.")
        self.empty_state.setObjectName("emptyState")
        self.empty_state.setAlignment(Qt.AlignmentFlag.AlignCenter)
        content_layout.addWidget(self.empty_state)

        self.vehicle_card = QFrame()
        self.vehicle_card.setObjectName("vehicleCard")
        vehicle_layout = QVBoxLayout(self.vehicle_card)
        vehicle_layout.setContentsMargins(24, 22, 24, 22)
        self.vehicle_name = QLabel("No customer selected")
        self.vehicle_name.setObjectName("vehicleName")
        self.vehicle_meta = QLabel("Choose a customer above")
        self.vehicle_meta.setObjectName("vehicleMeta")
        self.risk_label = QLabel("Risk: --")
        self.risk_label.setObjectName("riskLabel")
        vehicle_layout.addWidget(QLabel("SELECTED VEHICLE"))
        vehicle_layout.addWidget(self.vehicle_name)
        vehicle_layout.addWidget(self.vehicle_meta)
        vehicle_layout.addWidget(self.risk_label)
        content_layout.addWidget(self.vehicle_card)

        metrics_layout = QGridLayout()
        self.metric_cards = {
            "battery": MetricCard("Battery Health"),
            "mileage": MetricCard("Mileage"),
            "brake": MetricCard("Brake Wear"),
            "engine": MetricCard("Engine Temperature"),
        }
        for index, card in enumerate(self.metric_cards.values()):
            metrics_layout.addWidget(card, 0, index)
        content_layout.addLayout(metrics_layout)

        actions = QHBoxLayout()
        self.profile_button = QPushButton("View Profile")
        self.book_button = QPushButton("Book Service")
        self.report_button = QPushButton("Download Report")
        self.profile_button.clicked.connect(self.show_profile)
        self.book_button.clicked.connect(self.book_service)
        self.report_button.clicked.connect(self.download_report)
        for button in (self.profile_button, self.book_button, self.report_button):
            button.setEnabled(False)
            actions.addWidget(button)
        content_layout.addLayout(actions)

        diagnosis = QFrame()
        diagnosis.setObjectName("diagnosisCard")
        diagnosis_layout = QVBoxLayout(diagnosis)
        diagnosis_layout.setContentsMargins(22, 18, 22, 18)
        diagnosis_layout.addWidget(QLabel("AI DIAGNOSIS"))
        self.issue_label = QLabel("Predicted issue: --")
        self.action_label = QLabel("Recommended action: --")
        self.confidence_label = QLabel("AI confidence: --")
        diagnosis_layout.addWidget(self.issue_label)
        diagnosis_layout.addWidget(self.action_label)
        diagnosis_layout.addWidget(self.confidence_label)
        content_layout.addWidget(diagnosis)

    @staticmethod
    def status_pill(text: str, color: str) -> QLabel:
        label = QLabel(f"●  {text}")
        label.setStyleSheet(f"color: {color}; font-weight: 700; padding: 8px 12px;")
        return label

    def populate_customers(self, records: list[dict[str, Any]] | None = None) -> None:
        records = self.records if records is None else records
        self.customer_combo.blockSignals(True)
        self.customer_combo.clear()
        self.customer_combo.addItem("-- Select a customer --", None)
        for record in records:
            name = record.get("Owner Name") or record.get("Customer Name") or "Customer"
            vehicle = record.get("Vehicle Model", "Vehicle")
            company = record.get("Company", "")
            self.customer_combo.addItem(f"{name} | {vehicle} | {company}", record)
        self.customer_combo.blockSignals(False)
        self.clear_selection()

    def filter_customers(self, text: str) -> None:
        query = text.strip().lower()
        if not query:
            self.populate_customers()
            return
        matches = [
            record for record in self.records
            if any(query in str(record.get(field, "")).lower() for field in ("Owner Name", "Customer Name", "Vehicle Model", "Company", "City"))
        ]
        self.populate_customers(matches)

    def select_customer(self, index: int) -> None:
        record = self.customer_combo.itemData(index)
        if not isinstance(record, dict):
            self.clear_selection()
            return
        self.selected_user = record
        self.prediction = predict_vehicle(record)
        issue, risk, action, confidence = self.prediction
        name = record.get("Owner Name") or record.get("Customer Name") or "Customer"
        vehicle = record.get("Vehicle Model", "Vehicle")
        company = record.get("Company", "")
        self.empty_state.hide()
        self.vehicle_card.show()
        self.vehicle_name.setText(name)
        self.vehicle_meta.setText(f"{vehicle}  |  {company}")
        self.risk_label.setText(f"Risk: {risk}")
        self.metric_cards["battery"].update_value(f"{record.get('Battery Health (%)', '--')}%")
        self.metric_cards["mileage"].update_value(f"{record.get('Mileage (km)', '--')} km")
        self.metric_cards["brake"].update_value(f"{record.get('Brake Wear (%)', '--')}%")
        self.metric_cards["engine"].update_value(f"{record.get('Engine Temperature (°C)', '--')} °C")
        self.issue_label.setText(f"Predicted issue: {issue}")
        self.action_label.setText(f"Recommended action: {action}")
        self.confidence_label.setText(f"AI confidence: {confidence:.1f}%")
        for button in (self.profile_button, self.book_button, self.report_button):
            button.setEnabled(True)

    def clear_selection(self) -> None:
        self.selected_user = None
        self.prediction = ("--", "--", "--", 0.0)
        self.empty_state.show()
        self.vehicle_card.hide()
        self.issue_label.setText("Predicted issue: --")
        self.action_label.setText("Recommended action: --")
        self.confidence_label.setText("AI confidence: --")
        for card in self.metric_cards.values():
            card.update_value("--")
        for button in (self.profile_button, self.book_button, self.report_button):
            button.setEnabled(False)

    def show_profile(self) -> None:
        if self.selected_user is None:
            return
        name = self.selected_user.get("Owner Name") or self.selected_user.get("Customer Name") or "Customer"
        details = "\n".join(
            f"{label}: {self.selected_user.get(key, 'N/A')}"
            for label, key in (("Email", "Email"), ("Phone", "Phone"), ("City", "City"), ("Service history", "Service History"))
        )
        QMessageBox.information(self, f"{name} - Customer Profile", details)

    def book_service(self) -> None:
        if self.selected_user is None:
            return
        try:
            from frontend.desktop_booking import BookingDialog, make_booking
        except Exception:    # the booking window needs the backend code; without it keep the quick booking
            booking = save_booking(self.selected_user, note="Requested from PySide6 dashboard")
            QMessageBox.information(self, "Service Booked", f"Booking ID: {booking['booking_id']}")
            return
        dialog = BookingDialog(self, self.selected_user)
        if dialog.exec() != QDialog.Accepted:
            return
        values = dialog.values()
        try:
            booking = make_booking(self.selected_user, values)
        except Exception as exc:     # e.g. the slot filled up while the window was open
            QMessageBox.warning(self, "Booking not saved", str(exc))
            return
        QMessageBox.information(
            self, "Service Booked",
            f"Booking #{booking.get('id')} confirmed\n{values['service_type']}\n{values['center_name']}\n"
            f"{values['booking_date']} at {values['booking_time']}")

    def download_report(self) -> None:
        if self.selected_user is None:
            return
        issue, risk, action, confidence = self.prediction
        report = generate_vehicle_report_pdf(self.selected_user, issue, risk, action, confidence)
        if not report:
            QMessageBox.warning(self, "Report Unavailable", "PDF generation is not available.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save Vehicle Report", "AutoIntel_Report.pdf", "PDF files (*.pdf)")
        if path:
            Path(path).write_bytes(report)
            QMessageBox.information(self, "Report Saved", f"Saved to {path}")

    # ------------------------------------------------------------
    # Sidebar navigation handlers (previously unconnected)
    # ------------------------------------------------------------
    def on_nav_dashboard(self) -> None:
        """Scroll/keep focus on the main dashboard view."""
        self.search_input.setFocus()

    def on_nav_fleet_alerts(self) -> None:
        if not self.records:
            QMessageBox.information(self, "Fleet Alerts", "No vehicle records loaded.")
            return
        alerts: list[str] = []
        for record in self.records:
            try:
                _, risk, _, _ = predict_vehicle(record)
            except Exception:
                continue
            if risk in ("High", "Medium"):
                name = record.get("Owner Name") or record.get("Customer Name") or "Customer"
                vehicle = record.get("Vehicle Model", "Vehicle")
                alerts.append(f"[{risk}] {name} - {vehicle}")
            if len(alerts) >= 25:
                alerts.append("... more alerts truncated ...")
                break
        message = "\n".join(alerts) if alerts else "No high or medium risk vehicles detected."
        QMessageBox.information(self, "Fleet Alerts", message)

    def on_nav_add_customer(self) -> None:
        dialog = AddCustomerDialog(self)
        if dialog.exec() != QDialog.Accepted:
            return
        data = dialog.data()
        if not data["customer_name"] or not data["email"]:
            QMessageBox.warning(self, "Add Customer", "Customer name and email are required.")
            return
        if backend_add_customer is None:
            QMessageBox.warning(
                self,
                "Add Customer",
                "The backend database module is unavailable in this environment, "
                "so the new customer could not be saved. Use the web app instead.",
            )
            return
        try:
            backend_add_customer(data)
            QMessageBox.information(self, "Add Customer", f"Customer '{data['customer_name']}' saved.")
            # Refresh so the new customer actually shows up in the
            # search box / dropdown right away instead of only after
            # a restart (and previously: never, since records used to
            # be read from a CSV that add_customer never touched).
            self.load_records()
            self.populate_customers()
        except Exception as exc:
            QMessageBox.critical(self, "Add Customer", f"Failed to save customer: {exc}")

    def on_nav_customer_profile(self) -> None:
        if self.selected_user is None:
            QMessageBox.information(self, "Customer Profile", "Select a customer from the dropdown first.")
            return
        self.show_profile()

    def on_nav_ai_assistant(self) -> None:
        question, ok = QInputDialog.getText(self, "AI Assistant", "Ask a vehicle maintenance question:")
        if not ok or not question.strip():
            return
        if backend_ask_llm is not None:
            try:
                answer = backend_ask_llm(question.strip())
            except Exception as exc:
                answer = f"AI assistant is unavailable right now ({exc})."
        else:
            answer = "AI assistant backend is not available in this environment."
        QMessageBox.information(self, "AI Assistant", answer)

    # ---- voice assistant (signal / slot wiring) -------------------------
    def refresh_live_telemetry(self) -> None:
        """Show the newest sensor reading (polls the shared database every 3 s; role-aware)."""
        try:
            from backend.telemetry import latest
            rows = latest(50)
            if self.user and (self.user.get("role") or "customer") != "admin":
                mine = {int(r.get("User ID") or 0) for r in self.records}
                rows = [r for r in rows if int(r["customer_id"]) in mine]
            if not rows:
                self.live_label.setText("Live telemetry: waiting for readings")
                return
            r = rows[0]
            stamp = str(r.get("created_at") or "")[11:19]
            self.live_label.setText(
                f"Live: {r.get('vehicle') or 'vehicle'} - battery {r.get('battery_health')}%, "
                f"engine {r.get('engine_temperature')}°C, risk {r.get('risk_level')} ({stamp})")
        except Exception:
            self.live_label.setText("Live telemetry: unavailable")

    def toggle_theme(self) -> None:
        """Switch the whole app between the dark and light stylesheet."""
        self._light = not getattr(self, "_light", False)
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(LIGHT_STYLE if self._light else APP_STYLE)
        self.theme_button.setText("Theme: light" if self._light else "Theme: dark")

    def on_voice_toggled(self, on: bool) -> None:
        if on:
            self.start_voice()
        else:
            self.stop_voice()

    def start_voice(self) -> None:
        if self.voice_worker is not None and self.voice_worker.isRunning():
            return
        worker = VoiceWorker(self)
        worker.state_changed.connect(self.on_voice_state)
        worker.heard.connect(self.on_voice_heard)
        worker.replied.connect(self.on_voice_reply)
        worker.stopped.connect(self.on_voice_stopped)
        self.voice_worker = worker
        self.voice_button.setText("Voice assistant: on")
        self.voice_status.setText("Starting...")
        worker.start()

    def stop_voice(self, wait_ms: int = 4000) -> None:
        worker = self.voice_worker
        if worker is not None and worker.isRunning():
            worker.request_stop()
            worker.wait(wait_ms)

    @Slot(str)
    def on_voice_state(self, state: str) -> None:
        self.voice_status.setText(state.capitalize())

    @Slot(str)
    def on_voice_heard(self, text: str) -> None:
        self.voice_status.setText(f'Heard: "{text}"')

    @Slot(str, str)
    def on_voice_reply(self, command: str, reply: str) -> None:
        """Run the screen action that matches the spoken command."""
        c = command.lower()
        if "book" in c:
            self.book_service()
        elif any(w in c for w in ("alert", "notification")):
            self.on_nav_fleet_alerts()
        elif any(w in c for w in ("exit", "quit", "close")):
            self.close()
            return
        self.voice_status.setText(reply[:140])

    @Slot(str)
    def on_voice_stopped(self, reason: str) -> None:
        self.voice_button.blockSignals(True)
        self.voice_button.setChecked(False)
        self.voice_button.blockSignals(False)
        self.voice_button.setText("Voice assistant: off")
        self.voice_status.setText(reason or "Stopped")

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        self.stop_voice()
        super().closeEvent(event)

    def on_nav_settings(self) -> None:
        try:
            from frontend.desktop_settings import SettingsDialog
            if SettingsDialog is not None:
                SettingsDialog(self).exec()
                return
        except Exception:
            pass
        QMessageBox.information(
            self,
            "Settings",
            "Full settings (language, voice, AI model) are managed in the AutoIntel AI web app.",
        )


APP_STYLE = """
QMainWindow { background: #0b1023; }
QWidget { color: #e8eaed; font-family: 'Bookman Old Style', 'Bookman', 'Georgia', serif; font-size: 14px; }
#sidebar { background: #202124; }
#sidebarBrand { color: #ffffff; font-size: 24px; font-weight: 700; }
#sidebarSubtitle { color: #bdc1c6; font-size: 12px; }
#sidebarButton { border: 0; border-radius: 22px; padding: 12px 14px; text-align: left; color: #e8eaed; }
#sidebarButton:hover { background: #0b57d0; }
#headerCard, #searchCard, #metricCard, #diagnosisCard { background: #161b22; border: 1px solid #2a3038; border-radius: 16px; }
#headerCard { min-height: 72px; }
#appTitle { color: #ffffff; font-size: 24px; font-weight: 700; }
#pageTitle { color: #ffffff; font-size: 36px; font-weight: 700; }
#searchCard { background: #142b59; }
QLineEdit, QComboBox { background: #141b29; border: 1px solid #46536a; border-radius: 9px; padding: 11px; color: #ffffff; }
QComboBox QAbstractItemView { background: #161b22; color: #ffffff; selection-background-color: #0b57d0; }
#emptyState { color: #9ca3af; padding: 26px; }
#vehicleCard { background: #182f6d; border: 1px solid #3458a8; border-radius: 20px; padding: 6px; }
#vehicleName { color: #ffffff; font-size: 32px; font-weight: 700; }
#vehicleMeta { color: #cbd5e1; font-size: 17px; }
#riskLabel { color: #fbbf24; font-weight: 700; padding: 8px 0; }
#metricLabel { color: #9ca3af; }
#metricValue { color: #ffffff; font-size: 27px; font-weight: 700; }
#diagnosisCard QLabel { color: #e8eaed; padding: 3px 0; }
QPushButton { background: #315cf5; border: 0; border-radius: 9px; padding: 12px 18px; color: #ffffff; font-weight: 600; }
QPushButton:hover { background: #4f46c5; }
QPushButton:disabled { background: #30343b; color: #777f8a; }
QScrollArea { border: 0; }
#voiceStatus { color: #9ca3af; font-size: 12px; padding: 2px 14px; }
#sidebarButton:checked { background: #0b57d0; }
QMessageBox, QInputDialog, QFileDialog { background: #161b22; }
QDialog { background: #161b22; }
QDialog QLabel, QMessageBox QLabel { color: #e8eaed; }
QDialogButtonBox QPushButton, QMessageBox QPushButton { min-width: 80px; }
QToolTip { background: #202124; color: #ffffff; border: 1px solid #46536a; }
"""


_LIGHT_SWAP = {
    "#0b1023": "#eef2fb", "#e8eaed": "#1f2937", "#202124": "#ffffff", "#bdc1c6": "#475569",
    "#161b22": "#ffffff", "#2a3038": "#d5dbe8", "#142b59": "#dbe7ff", "#141b29": "#f3f5fa",
    "#46536a": "#b8c2d6", "#182f6d": "#e3ecff", "#3458a8": "#9db8ee", "#cbd5e1": "#334155",
    "#9ca3af": "#64748b", "#30343b": "#e2e8f0", "#777f8a": "#94a3b8", "#ffffff": "#0f172a",
    "#fbbf24": "#b45309",
}


def _make_light_style(dark: str) -> str:
    import re
    return re.sub(r"#[0-9a-fA-F]{6}", lambda m: _LIGHT_SWAP.get(m.group(0).lower(), m.group(0)), dark)


LIGHT_STYLE = _make_light_style(APP_STYLE)


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("AutoIntel AI")
    app.setFont(QFont("Bookman Old Style", 10))
    app.setStyleSheet(APP_STYLE)
    dialog = LoginDialog()
    if dialog.exec() != QDialog.DialogCode.Accepted or dialog.user is None:
        return 0
    window = AutoIntelWindow(user=dialog.user)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())