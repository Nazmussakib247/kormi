"""A separate little company for every visitor who tries the demo. The owner's data is never opened for them."""

import logging
import re
import secrets
import shutil
import tempfile
import threading
import time
from datetime import date, timedelta
from pathlib import Path

from app import config
from app.ai.demo import DemoLLM
from app.db import Company, Job, Lead, MoneyEntry, Place, Project, Run, Staff, Thing, Ticket, make_session_factory
from app.office import documents, hiring
from app.office.books import InvoiceIn, Line, new_invoice, receive
from app.team import routines
from app.team.engine import Engine, Worker

log = logging.getLogger("kormi.guests")

# What a visitor may use. Anything that is not on this list is closed, also what gets added later.
ALLOWED = re.compile(r"^/(api/(overview|company|leads(/\d+|/map|/found)?|map/city|memories(/\d+)?|runs(/\d+(/stop|/resume)?)?|tasks/\d+/decision|books/summary"
                     r"|records/\w+(/\d+)?|invoices(/\d+(/payment)?)?|tickets(/\d+)?|picture|posts(/\d+(/publish)?)?|results|documents(/\d+)?|ask|jobs(/\d+(/screen)?)?|candidates/\d+|calls(/\d+)?)|invoice/\d+)$")


SAMPLES = [
    ("Leave policy", "team", "Leave policy of the sample company.\nEveryone gets 14 days of paid leave a year. Ask for it at least 5 days before the first day.\n"
     "Sick leave is up to 10 days a year. A doctor's note is needed after 2 days in a row.\nLeave that is not used by December ends on 31 December."),
    ("Support terms", "public", "Support terms of the sample company.\nSupport is open from Sunday to Thursday, 10:00 to 18:00.\n"
     "We answer a ticket within one working day. When a website is down we start within 2 hours.\n"
     "Support covers fixes and updates. New pages and new functions are priced separately."),
]


CVS = [
    "Tania Akter\nMobile: 01700000001\nEmail: tania@example.com\nDate of birth: 4 May 2000\n\nExperience\nTwo years building websites with Python and Django at a software company in Khulna.\n"
    "Kept a PostgreSQL database for an online shop.\n\nEducation\nBSc in Computer Science, 2023",
    "Rakib Hasan\nMobile: 01700000002\nEmail: rakib@example.com\nDate of birth: 1 January 1999\n\nExperience\nOne year of HTML, CSS and JavaScript for landing pages.\n"
    "Learning Python with small projects.\n\nEducation\nDiploma in Computer Technology, 2021",
    "Mim Sultana\nMobile: 01700000003\nEmail: mim@example.com\n\nExperience\nThree years as an accounts assistant. Good with Excel.\n\nEducation\nBBA in Accounting, 2020",
]


# Invented shops around the world, so the map has something to show.
SHOPS = [
    ("Lakeside Dental", "dentist", "GB", 53.7996, -1.5492, "found", 82), ("Harbour Bakes", "bakery", "GB", 53.4808, -2.2426, "found", 64), ("Studio Verde", "beauty salon", "IT", 45.4643, 9.1895, "found", 71),
    ("Casa Nadi", "restaurant", "ES", 41.3888, 2.159, "found", 58), ("Maple Gym", "gym", "CA", 43.7001, -79.4163, "found", 77), ("Bay Furniture", "furniture shop", "US", 37.7749, -122.4194, "found", 66),
    ("Sunrise Clinic", "clinic", "KE", -1.2833, 36.8167, "found", 74), ("Palm Travel", "travel agency", "AE", 25.0772, 55.3093, "good", 80), ("Merlion Cafe", "cafe", "SG", 1.2897, 103.8501, "found", 69),
    ("Rupsha Sweets", "bakery", "BD", 22.8158, 89.5686, "good", 88), ("Padma Pharmacy", "pharmacy", "BD", 23.8103, 90.4125, "contacted", 75), ("Wattle Homes", "real estate", "AU", -33.8678, 151.2073, "found", 61),
]


class Office:
    """One company: its database, its team and the thread that keeps the work going."""

    def __init__(self, sessions, llm, guest=False):
        self.sessions, self.llm, self.guest = sessions, llm, guest
        self.engine = Engine(sessions, llm)
        self.worker = Worker(sessions, self.engine, sends=not guest)
        self.used = time.monotonic()
        with sessions() as db:
            routines.set_up(db)


class Guests:
    def __init__(self, start_workers=True, delay=2.0):
        self.start_workers, self.delay = start_workers, delay
        self.offices, self.lock = {}, threading.Lock()

    def open(self):
        with self.lock:
            self.clear()
            while len(self.offices) >= config.MAX_GUESTS:
                self.close(min(self.offices, key=lambda k: self.offices[k].used))
        folder = Path(tempfile.mkdtemp(prefix="kormi-guest-"))
        office = Office(make_session_factory(f"sqlite:///{folder}/demo.db"), DemoLLM(self.delay), guest=True)
        office.folder = folder
        fill(office)
        if self.start_workers:
            office.worker.start()
        key = secrets.token_urlsafe(24)
        with self.lock:
            self.offices[key] = office
        return key

    def find(self, key):
        office = self.offices.get(key)
        if office:
            office.used = time.monotonic()
        return office

    def clear(self):
        for key in [k for k, o in self.offices.items() if time.monotonic() - o.used > config.GUEST_MINUTES * 60]:
            self.close(key)

    def close(self, key):
        office = self.offices.pop(key)
        office.worker.stop()
        office.sessions.kw["bind"].dispose()
        shutil.rmtree(office.folder, ignore_errors=True)

    def close_all(self):
        with self.lock:
            for key in list(self.offices):
                self.close(key)


def fill(office):
    """Invented sample data, and one goal that is already on its way."""
    today = date.today()
    with office.sessions() as db:
        db.merge(Company(
            id=1, name=config.COMPANY_NAME, services="Business websites, online shops and booking systems", customers="Small shops and clinics in Khulna",
            facts="A website with up to 5 pages costs 25,000 taka and takes 3 weeks. An online shop costs 60,000 taka and takes 6 weeks. Support costs 2,000 taka per month.",
        ))
        db.add_all([
            Lead(company="Rina Fashion", person="Rina", email="rina@example.com", notes="Takes orders on paper and loses some of them", source="contact form"),
            Lead(company="Khulna Dental", person="Dr Hasan", email="hasan@example.com", notes="Wants patients to book online"),
            Lead(company="Old Town Books", person="Mita", notes="Has a very slow website"),
            Staff(name="Rafi", job="Developer", pay=30000, leave_left=8), Staff(name="Mitu", job="Designer", pay=26000, leave_left=11),
            Project(name="Booking system for a clinic", customer="Khulna Dental", status="running", due=today + timedelta(days=18), note="Patients choose a day and a free time."),
            Project(name="Online shop", customer="Rina Fashion", status="planned"),
            Thing(name="Hosting", kind="hosting", renews_on=today + timedelta(days=21), cost=4800, supplier="A hosting company"), Thing(name="Laptop", kind="device", quantity=4),
            Thing(name="Network cable", kind="supply", quantity=3, reorder_at=5),
            Ticket(person="Salma", company="Salma Bakery", email="salma@example.com", message="The order page shows an error since Monday. Customers call me about it."),
            MoneyEntry(day=today, direction="out", category="Hosting", amount=1850, note="Test server"), MoneyEntry(day=today, direction="out", category="Tea and snacks", amount=640, receipt=True),
        ])
        invoice = new_invoice(db, InvoiceIn(customer="Khulna Dental", email="hasan@example.com", lines=[Line(name="Booking system, first half", quantity=1, price=30000)]))
        receive(db, invoice, 15000)
        run = Run(goal="Find small shops that need a website and prepare a first offer for them", demo=True)
        db.add(run)
        db.commit()
    with office.sessions() as db:
        job = Job(title="Junior Python developer", must=["Experience with Python", "Has built websites"], nice=["Knows a database such as PostgreSQL"])
        db.add(job)
        db.flush()
        for text in CVS:
            hiring.add(db, job, text)
        for name, level, text in SAMPLES:
            documents.add_text(db, name, text, level)
        for number, (name, kind, country, lat, lon, status, score) in enumerate(SHOPS, 1):
            place = Place(id=f"sample/{number}", kind=kind, name=name, country=country, lat=lat, lon=lon)
            db.add(place)
            db.add(Lead(company=name, place_id=place.id, country=country, status=status, score=score, source="map",
                        notes=f"Invented {kind} for this demo. No website on the map.", reason="Fits our services and shows no website."))
        db.commit()
    office.llm.delay, delay = 0, office.llm.delay
    # Work ahead until the first decision, so the visitor finds the office busy and not empty.
    for _ in range(60):
        with office.sessions() as db:
            if any(t.status == "waiting_owner" for t in office.engine.tasks(db, run.id)) or not office.engine.step(run.id):
                break
    office.llm.delay = delay
