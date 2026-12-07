# FindBack — Smart Campus Asset Recovery Platform

**FindBack** is a QR-enabled, mobile-friendly lost & found and personal asset recovery platform designed for colleges, universities, hostels, and libraries.

## Key Capabilities

- **Lost & Found Campus Board (`/browse`, `/report`)**: Mobile-first reporting and filtering across campus zones (Central Library, Academic Blocks, Hostels, Cafeteria, Auditorium, Main Gate, Security Desk), categories, brands, and custody locations.
- **Smart Auto-Matching Engine (`app/matching.py`)**: Real-time similarity matching between Lost and Found reports using category alignment, campus zone & cluster proximity, fuzzy keyword matching, brand/color overlap, and date proximity — complete with percentage confidence scores, explainable match reasons, live match previews while typing, and automatic alerts.
- **Printable Personal Asset QR Tags (`/my-assets`, `/t/{tag_code}`)**: Students and staff register everyday belongings (laptops, water bottles, calculators, keys) and print cut-out QR stickers. Anyone who finds a tagged item can scan the QR without logging in to notify the owner safely — without exposing private phone numbers or emails.
- **Verified QR Handover & Safe Claims (`/items/{id}`, `/verify/{handover_code}`)**: Privacy-first ownership verification prompts, private in-app messaging, and one-time **Handover QR Codes + 6-digit PINs** verified at meetup or Campus Security Desk.
- **Campus Notice-Board QR Posters & Live Scanner (`/qr-hub`)**: Built-in camera QR scanner + manual code resolver, plus printable A4 zone posters whose QR codes pre-fill the campus location on scan.
- **Role-Based Campus Accounts & Security Desk (`/login`, `/dashboard`, `/admin`)**: Student, Staff, and Campus Security Desk/Admin roles with college email auth and 1-click demo login cards.

## Tech Stack

- **Backend**: Python 3.11+, FastAPI, Uvicorn, SQLite (`WAL` mode), Jinja2, `qrcode` + `Pillow`, `itsdangerous` signed HttpOnly cookies
- **Frontend**: Responsive Mobile-First HTML, Tailwind CSS, Vanilla JavaScript, Lucide Icons, `html5-qrcode` camera scanner

## Quick Start

```powershell
# 1. Activate the virtual environment
.\.venv\Scripts\Activate.ps1

# 2. Run the FastAPI server
uvicorn app.main:app --reload --port 8000
```

Open **http://127.0.0.1:8000** in your browser. Interactive OpenAPI docs are available at **http://127.0.0.1:8000/docs**.

## Demo Accounts (1-Click Login on `/login`)

| Role | Name | Email | Password |
|---|---|---|---|
| Student | Aarav Sharma | `aarav.sharma@campus.edu` | `student123` |
| Library Staff | Meera Nair | `meera.nair@campus.edu` | `staff123` |
| Security Desk (Admin) | Campus Security Desk | `security.desk@campus.edu` | `admin123` |

## Running Tests

```powershell
.\.venv\Scripts\pytest.exe -v
```
