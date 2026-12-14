"""Which of the user's vendors an import row is.

An alias the user taught (the longest one that fits the bank text) is the
user's own rule and is found before the AI is asked. Otherwise the AI names who
was paid, and that name is matched to the user's vendors or proposed as a new
one. A proposed vendor is only created when the user saves the row.
"""

from dataclasses import dataclass
from typing import Dict, List, Literal, Optional, Tuple, cast
from uuid import UUID

from sqlalchemy.orm import Session

from app.domains.classification.text import fold
from app.domains.vendors.models import Vendor, VendorAlias

MatchKind = Literal["alias", "name", "new"]

# Banks cut long names ("uber do brasi"), so either the saved alias or the new
# text may be the cut one. Below this many characters a cut match is too likely
# to be a coincidence.
MIN_CUT_LENGTH = 6


@dataclass(frozen=True)
class VendorMatch:
    vendor: Optional[Vendor]
    # For a new vendor
    proposed_name: Optional[str]
    match: Optional[MatchKind]


NO_VENDOR = VendorMatch(None, None, None)


def _starts_with(text: str, alias: str) -> bool:
    return text == alias or text.startswith(alias + " ")


class VendorMatcher:
    def __init__(self, db: Session, user_id: UUID):
        vendors = db.query(Vendor).filter(Vendor.user_id == user_id).all()
        self.vendors: List[Vendor] = vendors
        self.by_id: Dict[UUID, Vendor] = {cast(UUID, v.id): v for v in vendors}
        self.by_name: Dict[str, Vendor] = {fold(cast(str, v.name)): v for v in vendors}
        aliases = db.query(VendorAlias).filter(VendorAlias.user_id == user_id).all()
        # Longest first: "amazon prime" wins over "amazon"
        self.aliases: List[Tuple[str, UUID]] = sorted(
            ((cast(str, a.alias), cast(UUID, a.vendor_id)) for a in aliases),
            key=lambda pair: len(pair[0]),
            reverse=True,
        )

    def by_alias(self, description: str) -> Optional[Vendor]:
        """The vendor the user taught for this bank text, if any."""
        text = fold(description)
        if not text:
            return None
        # The longest alias the text starts with
        for alias, vendor_id in self.aliases:
            if _starts_with(text, alias) and vendor_id in self.by_id:
                return self.by_id[vendor_id]
        # One of the two cut short by the bank: only when every alias it could
        # be agrees
        candidates = {
            vendor_id
            for alias, vendor_id in self.aliases
            if vendor_id in self.by_id
            and min(len(alias), len(text)) >= MIN_CUT_LENGTH
            and (alias.startswith(text) or text.startswith(alias))
        }
        return self.by_id[candidates.pop()] if len(candidates) == 1 else None

    def match(self, description: str, ai_name: Optional[str]) -> VendorMatch:
        """The taught alias first, then the name the AI gave."""
        vendor = self.by_alias(description)
        if vendor:
            return VendorMatch(vendor, None, "alias")
        name = (ai_name or "").strip()
        if not name:
            return NO_VENDOR
        vendor = self.by_name.get(fold(name))
        if vendor:
            return VendorMatch(vendor, None, "name")
        return VendorMatch(None, name[:100], "new")
