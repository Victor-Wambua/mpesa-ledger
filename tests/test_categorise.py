from pathlib import Path

import pytest
import yaml

from mpesa_ledger.categorise import (
    RuleError,
    apply_rules,
    categorise,
    load_rules,
    parse_rules,
    suggest_rules,
)
from mpesa_ledger.models import Kind

from .samples import txn


def rules(*items: dict) -> list:  # type: ignore[type-arg]
    return parse_rules({"rules": list(items)})


def test_higher_priority_wins_regardless_of_file_order() -> None:
    r = rules(
        {"name": "low", "category": "Low", "priority": 1, "match": {"contains": "shop"}},
        {"name": "high", "category": "High", "priority": 9, "match": {"contains": "shop"}},
    )
    assert categorise(txn(name="MY SHOP"), r)[0] == "High"


def test_ties_keep_file_order() -> None:
    r = rules(
        {"category": "First", "match": {"contains": "x"}},
        {"category": "Second", "match": {"contains": "x"}},
    )
    assert categorise(txn(name="X"), r)[0] == "First"


def test_stop_prevents_later_tags_but_nonstop_allows_them() -> None:
    base = {"category": "Food", "priority": 5, "match": {"contains": "mart"}}
    tagger = {"tags": ["business"], "priority": 1, "match": {"contains": "mart"}}
    assert categorise(txn(name="MINIMART"), rules(base, tagger)) == ("Food", ("business",))
    assert categorise(txn(name="MINIMART"), rules({**base, "stop": True}, tagger)) == ("Food", ())


def test_category_is_never_replaced_by_a_lower_rule() -> None:
    r = rules(
        {"category": "A", "priority": 9, "match": {"contains": "x"}},
        {"category": "B", "priority": 1, "match": {"contains": "x"}, "tags": ["t"]},
    )
    assert categorise(txn(name="x"), r) == ("A", ("t",))


def test_all_conditions_must_match() -> None:
    r = rules(
        {"category": "Big food", "match": {"contains": "mart", "min_amount": 1000, "kind": "till"}}
    )
    assert categorise(txn(name="MART", amount=50_000), r)[0] is None
    assert categorise(txn(name="MART", amount=150_000), r)[0] == "Big food"
    assert categorise(txn(Kind.SENT, name="MART", amount=150_000), r)[0] is None


def test_regex_paybill_phone_and_direction() -> None:
    r = rules(
        {"category": "Power", "priority": 3, "match": {"regex": "k.?p.?l.?c"}},
        {"category": "Bill 77", "priority": 2, "match": {"paybill": ["000077"]}},
        {"category": "Mum", "priority": 2, "match": {"phone": "0700 000 011"}},
        {"category": "Money in", "priority": 1, "match": {"direction": "in"}},
    )
    assert categorise(txn(name="K.P.L.C Prepaid"), r)[0] == "Power"
    assert categorise(txn(Kind.PAYBILL, name="ACME", paybill="000077"), r)[0] == "Bill 77"
    assert categorise(txn(Kind.SENT, name="MAMA", phone="254700000011"), r)[0] == "Mum"
    assert categorise(txn(Kind.RECEIVED, name="Z"), r)[0] == "Money in"


def test_match_is_case_insensitive() -> None:
    r = rules({"category": "C", "match": {"contains": "NaIvAs"}})
    assert categorise(txn(name="naivas westlands"), r)[0] == "C"


@pytest.mark.parametrize(
    "bad",
    [
        {"rules": "nope"},
        {"rules": [{"category": "x"}]},
        {"rules": [{"category": "x", "match": {"bogus": 1}}]},
        {"rules": [{"category": "x", "match": {"regex": "("}}]},
        {"rules": [{"category": "x", "match": {"kind": "teleport"}}]},
        {"rules": [{"category": "x", "priority": "high", "match": {"contains": "a"}}]},
        {"rules": [{"match": {"contains": "a"}}]},
        {"rules": [{"category": "x", "match": {"contains": "a"}, "extra": 1}]},
        {"rules": [{"category": "x", "match": {"direction": "sideways"}}]},
    ],
)
def test_bad_rule_files_give_clear_errors(bad: dict) -> None:  # type: ignore[type-arg]
    with pytest.raises(RuleError):
        parse_rules(bad)


def test_bundled_defaults_load_and_cover_common_payees() -> None:
    r = load_rules(None)
    cases = {
        "KPLC PREPAID": "Utilities:Electricity",
        "CITY WATER SERVICES": "Utilities:Water",
        "BRIGHT STAR ACADEMY": "Education",
        "PETROLINE FILLING STATION": "Transport:Fuel",
        "GREENFIELD SUPERMARKET": "Food:Groceries",
        "SUNRISE RENTALS": "Housing:Rent",
        "FIBRE HOME INTERNET": "Communication",
        "MAMA LUCY KITCHEN": "Food:Eating out",
    }
    for name, expected in cases.items():
        assert categorise(txn(Kind.PAYBILL, name=name), r)[0] == expected, name
    assert categorise(txn(Kind.WITHDRAWAL), r)[0] == "Cash"
    assert categorise(txn(Kind.AIRTIME, name=None), r)[0] == "Communication:Airtime"


def test_user_file_replaces_defaults(tmp_path: Path) -> None:
    f = tmp_path / "rules.yaml"
    f.write_text(yaml.safe_dump({"rules": [{"category": "Mine", "match": {"contains": "kplc"}}]}))
    assert categorise(txn(name="KPLC"), load_rules(f))[0] == "Mine"


def test_invalid_yaml_file(tmp_path: Path) -> None:
    f = tmp_path / "rules.yaml"
    f.write_text("rules: [ {")
    with pytest.raises(RuleError):
        load_rules(f)


def test_apply_rules_skips_manual_categories() -> None:
    manual = txn(name="SHOP", category="Mine", category_source="manual")
    auto = txn(name="SHOP")
    out = apply_rules([manual, auto], rules({"category": "Auto", "match": {"contains": "shop"}}))
    assert [code for code, *_ in out] == [auto.code]


# --- learning loop ------------------------------------------------------------------------


def test_suggest_frequent_uncategorised_payees() -> None:
    items = [txn(name="NEW CAFE ONE", phone=None) for _ in range(4)] + [
        txn(name="RARE", phone=None)
    ]
    s = suggest_rules(items, min_count=3)
    assert len(s) == 1 and s[0].count == 4 and s[0].category is None
    assert "contains: new cafe one" in s[0].to_yaml()
    assert "CHOOSE-A-CATEGORY" in s[0].to_yaml()


def test_suggest_learns_from_manual_categories() -> None:
    items = [
        txn(name="TAILOR JOE", category="Clothing", category_source="manual"),
        txn(name="TAILOR JOE"),
    ]
    s = suggest_rules(items, min_count=3)
    assert len(s) == 1 and s[0].category == "Clothing"
    assert "you categorised 1" in s[0].reason
    parsed = yaml.safe_load("rules:\n" + s[0].to_yaml().split("  #")[0])
    assert parsed["rules"][0]["category"] == "Clothing"


def test_suggest_uses_paybill_number_when_present() -> None:
    items = [txn(Kind.PAYBILL, name="ACME", paybill="000123", reference=str(i)) for i in range(3)]
    # different account refs make different payee keys, so use the same reference
    items = [txn(Kind.PAYBILL, name="ACME", paybill="000123", reference="R") for _ in range(3)]
    s = suggest_rules(items)
    assert s[0].match_field == "paybill" and s[0].key == "000123"


def test_suggest_ignores_already_categorised_and_airtime() -> None:
    done = [txn(name="X", category="Food", category_source="rule") for _ in range(5)]
    air = [txn(Kind.AIRTIME, name=None) for _ in range(5)]
    assert suggest_rules(done + air) == []
