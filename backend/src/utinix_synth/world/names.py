"""Name and address parts for an Odisha-flavoured synthetic population.

Common given names and surnames, combined at random: no combination refers to a real person.
"""

from __future__ import annotations

import random

ODIA_SURNAMES = (
    "Mohanty", "Das", "Patnaik", "Sahoo", "Behera", "Mishra", "Panda", "Nayak", "Swain", "Rout",
    "Pradhan", "Jena", "Mallick", "Parida", "Senapati", "Biswal", "Dash", "Tripathy", "Samal",
    "Barik", "Sethi", "Lenka", "Mahapatra", "Satapathy", "Acharya", "Hota", "Sahu", "Majhi",
    "Muduli", "Khuntia", "Ojha", "Pati", "Rath", "Routray", "Samantaray", "Tripathi", "Bal",
    "Baral", "Dalai", "Kar", "Mangaraj", "Nanda", "Palei", "Pattanayak", "Sabat", "Sial",
)  # fmt: skip
BENGALI_SURNAMES = ("Banerjee", "Chatterjee", "Ghosh", "Bose", "Sen", "Dutta", "Saha", "Roy")
HINDI_SURNAMES = ("Sharma", "Verma", "Gupta", "Agarwal", "Singh", "Yadav", "Jha", "Prasad")

MALE = (
    "Ashok", "Bijay", "Chandan", "Debasis", "Gopal", "Hrushikesh", "Jagannath", "Kailash",
    "Laxmidhar", "Manas", "Niranjan", "Prakash", "Pradeep", "Rabindra", "Sanjay", "Subrat",
    "Sushant", "Tapan", "Umakant", "Ajit", "Biswajit", "Dillip", "Gourav", "Jyoti Ranjan",
    "Kishore", "Lalit", "Manoj", "Nihar", "Prasanta", "Rakesh", "Saroj", "Satya", "Soumya",
    "Trilochan", "Abhijit", "Bibhu", "Debabrata", "Himansu", "Kamal", "Pabitra", "Ramesh",
)  # fmt: skip
FEMALE = (
    "Anita", "Bijayalaxmi", "Chinmayee", "Deepti", "Gitanjali", "Itishree", "Jayanti", "Kalpana",
    "Laxmipriya", "Mamata", "Namita", "Pragyan", "Rashmita", "Sasmita", "Smruti", "Sujata",
    "Subhashree", "Tapaswini", "Usharani", "Archana", "Bandana", "Debasmita", "Ipsita",
    "Jyotirmayee", "Lopamudra", "Madhusmita", "Nibedita", "Priyanka", "Rojalin", "Sanghamitra",
    "Sradha", "Swagatika", "Tanuja",
)  # fmt: skip

STREET_KINDS = ("Sahi", "Lane", "Nagar", "Colony", "Bazar", "Road", "Patna", "Pada")
STREET_NAMES = (
    "Gopabandhu", "Jagannath", "Shanti", "Saheed", "Netaji", "Gandhi", "Baxi", "Kalinga",
    "Utkal", "Biju", "Mahatab", "Radhakrishna", "Lakshmi", "Ganesh", "Ram", "Shiv", "Durga",
    "Kanaka", "Laxmisagar", "Mangala",
)  # fmt: skip


def person(rng: random.Random, *, mix: float = 0.08) -> tuple[str, str, str]:
    """(given name, surname, gender). ``mix`` is the share of Bengali and Hindi surnames."""
    gender = "F" if rng.random() < 0.42 else "M"
    given = rng.choice(FEMALE if gender == "F" else MALE)
    roll = rng.random()
    if roll < mix / 2:
        surname = rng.choice(BENGALI_SURNAMES)
    elif roll < mix:
        surname = rng.choice(HINDI_SURNAMES)
    else:
        surname = rng.choice(ODIA_SURNAMES)
    return given, surname, gender


def address(rng: random.Random, town: str, pin: int) -> str:
    plot = rng.randint(1, 999)
    street = f"{rng.choice(STREET_NAMES)} {rng.choice(STREET_KINDS)}"
    return f"Plot {plot}, {street}, {town}, Odisha {pin}"
