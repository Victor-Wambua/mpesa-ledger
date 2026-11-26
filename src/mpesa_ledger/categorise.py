"""User-editable YAML rules that turn payees into categories, plus a learning loop."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

from .models import INCOME_KINDS, PAYEE_KINDS, UNCATEGORISED, Kind, Transaction
from .money import kes, to_cents

_ALLOWED_MATCH_KEYS = {
    "contains",
    "regex",
    "paybill",
    "phone",
    "kind",
    "direction",
    "min_amount",
    "max_amount",
}
_ALLOWED_RULE_KEYS = {"name", "category", "priority", "stop", "match", "tags"}


class RuleError(ValueError):
    """The rules file is malformed. The message says which rule and why."""


def _as_list(value: Any, what: str, rule: str) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return list(value)
    raise RuleError(f"rule {rule!r}: {what} must be a string or a list of strings")


@dataclass(frozen=True, slots=True)
class Rule:
    name: str
    category: str | None
    priority: int = 0
    stop: bool = False
    contains: tuple[str, ...] = ()
    regex: tuple[re.Pattern[str], ...] = ()
    paybill: tuple[str, ...] = ()
    phone: tuple[str, ...] = ()
    kinds: tuple[Kind, ...] = ()
    direction: str | None = None
    min_cents: int | None = None
    max_cents: int | None = None
    tags: tuple[str, ...] = ()
    order: int = field(default=0, compare=False)

    def matches(self, t: Transaction) -> bool:
        if self.kinds and t.kind not in self.kinds:
            return False
        if self.direction and _direction(t) != self.direction:
            return False
        if self.min_cents is not None and t.amount_cents < self.min_cents:
            return False
        if self.max_cents is not None and t.amount_cents > self.max_cents:
            return False
        if self.paybill and (t.paybill or "") not in self.paybill:
            return False
        if self.phone:
            digits = re.sub(r"\D", "", t.phone or "")
            if not any(digits.endswith(re.sub(r"\D", "", p)[-9:]) for p in self.phone if digits):
                return False
        hay = t.haystack.lower()
        if self.contains and not any(c in hay for c in self.contains):
            return False
        return not (self.regex and not any(r.search(t.haystack) for r in self.regex))


def _direction(t: Transaction) -> str:
    return "in" if t.kind in INCOME_KINDS | {Kind.REVERSAL, Kind.FULIZA_DRAW} else "out"


def parse_rules(data: Any) -> list[Rule]:
    if not isinstance(data, dict) or not isinstance(data.get("rules"), list):
        raise RuleError("rules file must contain a top-level 'rules:' list")
    rules: list[Rule] = []
    for index, raw in enumerate(data["rules"]):
        if not isinstance(raw, dict):
            raise RuleError(f"rule #{index + 1} is not a mapping")
        name = str(raw.get("name") or f"rule #{index + 1}")
        unknown = set(raw) - _ALLOWED_RULE_KEYS
        if unknown:
            raise RuleError(f"rule {name!r}: unknown keys {sorted(unknown)}")
        match = raw.get("match") or {}
        if not isinstance(match, dict) or not match:
            raise RuleError(f"rule {name!r}: 'match' must list at least one condition")
        bad = set(match) - _ALLOWED_MATCH_KEYS
        if bad:
            raise RuleError(f"rule {name!r}: unknown match keys {sorted(bad)}")
        category = raw.get("category")
        tags = tuple(_as_list(raw.get("tags", []), "tags", name))
        if category is None and not tags:
            raise RuleError(f"rule {name!r}: needs a category and/or tags")
        priority = raw.get("priority", 0)
        if isinstance(priority, bool) or not isinstance(priority, int):
            raise RuleError(f"rule {name!r}: priority must be an integer")
        patterns: list[re.Pattern[str]] = []
        for p in _as_list(match.get("regex", []), "regex", name):
            try:
                patterns.append(re.compile(p, re.I))
            except re.error as exc:
                raise RuleError(f"rule {name!r}: bad regex {p!r}: {exc}") from exc
        try:
            kinds = tuple(Kind(k) for k in _as_list(match.get("kind", []), "kind", name))
        except ValueError as exc:
            raise RuleError(f"rule {name!r}: {exc}") from exc
        direction = match.get("direction")
        if direction not in (None, "in", "out"):
            raise RuleError(f"rule {name!r}: direction must be 'in' or 'out'")
        try:
            lo = to_cents(match["min_amount"]) if "min_amount" in match else None
            hi = to_cents(match["max_amount"]) if "max_amount" in match else None
        except ValueError as exc:
            raise RuleError(f"rule {name!r}: {exc}") from exc
        rules.append(
            Rule(
                name=name,
                category=str(category).strip() if category else None,
                priority=priority,
                stop=bool(raw.get("stop", False)),
                contains=tuple(
                    c.lower() for c in _as_list(match.get("contains", []), "contains", name)
                ),
                regex=tuple(patterns),
                paybill=tuple(_as_list(match.get("paybill", []), "paybill", name)),
                phone=tuple(_as_list(match.get("phone", []), "phone", name)),
                kinds=kinds,
                direction=direction,
                min_cents=lo,
                max_cents=hi,
                tags=tags,
                order=index,
            )
        )
    return sorted(rules, key=lambda r: (-r.priority, r.order))


def default_rules_text() -> str:
    return resources.files("mpesa_ledger").joinpath("data/default_rules.yaml").read_text("utf-8")


def load_rules(path: Path | None = None) -> list[Rule]:
    """Load the user's rules file, or the bundled defaults if there is none."""
    if path is not None and path.is_file():
        text = path.read_text(encoding="utf-8")
    else:
        text = default_rules_text()
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise RuleError(f"rules file is not valid YAML: {exc}") from exc
    return parse_rules(data)


def categorise(t: Transaction, rules: Iterable[Rule]) -> tuple[str | None, tuple[str, ...]]:
    """Return (category, tags) for one transaction. ``rules`` must be priority-sorted."""
    category: str | None = None
    tags: list[str] = []
    for rule in rules:
        if not rule.matches(t):
            continue
        if category is None and rule.category:
            category = rule.category
        tags.extend(x for x in rule.tags if x not in tags)
        if rule.stop:
            break
    return category, tuple(tags)


def apply_rules(
    transactions: Iterable[Transaction], rules: list[Rule]
) -> list[tuple[str, str | None, tuple[str, ...]]]:
    return [(t.code, *categorise(t, rules)) for t in transactions if t.category_source != "manual"]


# --- learning loop ---------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Suggestion:
    label: str
    key: str  # what a rule would match on
    match_field: str  # "contains" or "paybill"
    count: int
    total_cents: int
    category: str | None  # set when the user has already categorised these by hand
    reason: str

    def to_yaml(self) -> str:
        cat = self.category or "CHOOSE-A-CATEGORY"
        body = (
            f"  - name: {_q(self.label)}\n"
            f"    category: {_q(cat)}\n"
            f"    priority: 60\n"
            f"    match: {{{self.match_field}: {_q(self.key)}}}\n"
            f"    stop: true"
        )
        return body + ("" if self.category else "  # set the category, then paste into rules.yaml")


def _q(value: str) -> str:
    return (
        yaml.safe_dump(value, default_flow_style=True, width=1000)
        .strip()
        .removesuffix("...")
        .strip()
    )


def suggest_rules(
    transactions: Iterable[Transaction], min_count: int = 3, top: int = 15
) -> list[Suggestion]:
    """Propose rules for payees that keep appearing without a category.

    Learning loop: where the user has set a category by hand on a payee, the suggestion
    arrives with that category filled in; otherwise it is a prompt to choose one.
    """
    groups: dict[str, list[Transaction]] = {}
    for t in transactions:
        if t.kind in PAYEE_KINDS and t.kind != Kind.AIRTIME:
            groups.setdefault(t.payee_key, []).append(t)
    out: list[Suggestion] = []
    for key, items in groups.items():
        if not key:
            continue
        manual = Counter(t.category for t in items if t.category_source == "manual" and t.category)
        uncategorised = [t for t in items if not t.category or t.category == UNCATEGORISED]
        category = manual.most_common(1)[0][0] if manual else None
        pending = [t for t in items if t.category_source != "manual"] if category else uncategorised
        if category is not None:
            # Only worth a rule if some of the payee's messages are not yet covered by it.
            pending = [t for t in pending if t.category != category]
            if not pending:
                continue
        if len(pending) < (1 if category else min_count):
            continue
        sample = items[0]
        if sample.kind == Kind.PAYBILL and sample.paybill:
            match_field, match_key = "paybill", sample.paybill
        else:
            match_field, match_key = "contains", (sample.name or sample.phone or key).lower()
        reason = (
            f"you categorised {sum(manual.values())} of these as {category}"
            if category
            else f"{len(pending)} uncategorised payments"
        )
        out.append(
            Suggestion(
                label=sample.counterparty.title(),
                key=match_key,
                match_field=match_field,
                count=len(pending),
                total_cents=sum(t.amount_cents for t in pending),
                category=category,
                reason=reason,
            )
        )
    out.sort(key=lambda s: (s.category is None, -s.count, -s.total_cents))
    return out[:top]


def describe(s: Suggestion) -> str:
    return f"{s.label}: {s.reason} ({kes(s.total_cents)})"
