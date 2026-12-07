"""Realistic campus seed data so FindBack is ready to explore out of the box."""

from __future__ import annotations

from datetime import date, timedelta

from app.auth import hash_password
from app.database import db_session, utc_now


def seed_demo_data() -> None:
    with db_session() as conn:
        existing = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()["cnt"]
        if existing > 0:
            return

        now = utc_now()
        today = date.today()
        d_today = today.isoformat()
        d_yest = (today - timedelta(days=1)).isoformat()
        d_2d = (today - timedelta(days=2)).isoformat()
        d_3d = (today - timedelta(days=3)).isoformat()
        d_4d = (today - timedelta(days=4)).isoformat()

        # 1. Seed Campus Accounts (Demo credentials clearly shown on /login)
        users = [
            (
                "Aarav Sharma",
                "aarav.sharma@campus.edu",
                hash_password("student123"),
                "student",
                "Computer Science & Engg.",
                "CS2024-084",
                "+91 98765 41022",
                now,
            ),
            (
                "Meera Nair",
                "meera.nair@campus.edu",
                hash_password("staff123"),
                "staff",
                "Central Library Operations",
                "LIB-STF-19",
                "+91 98765 42110",
                now,
            ),
            (
                "Campus Security Desk",
                "security.desk@campus.edu",
                hash_password("admin123"),
                "admin",
                "Campus Security & Lost-Found Office",
                "SEC-DESK-01",
                "+91 98765 00100",
                now,
            ),
            (
                "Priya Menon",
                "priya.menon@campus.edu",
                hash_password("student123"),
                "student",
                "Electronics & Comm.",
                "EC2023-112",
                "+91 98765 49812",
                now,
            ),
            (
                "Rohan Verma",
                "rohan.verma@campus.edu",
                hash_password("student123"),
                "student",
                "Mechanical Engineering",
                "ME2024-045",
                "+91 98765 43321",
                now,
            ),
        ]
        conn.executemany(
            """
            INSERT INTO users (full_name, email, password_hash, role, department, campus_id, phone, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            users,
        )

        aarav_id = conn.execute("SELECT id FROM users WHERE email = 'aarav.sharma@campus.edu'").fetchone()["id"]
        meera_id = conn.execute("SELECT id FROM users WHERE email = 'meera.nair@campus.edu'").fetchone()["id"]
        admin_id = conn.execute("SELECT id FROM users WHERE email = 'security.desk@campus.edu'").fetchone()["id"]
        priya_id = conn.execute("SELECT id FROM users WHERE email = 'priya.menon@campus.edu'").fetchone()["id"]
        rohan_id = conn.execute("SELECT id FROM users WHERE email = 'rohan.verma@campus.edu'").fetchone()["id"]

        # 2. Seed Personal Asset QR Tags
        tags = [
            (
                "FB-TAG-MBP14A",
                aarav_id,
                "MacBook Air M2 (13-inch)",
                "Electronics",
                "Apple",
                "Midnight Blue",
                "Belongs to a CS student. Please drop at Central Library Desk or alert me here — thank you!",
                "Central Library Desk",
                0,
                1,
                now,
            ),
            (
                "FB-TAG-BOT77K",
                aarav_id,
                "Hydro Flask 32oz Insulated Bottle",
                "Bottles & Bags",
                "Hydro Flask",
                "Forest Green",
                "Has a small space-shuttle sticker near the base. Leave at Hostel Warden Office or ping me.",
                "Hostel Warden Office",
                1,
                2,
                now,
            ),
            (
                "FB-TAG-CAL991",
                priya_id,
                "Casio fx-991EX ClassWiz Calculator",
                "Electronics",
                "Casio",
                "Black",
                "Needed for lab exams! Please hand in at Academic Block B desk or notify via FindBack.",
                "Main Security Desk",
                0,
                0,
                now,
            ),
        ]
        conn.executemany(
            """
            INSERT INTO asset_tags
            (tag_code, owner_id, asset_name, category, brand, color, public_note, preferred_dropoff, is_lost, scan_count, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            tags,
        )
        bottle_tag_id = conn.execute("SELECT id FROM asset_tags WHERE tag_code = 'FB-TAG-BOT77K'").fetchone()["id"]

        # 3. Seed Lost & Found Items (intentionally designed with strong smart-match pairs!)
        items = [
            # Pair 1: Casio Scientific Calculator in Central Library (Lost by Aarav <-> Found by Meera)
            (
                "FB-L-1042",
                "lost",
                "Casio fx-991EX Scientific Calculator",
                "Left my black Casio ClassWiz scientific calculator near the quiet reading desks on the 2nd floor after Signals revision. Has my initials lightly scratched on the sliding cover.",
                "Electronics",
                "Central Library",
                "2nd Floor Quiet Reading Section, Table 14",
                "Black",
                "Casio",
                d_yest,
                "open",
                "",
                "What two initials are written inside the battery slide cover?",
                "",
                aarav_id,
                None,
                now,
                now,
            ),
            (
                "FB-F-2081",
                "found",
                "Black Casio ClassWiz Calculator found at Library",
                "Found a black Casio scientific calculator left on a reading desk on the 2nd floor of Central Library during closing rounds. Stored safely at the Library Front Desk.",
                "Electronics",
                "Central Library",
                "2nd Floor Reading Hall, handed to Library Desk",
                "Black",
                "Casio",
                d_yest,
                "in_custody",
                "Central Library Desk",
                "What initials or mark are on the back sliding cover?",
                "",
                meera_id,
                None,
                now,
                now,
            ),
            # Pair 2: Apple AirPods Pro in Academic Block B Labs (Lost by Priya <-> Found by Rohan)
            (
                "FB-L-1045",
                "lost",
                "AirPods Pro 2nd Gen in Silicone Case",
                "Misplaced my white Apple AirPods Pro inside a matte navy silicone case with a tiny carabiner hook after Digital Systems Lab.",
                "Electronics",
                "Academic Block B (Labs)",
                "Embedded Systems Lab 204",
                "White / Navy",
                "Apple",
                d_today,
                "open",
                "",
                "What custom engraving or sticker is inside the lid?",
                "",
                priya_id,
                None,
                now,
                now,
            ),
            (
                "FB-F-2084",
                "found",
                "White AirPods Pro with Navy Blue Case",
                "Picked up a pair of Apple AirPods Pro in a dark navy silicone cover near the lab benches in Block B. Kept safely until the owner verifies.",
                "Electronics",
                "Academic Block B (Labs)",
                "Block B Corridor outside Lab 204",
                "Navy",
                "Apple",
                d_today,
                "open",
                "With Finder",
                "Describe the keychain clip or custom text on the charging case.",
                "",
                rohan_id,
                None,
                now,
                now,
            ),
            # Pair 3: Forest Green Hydro Flask linked to Aarav's QR Tag (Found & Claim Approved with Handover QR!)
            (
                "FB-F-2089",
                "found",
                "Forest Green Hydro Flask Water Bottle (QR Tagged)",
                "Scanned the FindBack QR tag on this green Hydro Flask bottle left on the cafeteria bench. Dropped it off at the Main Security Desk for safe pickup.",
                "Bottles & Bags",
                "Student Cafeteria",
                "Outdoor seating bench near coffee counter",
                "Forest Green",
                "Hydro Flask",
                d_today,
                "claim_pending",
                "Main Security Desk",
                "What sticker is near the bottom of the bottle?",
                "",
                admin_id,
                bottle_tag_id,
                now,
                now,
            ),
            # Additional Campus Items for realistic catalog breadth
            (
                "FB-L-1038",
                "lost",
                "Hostel Room Keys with Red Lanyard",
                "Lost a bunch of 3 keys (room key, cupboard key, cycle lock key) attached to a red college fest lanyard between Boys Hostel Gate and Auditorium.",
                "Keys & Access",
                "Boys Hostel",
                "Pathway near Block 3 entrance",
                "Red / Silver",
                "Godrej",
                d_2d,
                "open",
                "",
                "What room number tag is stamped on the brass key?",
                "",
                rohan_id,
                None,
                now,
                now,
            ),
            (
                "FB-F-2075",
                "found",
                "Spiral Algorithms Notebook & Blue Pen Pouch",
                "Found a thick spiral notebook labeled 'CS301 Algorithms' along with a zippered blue stationery pouch in Lecture Hall A-102.",
                "Books & Notes",
                "Academic Block A",
                "Lecture Hall A-102, 3rd Row",
                "Blue",
                "Classmate",
                d_2d,
                "in_custody",
                "Main Security Desk",
                "Name written on the inside front cover of the notebook?",
                "",
                admin_id,
                None,
                now,
                now,
            ),
            (
                "FB-F-2070",
                "found",
                "Student ID Card — Girls Hostel Access",
                "Found a laminated campus ID card with hostel RFID badge near the Main Gate shuttle stop. Handed to Security Desk.",
                "ID & Cards",
                "Main Gate & Parking",
                "Campus Shuttle Bay 2",
                "Blue / White",
                "Campus ID",
                d_3d,
                "in_custody",
                "Main Security Desk",
                "Confirm your full roll number and date of birth at pickup.",
                "",
                admin_id,
                None,
                now,
                now,
            ),
            # Already Recovered success story for stats!
            (
                "FB-F-2060",
                "found",
                "Black Rim Ray-Ban Prescription Glasses in Hard Case",
                "Found a pair of black-frame spectacles in a matte black hard case after the evening seminar in the Auditorium.",
                "Accessories & Eyewear",
                "Auditorium & Sports Complex",
                "Main Auditorium Row G",
                "Black",
                "Ray-Ban",
                d_4d,
                "recovered",
                "Main Security Desk",
                "Color of the microfiber cloth inside the case?",
                "",
                meera_id,
                None,
                now,
                now,
            ),
        ]

        conn.executemany(
            """
            INSERT INTO items
            (reference_code, report_type, title, description, category, campus_zone, location_detail,
             item_color, brand, date_occurred, status, custody_location, verification_question,
             image_path, reporter_id, linked_tag_id, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            items,
        )

        bottle_item_id = conn.execute("SELECT id FROM items WHERE reference_code = 'FB-F-2089'").fetchone()["id"]
        calc_found_id = conn.execute("SELECT id FROM items WHERE reference_code = 'FB-F-2081'").fetchone()["id"]
        glasses_id = conn.execute("SELECT id FROM items WHERE reference_code = 'FB-F-2060'").fetchone()["id"]

        # 4. Seed Tag Scan Alert for Aarav's Bottle
        conn.execute(
            """
            INSERT INTO tag_scans
            (tag_id, finder_name, finder_contact, found_zone, message, dropoff_status, linked_item_id, is_read, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                bottle_tag_id,
                "Campus Security Patrol",
                "Main Security Desk (Ext. 100)",
                "Student Cafeteria",
                "Hi! Found your green Hydro Flask near the cafeteria benches and deposited it safely at Main Security Desk.",
                "Main Security Desk",
                bottle_item_id,
                0,
                now,
            ),
        )

        # 5. Seed an Approved Claim with Live Handover QR Code (so user can test QR Handover immediately!)
        conn.execute(
            """
            INSERT INTO claims
            (item_id, claimant_id, matched_item_id, proof_answer, notes, status, handover_code, handover_pin, verified_by, verified_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                bottle_item_id,
                aarav_id,
                None,
                "It has a white space-shuttle sticker near the bottom and matches my registered QR tag FB-TAG-BOT77K.",
                "Will pick it up from Main Security Desk after my 4 PM lab.",
                "approved",
                "FB-HND-7429XK",
                "584219",
                None,
                "",
                now,
            ),
        )
        bottle_claim_id = conn.execute("SELECT id FROM claims WHERE handover_code = 'FB-HND-7429XK'").fetchone()["id"]

        # Also seed a completed claim for the recovered glasses
        conn.execute(
            """
            INSERT INTO claims
            (item_id, claimant_id, matched_item_id, proof_answer, notes, status, handover_code, handover_pin, verified_by, verified_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                glasses_id,
                priya_id,
                None,
                "Teal microfiber cloth with optical shop logo.",
                "Collected at Security Desk.",
                "completed",
                "FB-HND-1180RC",
                "902314",
                admin_id,
                now,
                now,
            ),
        )

        # 6. Seed Safe In-App Messages on the approved claim
        conn.executemany(
            """
            INSERT INTO messages (item_id, claim_id, sender_id, body, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                (
                    bottle_item_id,
                    bottle_claim_id,
                    admin_id,
                    "Your Hydro Flask is safely logged at Main Security Desk (Shelf B-4). Show your Handover QR code when you stop by!",
                    now,
                ),
                (
                    bottle_item_id,
                    bottle_claim_id,
                    aarav_id,
                    "Thank you so much! Heading over right after my lab session.",
                    now,
                ),
            ],
        )

        # 7. Seed Notifications
        conn.executemany(
            """
            INSERT INTO notifications (user_id, title, body, link, kind, is_read, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    aarav_id,
                    "Smart Match Found (92%)",
                    "A found item 'Black Casio ClassWiz Calculator found at Library' strongly matches your lost Casio calculator!",
                    f"/items/{calc_found_id}",
                    "match",
                    0,
                    now,
                ),
                (
                    aarav_id,
                    "Your QR Tag Was Scanned!",
                    "Your Hydro Flask (FB-TAG-BOT77K) was found at Student Cafeteria and your Handover QR is ready.",
                    f"/items/{bottle_item_id}",
                    "qr",
                    0,
                    now,
                ),
                (
                    meera_id,
                    "Potential Owner Match",
                    "Aarav Sharma reported a lost Casio fx-991EX matching the calculator you logged at Central Library.",
                    f"/items/{calc_found_id}",
                    "match",
                    0,
                    now,
                ),
            ],
        )
