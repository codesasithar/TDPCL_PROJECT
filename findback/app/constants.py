"""Shared domain constants for FindBack."""

CATEGORIES = [
    "Electronics",
    "ID & Cards",
    "Books & Notes",
    "Bottles & Bags",
    "Keys & Access",
    "Accessories & Eyewear",
    "Clothing & Gear",
    "Other",
]

CAMPUS_ZONES = [
    "Central Library",
    "Academic Block A",
    "Academic Block B (Labs)",
    "Boys Hostel",
    "Girls Hostel",
    "Student Cafeteria",
    "Auditorium & Sports Complex",
    "Main Gate & Parking",
    "Admin & Security Desk",
]

# Campus proximity clusters for smarter location matching
ZONE_CLUSTERS = {
    "Central Library": "academic_core",
    "Academic Block A": "academic_core",
    "Academic Block B (Labs)": "academic_core",
    "Boys Hostel": "residential",
    "Girls Hostel": "residential",
    "Student Cafeteria": "commons",
    "Auditorium & Sports Complex": "commons",
    "Main Gate & Parking": "perimeter",
    "Admin & Security Desk": "perimeter",
}

CUSTODY_LOCATIONS = [
    "With Finder",
    "Central Library Desk",
    "Main Security Desk",
    "Hostel Warden Office",
    "Student Affairs Office",
]

STATUS_LABELS = {
    "open": "Open",
    "matched": "Match Found",
    "in_custody": "At Security Desk",
    "claim_pending": "Claim Pending",
    "recovered": "Recovered",
    "archived": "Archived",
}
