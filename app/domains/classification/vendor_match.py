"""Which of the user's vendors an import row is.

In order: an alias the user taught (the longest one that fits), the vendor name
the reader found equal to one of the user's vendors, or a new vendor to
propose. A proposed vendor is only created when the user saves the row.
"""

from dataclasses import dataclass
from typing import Dict, List, Literal, Optional, Tuple, cast
from uuid import UUID

from sqlalchemy.orm import Session

from app.domains.classification.clean_text import fold
from app.domains.classification.understanding import RowUnderstanding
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
        self.by_id: Dict[UUID, Vendor] = {cast(UUID, v.id): v for v in vendors}
        self.by_name: Dict[str, Vendor] = {fold(cast(str, v.name)): v for v in vendors}
        aliases = db.query(VendorAlias).filter(VendorAlias.user_id == user_id).all()
        # Longest first: "amazon prime" wins over "amazon"
        self.aliases: List[Tuple[str, UUID]] = sorted(
            ((cast(str, a.alias), cast(UUID, a.vendor_id)) for a in aliases),
            key=lambda pair: len(pair[0]),
            reverse=True,
        )

    def match(self, row: RowUnderstanding) -> VendorMatch:
        cleaned = row.cleaned
        # Fees, investments and money to or from people have no vendor
        if cleaned.counterparty != "business" or cleaned.special == "fee":
            return NO_VENDOR
        vendor = self._by_alias(cleaned.text)
        if vendor:
            return VendorMatch(vendor, None, "alias")
        name = (row.vendor_name or "").strip()
        if not name:
            return NO_VENDOR
        vendor = self.by_name.get(fold(name))
        if vendor:
            return VendorMatch(vendor, None, "name")
        return VendorMatch(None, name, "new")

    def _by_alias(self, text: str) -> Optional[Vendor]:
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
