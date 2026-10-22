"""frontend/desktop_booking.py - the desktop app's "Book Service" window: choose a service centre (the customer's city first),
the services, a date and a time slot with the places left, see the cost estimate, and book it.
It uses the same backend code as the web app (slot capacity, estimate), straight from the database - no API needed."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QDate
from PySide6.QtWidgets import QComboBox, QDateEdit, QDialog, QDialogButtonBox, QFormLayout, QLabel, QVBoxLayout


def _centres_for(city: str) -> List[Dict[str, Any]]:
    """All active centres, the customer's own city first, then by name."""
    from backend.service_centers import list_centers
    want = str(city or "").strip().lower()
    return sorted(list_centers(), key=lambda c: (str(c.get("city", "")).lower() != want, str(c.get("city", "")), str(c.get("name", ""))))


def service_names() -> List[str]:
    from backend.service_extras import SERVICE_PRICES
    return [n for n in SERVICE_PRICES if n != "Other"]


class BookingDialog(QDialog):
    def __init__(self, parent: Any, user: Dict[str, Any]) -> None:
        super().__init__(parent)
        self.user = user
        self.setWindowTitle("Book a service")
        self.setMinimumWidth(520)
        self.centres = _centres_for(str(user.get("City", "")))
        self.centre_box = QComboBox()
        for c in self.centres:
            self.centre_box.addItem(f"{c.get('name', '')} - {c.get('city', '')}", c.get("id"))
        self.service_box = QComboBox()
        self.service_box.addItems(service_names())
        self.date_edit = QDateEdit(QDate.currentDate().addDays(1))
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setMinimumDate(QDate.currentDate())
        self.slot_box = QComboBox()
        self.info = QLabel("")
        self.info.setWordWrap(True)
        form = QFormLayout()
        form.addRow("Service centre", self.centre_box)
        form.addRow("Service", self.service_box)
        form.addRow("Date", self.date_edit)
        form.addRow("Time", self.slot_box)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        self.ok_button = buttons.button(QDialogButtonBox.Ok)
        self.ok_button.setText("Book")
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.info)
        layout.addWidget(buttons)
        for signal in (self.centre_box.currentIndexChanged, self.date_edit.dateChanged):
            signal.connect(self.refresh_slots)
        self.service_box.currentIndexChanged.connect(self.refresh_cost)
        self.refresh_slots()
        self.refresh_cost()

    # ---- helpers -------------------------------------------------
    def chosen_day(self) -> str:
        return self.date_edit.date().toString("yyyy-MM-dd")

    def refresh_slots(self) -> None:
        from backend.service_extras import slot_availability
        self.slot_box.clear()
        cid = self.centre_box.currentData()
        rows = slot_availability(int(cid), self.chosen_day()) if cid is not None else None
        for r in rows or []:
            label = f"{r['time']} - {r['left']} left" if r["left"] else f"{r['time']} - FULL"
            self.slot_box.addItem(label, r["time"])
            if not r["left"]:
                item = self.slot_box.model().item(self.slot_box.count() - 1)
                item.setEnabled(False)
        first_free = next((i for i, r in enumerate(rows or []) if r["left"]), -1)
        if first_free >= 0:
            self.slot_box.setCurrentIndex(first_free)
        self.ok_button.setEnabled(first_free >= 0)
        if rows and first_free < 0:
            self.info.setText("Every time slot is full on this day at this centre - pick another day or centre.")
        else:
            self.refresh_cost()

    def refresh_cost(self) -> None:
        from backend.service_extras import estimate_cost
        try:
            est = estimate_cost(self.service_box.currentText(), str(self.user.get("Risk Level") or "Low"))
            self.info.setText(f"Estimated cost: Rs {est['total_low']:,.0f} - Rs {est['total_high']:,.0f} (GST included). "
                              "An estimate only - the centre makes the final bill.")
        except Exception:
            self.info.setText("")

    def values(self) -> Dict[str, Any]:
        cid = self.centre_box.currentData()
        centre = next((c for c in self.centres if c.get("id") == cid), {})
        return {"center_id": cid, "center_name": centre.get("name", ""), "service_type": self.service_box.currentText(),
                "booking_date": self.chosen_day(), "booking_time": self.slot_box.currentData() or ""}

    def _accept(self) -> None:
        if self.centre_box.currentData() is None or not self.slot_box.currentData():
            return
        self.accept()


def make_booking(user: Dict[str, Any], v: Dict[str, Any]) -> Dict[str, Any]:
    """Saves the booking in the database (raises backend.booking.SlotFullError when the slot filled up meanwhile)."""
    from backend.booking import book_service
    return book_service(
        customer_name=str(user.get("Owner Name") or user.get("Customer Name") or "Unknown"),
        phone=str(user.get("Phone") or user.get("Phone Number") or ""),
        vehicle_model=str(user.get("Vehicle Model") or "Unknown Model"),
        company=str(user.get("Company") or ""),
        booking_date=v["booking_date"], booking_time=v["booking_time"], service_type=v["service_type"],
        dealer_name=v.get("center_name", ""), center_id=v.get("center_id"),
    )


def first_free_day(centre_id: int, start: Optional[date] = None) -> Optional[str]:
    """The first day (within 30) on which the centre has a free slot - handy for tests and defaults."""
    from backend.service_extras import slot_availability
    start = start or date.today() + timedelta(days=1)
    for i in range(30):
        day = (start + timedelta(days=i)).isoformat()
        rows = slot_availability(centre_id, day)
        if rows and any(r["left"] for r in rows):
            return day
    return None
