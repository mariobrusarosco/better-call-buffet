"""Every seed profile, by name. Add a profile by writing a module with a
`PROFILE` and listing it here."""

from typing import Dict

from app.db.seeds.base import Profile
from app.db.seeds.profiles import demo, starter

PROFILES: Dict[str, Profile] = {
    profile.name: profile for profile in (starter.PROFILE, demo.PROFILE)
}
