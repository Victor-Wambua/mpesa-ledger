"""Monthly budgets per category, with overspend warnings."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from .models import UNCATEGORISED
from .money import to_cents


class BudgetError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Budget:
    monthly: dict[str, int]  # category -> cents
    months: dict[str, dict[str, int]]  # "YYYY-MM" -> overrides
    warn_at: float = 0.8

    def limits_for(self, month: str) -> dict[str, int]:
        merged = dict(self.monthly)
        merged.update(self.months.get(month, {}))
        return merged


@dataclass(frozen=True, slots=True)
class BudgetLine:
    category: str
    limit_cents: int
    spent_cents: int
    status: str  # "ok" | "warn" | "over"

    @property
    def fraction(self) -> float:
        return self.spent_cents / self.limit_cents if self.limit_cents else 0.0

    @property
    def remaining_cents(self) -> int:
        return self.limit_cents - self.spent_cents


def _cats(data: Any, where: str) -> dict[str, int]:
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise BudgetError(f"{where} must map category names to amounts")
    out: dict[str, int] = {}
    for key, value in data.items():
        try:
            cents = to_cents(value)
        except ValueError as exc:
            raise BudgetError(f"{where}: {key}: {exc}") from exc
        if cents <= 0:
            raise BudgetError(f"{where}: {key}: a budget must be greater than zero")
        out[str(key)] = cents
    return out


def parse_budget(data: Any) -> Budget:
    if not isinstance(data, dict):
        raise BudgetError("budget file must be a mapping")
    warn = data.get("warn_at", 0.8)
    if isinstance(warn, bool) or not isinstance(warn, int | float) or not 0 < warn <= 1:
        raise BudgetError("warn_at must be a number between 0 and 1")
    months_raw = data.get("months") or {}
    if not isinstance(months_raw, dict):
        raise BudgetError("months must be a mapping of YYYY-MM to category budgets")
    months = {str(m): _cats(v, f"months.{m}") for m, v in months_raw.items()}
    return Budget(_cats(data.get("monthly"), "monthly"), months, float(warn))


def load_budget(path: Path) -> Budget | None:
    if not path.is_file():
        return None
    try:
        return parse_budget(yaml.safe_load(path.read_text(encoding="utf-8")))
    except yaml.YAMLError as exc:
        raise BudgetError(f"budget file is not valid YAML: {exc}") from exc


def spent_in(category: str, by_category: dict[str, int]) -> int:
    """Spend on ``category`` including its ':'-separated children."""
    prefix = category + ":"
    return sum(v for k, v in by_category.items() if k == category or k.startswith(prefix))


def budget_status(budget: Budget, month: str, by_category: dict[str, int]) -> list[BudgetLine]:
    lines: list[BudgetLine] = []
    for category, limit in budget.limits_for(month).items():
        spent = spent_in(category, by_category)
        if category == UNCATEGORISED:
            spent = by_category.get(UNCATEGORISED, 0)
        if spent > limit:
            status = "over"
        elif spent >= limit * budget.warn_at:
            status = "warn"
        else:
            status = "ok"
        lines.append(BudgetLine(category, limit, spent, status))
    lines.sort(key=lambda line: (-line.fraction, line.category))
    return lines
