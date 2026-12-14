"""The documents the knowledge base is built from. Edit this list to add sources."""
from __future__ import annotations

FIA = "https://www.fia.com/system/files/documents/"

# Latest issue of each section of the 2026 Formula 1 Regulations, plus the International Sporting Code
# (stewards' powers, penalties, right of review, appeals) and the 2027 sections published in December 2026.
REGULATIONS = [
    {"id": "A", "year": 2026, "title": "2026 F1 Regulations, Section A: General Regulatory Provisions (issue 3)",
     "url": FIA + "fia_2026_f1_regulations_-_section_a_general_provisions_-_iss_03_-_2026-06-25.pdf"},
    {"id": "B", "year": 2026, "title": "2026 F1 Regulations, Section B: Sporting (issue 9)",
     "url": FIA + "fia_2026_f1_regulations_-_section_b_sporting_-_iss_09_-_2026-10-01.pdf"},
    {"id": "C", "year": 2026, "title": "2026 F1 Regulations, Section C: Technical (issue 21)",
     "url": FIA + "fia_2026_f1_regulations_-_section_c_technical_-_iss_21_-_2026-10-19.pdf"},
    {"id": "D", "year": 2026, "title": "2026 F1 Regulations, Section D: Financial, F1 Teams (issue 8)",
     "url": FIA + "fia_2026_f1_regulations_-_section_d_financial_-_f1_teams_-_iss_08_-_2026-10-01.pdf"},
    {"id": "E", "year": 2026, "title": "2026 F1 Regulations, Section E: Financial, PU Manufacturers (issue 7)",
     "url": FIA + "fia_2026_f1_regulations_-_section_e_financial_-_pu_manufacturers_-_iss_07_-_2026-10-19.pdf"},
    {"id": "F", "year": 2026, "title": "2026 F1 Regulations, Section F: Operational (issue 11)",
     "url": FIA + "fia_2026_f1_regulations_-_section_f_operational_-_iss_11_-_2026-10-01.pdf"},
    {"id": "ISC", "year": 2026, "title": "2026 FIA International Sporting Code",
     "url": FIA + "2026_international_sporting_code_fr-en_clean_version_25.06.2026.pdf"},
    {"id": "B2027", "year": 2027, "title": "2027 F1 Regulations, Section B: Sporting (issue 2)",
     "url": FIA + "fia_2027_f1_regulations_-_section_b_sporting_-_iss_02_-_2026-12-10.pdf"},
]

# Wikipedia articles for people, teams, business and history. Drivers of the current grid are added
# automatically from the timing data; season and race reports are added per year.
WIKI_TOPICS = {
    "business": [
        "Formula One", "Formula One Group", "Liberty Media", "Concorde Agreement", "Formula One Management",
        "Formula One regulations", "Formula One financial regulations", "Formula One sporting regulations",
        "Fédération Internationale de l'Automobile", "Mohammed Ben Sulayem", "Stefano Domenicali",
        "Formula One car", "Formula One engines", "Formula One tyres", "Pirelli", "Drag reduction system",
        "Safety car", "Virtual safety car", "Formula One Teams Association", "Grand Prix Drivers' Association",
        "Andretti Global", "Formula One sponsorship liveries", "Formula One broadcasting",
        "Red Bull Racing budget cap breach",
    ],
    "teams": [
        "McLaren", "Scuderia Ferrari", "Mercedes-AMG Petronas F1 Team", "Red Bull Racing", "Aston Martin in Formula One",
        "Alpine F1 Team", "Williams Racing", "Haas F1 Team", "Racing Bulls", "Audi in Formula One", "Cadillac Formula 1 Team",
        "Sauber Motorsport",
    ],
    "people": [
        "Toto Wolff", "Christian Horner", "Fred Vasseur", "Andrea Stella", "Zak Brown", "Laurent Mekies", "James Vowles",
        "Ayao Komatsu", "Mattia Binotto", "Jonathan Wheatley", "Flavio Briatore", "Adrian Newey", "Lawrence Stroll",
        "Michael Masi", "Niels Wittich", "Rui Marques", "Bernie Ecclestone", "Ross Brawn", "Helmut Marko",
    ],
    "controversies": [
        "2021 Abu Dhabi Grand Prix", "2021 Formula One World Championship", "Crashgate", "Spygate (Formula One)",
        "2022 Japanese Grand Prix", "2023 Las Vegas Grand Prix", "2021 Belgian Grand Prix", "2008 Belgian Grand Prix",
        "2019 Canadian Grand Prix", "2020 Austrian Grand Prix",
    ],
}
WIKI_SEASONS = [2021, 2022, 2023, 2024, 2025, 2026]
