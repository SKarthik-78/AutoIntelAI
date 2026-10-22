"""AutoIntel AI - service centres (workshops) a customer can choose when booking.

The list lives in the database (table service_centers) so an administrator can add, edit and switch centres off.
A first run is filled with SAMPLE centres, two per city of the demo data; their names are made up and the map
position is only the middle of the locality. Replace them with your real workshops from the dashboard.
"""
from typing import Any, Dict, List, Optional

from sqlalchemy import func

from backend.database import SessionLocal
from backend.models import Booking, ServiceCenter

# (city, area, latitude, longitude): approximate middle of the locality, used only for the map link
_SAMPLE = [
    ("Bengaluru", "Koramangala", 12.9352, 77.6245), ("Bengaluru", "Whitefield", 12.9698, 77.7500),
    ("Hyderabad", "Gachibowli", 17.4401, 78.3489), ("Hyderabad", "Banjara Hills", 17.4126, 78.4482),
    ("Chennai", "Adyar", 13.0012, 80.2565), ("Chennai", "Anna Nagar", 13.0850, 80.2101),
    ("Jaipur", "Malviya Nagar", 26.8548, 75.8243), ("Jaipur", "Vaishali Nagar", 26.9124, 75.7270),
    ("Pune", "Kothrud", 18.5074, 73.8077), ("Pune", "Hinjewadi", 18.5912, 73.7389),
    ("Mumbai", "Andheri East", 19.1136, 72.8697), ("Mumbai", "Powai", 19.1176, 72.9060),
    ("Delhi", "Saket", 28.5245, 77.2066), ("Delhi", "Rohini", 28.7380, 77.0822),
    ("Kolkata", "Salt Lake", 22.5800, 88.4150), ("Kolkata", "Park Street", 22.5535, 88.3520),
    ("Ahmedabad", "Satellite", 23.0300, 72.5100), ("Ahmedabad", "Navrangpura", 23.0395, 72.5600),
    ("Visakhapatnam", "MVP Colony", 17.7420, 83.3320), ("Visakhapatnam", "Gajuwaka", 17.6868, 83.2185),
    ("Lucknow", "Gomti Nagar", 26.8500, 81.0000), ("Lucknow", "Alambagh", 26.8100, 80.9000),
    ("Kanpur", "Kakadeo", 26.4600, 80.3000), ("Kanpur", "Swaroop Nagar", 26.4800, 80.3300),
    ("Chandigarh", "Sector 17", 30.7410, 76.7830), ("Chandigarh", "Industrial Area Phase 1", 30.7050, 76.8010),
    ("Ludhiana", "Model Town", 30.9010, 75.8300), ("Ludhiana", "Ferozepur Road", 30.9000, 75.8000),
    ("Amritsar", "Ranjit Avenue", 31.6450, 74.8600), ("Amritsar", "Majitha Road", 31.6600, 74.9000),
    ("Gurugram", "Sector 29", 28.4600, 77.0600), ("Gurugram", "Udyog Vihar", 28.5000, 77.0800),
    ("Noida", "Sector 62", 28.6270, 77.3650), ("Noida", "Sector 18", 28.5700, 77.3200),
    ("Ghaziabad", "Indirapuram", 28.6400, 77.3700), ("Ghaziabad", "Raj Nagar", 28.6700, 77.4400),
    ("Dehradun", "Rajpur Road", 30.3500, 78.0600), ("Dehradun", "ISBT Road", 30.2900, 78.0400),
    ("Shimla", "Sanjauli", 31.1000, 77.2000), ("Jammu", "Gandhi Nagar", 32.7100, 74.8500),
    ("Srinagar", "Rajbagh", 34.0700, 74.8300), ("Agra", "Sanjay Place", 27.1950, 78.0100),
    ("Varanasi", "Sigra", 25.3200, 82.9800), ("Prayagraj", "Civil Lines", 25.4500, 81.8300),
    ("Patna", "Boring Road", 25.6100, 85.1200), ("Patna", "Kankarbagh", 25.5900, 85.1600),
    ("Ranchi", "Lalpur", 23.3600, 85.3200), ("Jamshedpur", "Bistupur", 22.7900, 86.1800),
    ("Bhubaneswar", "Saheed Nagar", 20.2900, 85.8500), ("Bhubaneswar", "Patia", 20.3500, 85.8200),
    ("Cuttack", "Badambadi", 20.4700, 85.8800), ("Guwahati", "Beltola", 26.1200, 91.8000),
    ("Guwahati", "Ganeshguri", 26.1500, 91.7800), ("Siliguri", "Sevoke Road", 26.7200, 88.4300),
    ("Gangtok", "Tadong", 27.3200, 88.6100), ("Imphal", "Thangal Bazar", 24.8100, 93.9400),
    ("Surat", "Adajan", 21.1950, 72.7900), ("Surat", "Vesu", 21.1400, 72.7700),
    ("Vadodara", "Alkapuri", 22.3100, 73.1700), ("Vadodara", "Makarpura", 22.2500, 73.1900),
    ("Rajkot", "Kalawad Road", 22.2900, 70.7600), ("Gandhinagar", "Sector 11", 23.2200, 72.6500),
    ("Nagpur", "Sitabuldi", 21.1400, 79.0800), ("Nagpur", "Wardha Road", 21.1000, 79.0600),
    ("Nashik", "College Road", 20.0000, 73.7600), ("Aurangabad", "Cidco", 19.8700, 75.3500),
    ("Thane", "Ghodbunder Road", 19.2500, 72.9700), ("Navi Mumbai", "Vashi", 19.0770, 72.9980),
    ("Kolhapur", "Tarabai Park", 16.7000, 74.2300), ("Indore", "Vijay Nagar", 22.7500, 75.8900),
    ("Indore", "Palasia", 22.7240, 75.8830), ("Bhopal", "MP Nagar", 23.2300, 77.4300),
    ("Bhopal", "Arera Colony", 23.2100, 77.4300), ("Jabalpur", "Napier Town", 23.1700, 79.9400),
    ("Gwalior", "City Centre", 26.2200, 78.1800), ("Raipur", "Shankar Nagar", 21.2400, 81.6500),
    ("Bilaspur", "Vyapar Vihar", 22.0800, 82.1500), ("Jodhpur", "Paota", 26.2900, 73.0200),
    ("Udaipur", "Hiran Magri", 24.5700, 73.7100), ("Kota", "Talwandi", 25.1400, 75.8500),
    ("Ajmer", "Vaishali Nagar", 26.4500, 74.6300), ("Bikaner", "Sadul Ganj", 28.0200, 73.3100),
    ("Coimbatore", "RS Puram", 11.0100, 76.9500), ("Coimbatore", "Peelamedu", 11.0200, 77.0000),
    ("Madurai", "KK Nagar", 9.9300, 78.1500), ("Tiruchirappalli", "Thillai Nagar", 10.8200, 78.6900),
    ("Salem", "Fairlands", 11.6700, 78.1500), ("Tiruppur", "Avinashi Road", 11.1100, 77.3400),
    ("Vellore", "Katpadi", 12.9700, 79.1400), ("Puducherry", "Lawspet", 11.9600, 79.8100),
    ("Kochi", "Edappally", 10.0250, 76.3080), ("Kochi", "Kakkanad", 10.0100, 76.3500),
    ("Thiruvananthapuram", "Kazhakkoottam", 8.5700, 76.8700), ("Kozhikode", "Mavoor Road", 11.2600, 75.7800),
    ("Thrissur", "Ollur", 10.4800, 76.2300), ("Kollam", "Chinnakada", 8.8900, 76.5900),
    ("Mysuru", "Vijayanagar", 12.3300, 76.6200), ("Mangaluru", "Kadri", 12.8900, 74.8500),
    ("Hubballi", "Vidyanagar", 15.3600, 75.1200), ("Belagavi", "Tilakwadi", 15.8400, 74.5000),
    ("Vijayawada", "Benz Circle", 16.5000, 80.6500), ("Vijayawada", "Governorpet", 16.5100, 80.6200),
    ("Guntur", "Brodipet", 16.3000, 80.4400), ("Tirupati", "Renigunta Road", 13.6300, 79.4200),
    ("Nellore", "Stonehousepeta", 14.4400, 79.9800), ("Warangal", "Hanamkonda", 18.0000, 79.5800),
    ("Karimnagar", "Mukarampura", 18.4400, 79.1300), ("Secunderabad", "Begumpet", 17.4400, 78.4700),
    ("Panaji", "Porvorim", 15.5300, 73.8200), ("Margao", "Fatorda", 15.2700, 73.9600),
    ("Port Blair", "Aberdeen Bazaar", 11.6700, 92.7400),
]



def map_url(lat: Optional[float], lon: Optional[float]) -> str:
    if lat is None or lon is None:
        return ""
    return f"https://www.openstreetmap.org/?mlat={lat}&mlon={lon}#map=15/{lat}/{lon}"


def to_dict(c: ServiceCenter) -> Dict[str, Any]:
    place = ", ".join(x for x in (c.area, c.city) if x)
    return {
        "id": c.id, "name": c.name, "city": c.city, "area": c.area or "", "address": c.address or place,
        "phone": c.phone or "", "brands": c.brands or "", "latitude": c.latitude, "longitude": c.longitude,
        "active": bool(c.active), "capacity": int(c.capacity or 3), "map_url": map_url(c.latitude, c.longitude),
        "label": f"{c.name} - {place}",
    }


def seed_default_centers() -> int:
    """Add every sample centre that is not in the table yet (matched by name + city), so an older database that
    already has the first 20 also gets the rest. Existing rows, including ones an admin switched off or edited,
    are never changed. Returns how many were added."""
    db = SessionLocal()
    try:
        have = {(str(n).lower(), str(c).lower()) for n, c in db.query(ServiceCenter.name, ServiceCenter.city).all()}
        added = 0
        for city, area, lat, lon in _SAMPLE:
            name = f"AutoIntel Service Hub {area}"
            if (name.lower(), city.lower()) in have:
                continue
            db.add(ServiceCenter(name=name, city=city, area=area, address=f"{area}, {city}",
                                 latitude=lat, longitude=lon, active=True))
            added += 1
        if added:
            db.commit()
        return added
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _ensure_table_and_seed() -> None:
    """The dashboard may read centres before the API has ever started with this version: create the table and the
    sample centres here so the booking form is never empty on a first run."""
    from backend.database import init_db
    init_db()


_TOPPED_UP = False


def list_centers(city: str = "", company: str = "", include_inactive: bool = False) -> List[Dict[str, Any]]:
    global _TOPPED_UP
    if not _TOPPED_UP:  # once per process: an older database gets the full sample list without waiting for init_db
        _TOPPED_UP = True
        try:
            seed_default_centers()
        except Exception:
            pass
    def _query() -> List[Dict[str, Any]]:
        db = SessionLocal()
        try:
            q = db.query(ServiceCenter)
            if not include_inactive:
                q = q.filter(ServiceCenter.active.is_(True))
            if city:
                q = q.filter(func.lower(ServiceCenter.city) == city.strip().lower())
            return [to_dict(c) for c in q.order_by(ServiceCenter.city, ServiceCenter.name).all()]
        finally:
            db.close()

    try:
        rows = _query()
    except Exception:          # table missing (older database file) -> create it, add the samples, try once more
        _ensure_table_and_seed()
        rows = _query()
    if company:
        want = company.strip().lower()
        rows = [r for r in rows if not r["brands"] or want in r["brands"].lower()]
    try:
        from backend.service_extras import center_ratings
        ratings = center_ratings()
    except Exception:       # ratings are a bonus: never let them break the list
        ratings = {}
    for r in rows:
        avg, count = ratings.get(r["id"], (None, 0))
        r["rating"], r["rating_count"] = avg, count
    return rows


def get_center(center_id: int) -> Optional[Dict[str, Any]]:
    db = SessionLocal()
    try:
        c = db.query(ServiceCenter).filter(ServiceCenter.id == center_id).first()
        return to_dict(c) if c else None
    finally:
        db.close()


def save_center(data: Dict[str, Any], center_id: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """Create (center_id None) or update a centre. Returns the saved centre, or None when the id does not exist."""
    fields = ("name", "city", "area", "address", "phone", "brands", "latitude", "longitude", "active", "capacity")
    db = SessionLocal()
    try:
        if center_id is None:
            c = ServiceCenter(active=True)
            db.add(c)
        else:
            c = db.query(ServiceCenter).filter(ServiceCenter.id == center_id).first()
            if c is None:
                return None
        for key in fields:
            if key in data and data[key] is not None:
                setattr(c, key, data[key])
        db.commit()
        db.refresh(c)
        return to_dict(c)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def bookings_per_center() -> List[Dict[str, Any]]:
    """[{center_id, name, city, bookings, pending}] - for the admin's 'where are vehicles booked' view."""
    db = SessionLocal()
    try:
        out = []
        for c in db.query(ServiceCenter).order_by(ServiceCenter.city, ServiceCenter.name).all():
            rows = db.query(Booking).filter(Booking.center_id == c.id).all()
            out.append({"center_id": c.id, "name": c.name, "city": c.city, "area": c.area or "", "active": bool(c.active),
                        "capacity": int(c.capacity or 3),
                        "bookings": len(rows), "pending": sum(1 for b in rows if (b.status or "Booked") != "Serviced")})
        return out
    finally:
        db.close()


# ---------------- centre managers (role "center_manager", one centre each) ----------------
def create_manager(center_id: int, username: str, email: str, password: str, full_name: str = ""):
    """(ok, message). Creates a login that can only see and service the bookings of this one centre."""
    from backend.auth import register_user
    from backend.models import User

    if get_center(center_id) is None:
        return False, "Service centre not found."
    ok, msg = register_user(username, email, password, full_name, role="center_manager")
    if not ok:
        return False, str(msg)
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username.strip()).first()
        if user is None:
            return False, "The account could not be found after it was created."
        user.role = "center_manager"
        user.center_id = center_id
        db.commit()
        return True, "Manager account created."
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def list_managers() -> List[Dict[str, Any]]:
    from backend.models import User

    db = SessionLocal()
    try:
        names = {c.id: c.name for c in db.query(ServiceCenter).all()}
        return [{"username": u.username, "full_name": u.full_name or "", "email": u.email or "", "center_id": u.center_id,
                 "center_name": names.get(u.center_id, "")}
                for u in db.query(User).filter(User.role == "center_manager").order_by(User.username).all()]
    finally:
        db.close()
