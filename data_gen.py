"""Generates the same sample data every time (fixed random seed). All names are made up."""
import random
from datetime import date, timedelta
from config import NODES

PATIENTS_PER_CITY = 1000
CITY_PREFIX = {"KHI": 1, "LHE": 2, "ISB": 3}   # patient 2000xx -> registered in Lahore

FIRST_M = ["Ahmed", "Ali", "Hamza", "Bilal", "Usman", "Hassan", "Saad", "Faisal", "Imran", "Zain", "Omer", "Raza"]
FIRST_F = ["Ayesha", "Fatima", "Sana", "Hira", "Maryam", "Zainab", "Amna", "Iqra", "Noor", "Mahnoor", "Sara", "Eman"]
LAST = ["Khan", "Ahmed", "Malik", "Qureshi", "Siddiqui", "Sheikh", "Butt", "Chaudhry", "Raza", "Hussain", "Iqbal", "Mirza"]
SPECIALIZATIONS = ["Cardiology", "Pediatrics", "Orthopedics", "Dermatology", "General Medicine",
                   "Gynecology", "ENT", "Neurology", "Psychiatry", "Ophthalmology"]
BLOOD = ["A+", "A-", "B+", "B-", "O+", "O-", "AB+", "AB-"]
PAYERS = ["Self-Pay", "Corporate Panel", "Govt Health Card", "Private Insurance"]
STATUS = ["Completed"] * 6 + ["Booked"] * 3 + ["Cancelled"]


def generate():
    rnd = random.Random(42)
    branches, doctors, patients, appointments = [], [], [], []
    doctors_by_city = {}
    bid = did = 0
    for code, n in NODES.items():
        city = n["city"]
        for label in ("Main Hospital", "City Clinic"):
            bid += 1
            branches.append((bid, f"{city} {label}", city))
            for _ in range(5):
                did += 1
                g = rnd.choice("MF")
                name = "Dr. " + rnd.choice(FIRST_M if g == "M" else FIRST_F) + " " + rnd.choice(LAST)
                doctors.append((did, name, rnd.choice(SPECIALIZATIONS), bid))
                doctors_by_city.setdefault(code, []).append(did)

    for code, n in NODES.items():
        city, pre = n["city"], CITY_PREFIX[code]
        aid = pre * 1_000_000
        for i in range(1, PATIENTS_PER_CITY + 1):
            pid = pre * 100_000 + i
            g = rnd.choice("MF")
            name = rnd.choice(FIRST_M if g == "M" else FIRST_F) + " " + rnd.choice(LAST)
            dob = date(1950, 1, 1) + timedelta(days=rnd.randint(0, 26000))
            phone = "03" + "".join(str(rnd.randint(0, 9)) for _ in range(9))
            payer = rnd.choice(PAYERS)
            policy = None if payer == "Self-Pay" else f"POL-{rnd.randint(100000, 999999)}"
            patients.append(dict(patient_id=pid, full_name=name, gender=g, date_of_birth=dob,
                                 blood_group=rnd.choice(BLOOD), phone=phone, city=city,
                                 insurance_provider=payer, policy_number=policy, code=code))
            for _ in range(rnd.randint(1, 5)):
                aid += 1
                appointments.append(dict(appointment_id=aid, patient_id=pid,
                                         doctor_id=rnd.choice(doctors_by_city[code]),
                                         appointment_date=date(2026, 1, 1) + timedelta(days=rnd.randint(0, 330)),
                                         status=rnd.choice(STATUS),
                                         fee=rnd.choice([1500, 2000, 2500, 3000, 3500, 5000]), code=code))
    return branches, doctors, patients, appointments
