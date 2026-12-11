"""Seed data, grouped in profiles. Each profile owns one user and seeding only
ever touches that user. Run it with scripts/seed_db.py."""

from app.db.seeds.base import SeedError
from app.db.seeds.profiles import PROFILES
from app.db.seeds.runner import SeedResult, seed_profile

__all__ = ["PROFILES", "SeedError", "SeedResult", "seed_profile"]
