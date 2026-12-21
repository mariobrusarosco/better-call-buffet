"""The budget rules, with no database: which limit applies in a month, and
how much the month's total is."""

from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Dict, Iterable, List, Optional, Tuple


@dataclass(frozen=True)
class Row:
    """A saved limit, as the rules need it."""

    target: str  # category, group, total or released
    key: Optional[str]  # category, group or released-from id; None for total
    month: date
    scope: str  # from_month or only_month
    amount: Optional[Decimal]  # None: no limit
    released_name: Optional[str] = None


@dataclass(frozen=True)
class Limit:
    """A limit in force in a month."""

    target: str
    key: Optional[str]
    amount: Decimal
    scope: str
    since: date  # the month its row was set for
    released_name: Optional[str] = None

    def to_json(self) -> Dict[str, Any]:
        data = asdict(self)
        data["amount"] = str(self.amount)
        data["since"] = self.since.isoformat()
        return data

    @staticmethod
    def from_json(data: Dict[str, Any]) -> "Limit":
        return Limit(
            target=data["target"],
            key=data["key"],
            amount=Decimal(data["amount"]),
            scope=data["scope"],
            since=date.fromisoformat(data["since"]),
            released_name=data.get("released_name"),
        )


@dataclass
class Tree:
    """The expense side: each group's parent, each category's group."""

    group_parents: Dict[str, Optional[str]] = field(default_factory=dict)
    category_groups: Dict[str, Optional[str]] = field(default_factory=dict)
    group_names: Dict[str, str] = field(default_factory=dict)
    category_names: Dict[str, str] = field(default_factory=dict)

    def to_json(self) -> Dict[str, Any]:
        return {
            "groups": [
                {"id": gid, "name": self.group_names[gid], "parent_id": parent}
                for gid, parent in self.group_parents.items()
            ],
            "categories": [
                {"id": cid, "name": self.category_names[cid], "group_id": group}
                for cid, group in self.category_groups.items()
            ],
        }

    @staticmethod
    def from_json(data: Dict[str, Any]) -> "Tree":
        tree = Tree()
        for group in data["groups"]:
            tree.group_parents[group["id"]] = group["parent_id"]
            tree.group_names[group["id"]] = group["name"]
        for category in data["categories"]:
            tree.category_groups[category["id"]] = category["group_id"]
            tree.category_names[category["id"]] = category["name"]
        return tree


def limits_in_force(rows: Iterable[Row], month: date) -> List[Limit]:
    """For each target: its "only_month" row for `month`, else its latest
    "from_month" row up to `month`. A null amount means no limit."""
    chosen: Dict[Tuple[str, Optional[str]], Row] = {}
    only: Dict[Tuple[str, Optional[str]], Row] = {}
    for row in rows:
        target = (row.target, row.key)
        if row.scope == "only_month":
            if row.month == month:
                only[target] = row
        elif row.month <= month:
            current = chosen.get(target)
            if current is None or row.month > current.month:
                chosen[target] = row
    chosen.update(only)
    return [
        Limit(
            target=row.target,
            key=row.key,
            amount=row.amount,
            scope=row.scope,
            since=row.month,
            released_name=row.released_name,
        )
        for row in chosen.values()
        if row.amount is not None
    ]


def total_limit(tree: Tree, limits: Iterable[Limit]) -> Optional[Decimal]:
    """The month's total: the total set for it, else the sum of the top of
    the tree plus what deleted categories and groups gave back. A group with
    no limit of its own counts the limits below it. None: no limits at all."""
    own: Dict[Tuple[str, Optional[str]], Decimal] = {}
    released: List[Decimal] = []
    for limit in limits:
        if limit.target == "total":
            return limit.amount
        if limit.target == "released":
            released.append(limit.amount)
        else:
            own[(limit.target, limit.key)] = limit.amount

    child_groups: Dict[Optional[str], List[str]] = {}
    for gid, parent in tree.group_parents.items():
        parent = parent if parent in tree.group_parents else None
        child_groups.setdefault(parent, []).append(gid)
    child_categories: Dict[Optional[str], List[str]] = {}
    for cid, group in tree.category_groups.items():
        group = group if group in tree.group_parents else None
        child_categories.setdefault(group, []).append(cid)

    def below(gid: Optional[str]) -> Optional[Decimal]:
        """The limits directly below a group, or the top of the tree."""
        amounts = [group_limit(child) for child in child_groups.get(gid, [])]
        amounts += [own.get(("category", cid)) for cid in child_categories.get(gid, [])]
        set_amounts = [amount for amount in amounts if amount is not None]
        return sum(set_amounts, Decimal(0)) if set_amounts else None

    def group_limit(gid: str) -> Optional[Decimal]:
        if ("group", gid) in own:
            return own[("group", gid)]
        return below(gid)

    top = below(None)
    if top is None and not released:
        return None
    return (top or Decimal(0)) + sum(released, Decimal(0))


def months_between(first: date, last: date) -> List[date]:
    """Every first-of-month from `first` up to `last`, both included."""
    months = []
    month = first
    while month <= last:
        months.append(month)
        month = date(month.year + month.month // 12, month.month % 12 + 1, 1)
    return months
