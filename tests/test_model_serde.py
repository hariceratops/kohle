"""Pure — `kohle/infrastructure/model_serde.py`: the policy, record and
deserializer machinery the unwired table editor is built on.
"""

from datetime import date
from decimal import Decimal

import pytest

from kohle.domain.models import (
    Account,
    AccountType,
    JournalEntry,
    JournalLine,
    Unit,
    UnitKind,
)
from kohle.infrastructure.model_serde import (
    FlatRecordDecoder,
    ModelDeserializer,
    PassAll,
    PassId,
    PassNone,
    PassOnly,
    Record,
    RecordFlattener,
    SerdePolicy,
    Serializer,
    flattened_columns,
)

_EMPTY_AND_DATE = Record(id="1", fields={"description": "", "entry_date": "2026-01-01"})
_EMPTY_AND_DATE_POLICY: SerdePolicy = SerdePolicy(PassOnly({"description", "entry_date"}), {})


def test_the_model_deserializer_keeps_the_empty_string_and_decodes_a_date() -> None:
    entry = ModelDeserializer.deserialize(JournalEntry, _EMPTY_AND_DATE, _EMPTY_AND_DATE_POLICY)

    assert (entry.description, entry.entry_date) == ("", date(2026, 1, 1))


def test_the_flat_record_decoder_keeps_the_empty_string_and_decodes_a_date() -> None:
    result = FlatRecordDecoder.decode(JournalEntry, _EMPTY_AND_DATE, _EMPTY_AND_DATE_POLICY)

    assert result.fields == {"description": "", "entry_date": date(2026, 1, 1)}


def _policy(root: object, **relations: object) -> SerdePolicy:
    return SerdePolicy(root, {name: SerdePolicy(sub, {}) for name, sub in relations.items()})


def _line() -> JournalLine:
    return JournalLine(
        id=1,
        entry_id=5,
        account_id=3,
        unit_id=9,
        quantity=Decimal("1.50"),
        unit_price=Decimal(1),
        is_debit=True,
        entry=JournalEntry(id=5, entry_date=date(2026, 1, 2), reference="R", description="d"),
        account=Account(id=3, name="Cash", type=AccountType.asset),
        unit=Unit(id=9, kind=UnitKind.currency, identifier="EUR", name="Euro"),
    )


_QUANTITY_ONLY = _policy(PassOnly({"quantity", "cost", "is_debit"}))


def test_create_rejects_a_field_the_model_does_not_have() -> None:
    result = SerdePolicy.create(Account, PassOnly({"name", "zzz"}))

    assert result.unwrap_err() == "zzz not part of model Account"


def test_create_rejects_a_foreign_policy_for_a_name_that_is_not_a_relation() -> None:
    result = SerdePolicy.create(Account, PassAll(), {"name": _policy(PassAll())})

    assert result.unwrap_err() == "name not relation of Account"


def test_create_validates_nested_policies_against_the_related_model() -> None:
    result = SerdePolicy.create(Account, PassAll(), {"parent": _policy(PassOnly({"zzz"}))})

    assert result.unwrap_err() == "zzz not part of model Account"


def test_create_accepts_a_valid_tree_and_iterates_its_relations() -> None:
    policy = SerdePolicy.create(JournalLine, PassAll(), {"account": _policy(PassOnly({"name"}))}).unwrap()

    assert [name for name, _ in policy] == ["account"]


def test_the_builder_defaults_to_pass_all() -> None:
    policy = SerdePolicy.for_model(Account).build().unwrap()

    assert isinstance(policy.field_filter, PassAll)


def test_the_builder_builds_each_root_filter() -> None:
    only = SerdePolicy.for_model(Account).only("name", "iban").build().unwrap()
    passed_none = SerdePolicy.for_model(Account).pass_none().build().unwrap()
    everything = SerdePolicy.for_model(Account).pass_all().build().unwrap()

    assert only.field_filter == PassOnly({"name", "iban"})
    assert isinstance(passed_none.field_filter, PassNone)
    assert isinstance(everything.field_filter, PassAll)


def test_the_builder_rejects_two_roots() -> None:
    result = SerdePolicy.for_model(Account).only("name").pass_none().build()

    assert result.unwrap_err() == "Conflicting root filters specified"


def test_the_builder_requires_pass_only_to_name_every_relation_it_configures() -> None:
    result = SerdePolicy.for_model(Account).only("name").relation("parent", _policy(PassId())).build()

    assert result.unwrap_err() == "PassOnly root must include relations: {'parent'}"


def test_the_builder_validates_through_create() -> None:
    result = SerdePolicy.for_model(Account).only("zzz").build()

    assert result.unwrap_err() == "zzz not part of model Account"


def test_the_builder_attaches_relation_policies() -> None:
    policy = (
        SerdePolicy.for_model(JournalLine)
        .only("quantity", "account")
        .relation("account", _policy(PassOnly({"name"})))
        .build()
        .unwrap()
    )

    assert [(name, sub.field_filter) for name, sub in policy] == [("account", PassOnly({"name"}))]


def test_the_serializer_encodes_the_selected_columns_and_omits_the_primary_key() -> None:
    record = Serializer.serialize(_line(), _QUANTITY_ONLY)

    assert record == Record(id="1", fields={"quantity": "1.50", "cost": None, "is_debit": "True"})


def test_the_serializer_gives_a_relation_without_a_policy_as_an_id_only_record() -> None:
    record = Serializer.serialize(_line(), _policy(PassOnly({"quantity", "account"})))

    assert record == Record(id="1", fields={"quantity": "1.50", "account": Record(id="3")})


def test_the_serializer_pass_all_covers_every_column_and_relation() -> None:
    record = Serializer.serialize(_line(), _policy(PassAll(), price_unit=PassNone()))

    assert record is not None and record.fields is not None
    assert set(record.fields) == {
        "entry_id", "account_id", "unit_id", "quantity", "unit_price", "cost", "price_unit_id",
        "is_debit", "created_at", "deleted_at", "entry", "account", "unit",
    }  # fmt: skip
    assert record.fields["unit"] == Record(id="9")


def test_the_serializer_omits_a_relation_that_passes_none() -> None:
    record = Serializer.serialize(_line(), _policy(PassOnly({"quantity", "account"}), account=PassNone()))

    assert record == Record(id="1", fields={"quantity": "1.50"})


def test_the_serializer_skips_an_unset_relation() -> None:
    line = _line()
    line.account = None  # type: ignore[assignment]

    record = Serializer.serialize(line, _policy(PassOnly({"account"})))

    assert record == Record(id="1", fields=None)


def test_the_serializer_returns_none_for_a_passed_none_root_and_an_id_for_an_id_root() -> None:
    assert Serializer.serialize(_line(), _policy(PassNone())) is None
    assert Serializer.serialize(_line(), _policy(PassId())) == Record(id="1")


@pytest.mark.xfail(
    strict=True,
    raises=AttributeError,
    reason="a relation with a field filter is walked again on the parent instance, which has no such column",
)
def test_the_serializer_serializes_a_relation_with_its_own_field_filter() -> None:
    policy = _policy(PassOnly({"account"}), account=PassOnly({"name"}))

    record = Serializer.serialize(_line(), policy)

    assert record == Record(id="1", fields={"account": Record(id="3", fields={"name": "Cash"})})


def test_flattened_columns_lists_selected_columns_then_relation_ids() -> None:
    assert flattened_columns(JournalLine, _policy(PassOnly({"quantity", "is_debit", "account"}))) == [
        "quantity",
        "is_debit",
        "account.id",
    ]


def test_flattened_columns_descends_into_a_relation_with_a_field_filter() -> None:
    policy = _policy(PassOnly({"quantity", "account"}), account=PassOnly({"name", "type"}))

    assert flattened_columns(JournalLine, policy) == ["quantity", "account.id", "account.name", "account.type"]


def test_flattened_columns_of_a_passed_none_root_is_empty() -> None:
    assert flattened_columns(JournalLine, _policy(PassNone())) == []


def test_the_flattener_turns_a_nested_record_into_dotted_paths() -> None:
    record = Record(
        id="1",
        fields={
            "quantity": "1.50",
            "account": Record(id="3", fields={"name": "Cash", "parent": Record(id="2")}),
            "unit": Record(id="9"),
        },
    )

    assert RecordFlattener.flatten(record) == Record(
        id="1",
        fields={
            "quantity": "1.50",
            "account.id": "3",
            "account.name": "Cash",
            "account.parent.id": "2",
            "unit.id": "9",
        },
    )


def test_the_flattener_gives_a_record_without_fields_an_empty_dict() -> None:
    assert RecordFlattener.flatten(Record(id="1")) == Record(id="1", fields={})


def test_a_record_counts_and_sets_its_fields() -> None:
    record = Record(id="1", fields={})
    record["a"] = "x"

    assert (len(record), record["a"], len(Record(id="2"))) == (1, "x", 0)


_ACCOUNT_POLICY = _policy(PassOnly({"quantity", "is_debit", "cost", "account", "unit"}), account=PassOnly({"name"}))
_FLAT = Record(
    id="1",
    fields={
        "quantity": "1.50",
        "is_debit": "False",
        "cost": None,
        "account.id": "3",
        "account.name": "Cash",
        "unit.id": "9",
    },
)


def test_the_flat_record_decoder_types_every_field_and_relation_id() -> None:
    result = FlatRecordDecoder.decode(JournalLine, _FLAT, _ACCOUNT_POLICY)

    assert result == Record(
        id="1",
        fields={
            "quantity": Decimal("1.50"),
            "is_debit": False,
            "cost": None,
            "account.id": 3,
            "account.name": "Cash",
            "unit.id": 9,
        },
    )


def test_the_flat_record_decoder_ignores_paths_the_record_lacks_or_the_policy_hides() -> None:
    record = Record(id="1", fields={"quantity": "2", "entry_id": "5"})

    result = FlatRecordDecoder.decode(JournalLine, record, _QUANTITY_ONLY)

    assert result == Record(id="1", fields={"quantity": Decimal(2)})


def test_the_model_deserializer_builds_the_instance_and_its_related_instances() -> None:
    line = ModelDeserializer.deserialize(JournalLine, _FLAT, _ACCOUNT_POLICY)

    assert isinstance(line, JournalLine)
    assert (line.quantity, line.is_debit, line.cost) == (Decimal("1.50"), False, None)
    assert isinstance(line.account, Account)
    assert (line.account.id, line.account.name) == ("3", "Cash")
    assert isinstance(line.unit, Unit) and line.unit.id == "9"


def test_the_model_deserializer_does_not_decode_primary_keys() -> None:
    line = ModelDeserializer.deserialize(JournalLine, _FLAT, _ACCOUNT_POLICY)

    assert line.id == "1"


def test_the_model_deserializer_leaves_unmentioned_fields_unset() -> None:
    line = ModelDeserializer.deserialize(JournalLine, Record(id="1", fields={"quantity": "2"}), _QUANTITY_ONLY)

    assert line.quantity == Decimal(2)
    assert line.cost is None and line.account is None
