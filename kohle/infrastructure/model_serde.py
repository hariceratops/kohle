from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, Generic, TypeVar

from sqlalchemy.inspection import inspect

from kohle.core.result import Result
from kohle.infrastructure.value_codec import decode_value, encode_value

T = TypeVar("T")


class PassNone:
    pass


class PassId:
    pass


class PassAll:
    pass


@dataclass(slots=True)
class PassOnly:
    fields: set[str]


FieldFilter = PassNone | PassId | PassAll | PassOnly


@dataclass(slots=True)
class Record:
    id: str
    fields: dict[str, Any] | None = None

    def __len__(self):
        return len(self.fields) if self.fields else 0

    # A record without fields raises TypeError here; callers must create it with fields={}.
    def __getitem__(self, key):
        return self.fields[key]

    def __setitem__(self, key, value):
        self.fields[key] = value


class SerdePolicy(Generic[T]):
    def __init__(self, field_filter, relation_policies: dict[str, SerdePolicy]) -> None:
        self.field_filter = field_filter
        self.relation_policies = relation_policies

    def __iter__(self) -> Iterator[tuple[str, SerdePolicy]]:
        return iter(self.relation_policies.items())

    @classmethod
    def create(cls, model: type[T], field_filter, relation_policies: dict[str, SerdePolicy] | None = None):
        mapper = inspect(model)
        columns = {c.key for c in mapper.columns}
        relations = {r.key: r.mapper.class_ for r in mapper.relationships}
        valid_fields = columns | relations.keys()

        if isinstance(field_filter, PassOnly):
            for field in field_filter.fields:
                if field not in valid_fields:
                    return Result.err(f"{field} not part of model {model.__name__}")

        relation_policies = relation_policies or {}
        validated_relations: dict[str, SerdePolicy] = {}

        for key, sub_policy in relation_policies.items():
            if key not in relations:
                return Result.err(f"{key} not relation of {model.__name__}")

            related_model = relations[key]

            result = cls.create(related_model, sub_policy.field_filter, sub_policy.relation_policies)
            if result.is_err:
                return result
            validated_relations[key] = result.unwrap()

        return Result.ok(cls(field_filter, validated_relations))

    @staticmethod
    def for_model(model: type[T]) -> PolicyBuilder[T]:
        return PolicyBuilder(model)


class PolicyBuilder(Generic[T]):
    def __init__(self, model: type[T]) -> None:
        self.model: type[T] = model
        self._filter: FieldFilter | None = None
        self._relations: dict[str, SerdePolicy] = {}
        self._error: str | None = None

    def _set_filter(self, field_filter: FieldFilter) -> PolicyBuilder[T]:
        if self._filter is not None:
            self._error = "Conflicting root filters specified"
            return self
        self._filter = field_filter
        return self

    def only(self, *fields: str) -> PolicyBuilder[T]:
        return self._set_filter(PassOnly(set(fields)))

    def pass_all(self) -> PolicyBuilder[T]:
        return self._set_filter(PassAll())

    def pass_none(self) -> PolicyBuilder[T]:
        return self._set_filter(PassNone())

    def relation(self, name: str, policy: SerdePolicy) -> PolicyBuilder[T]:
        self._relations[name] = policy
        return self

    def build(self) -> Result[SerdePolicy[T], str]:
        if self._error:
            return Result.err(self._error)

        field_filter: FieldFilter = self._filter or PassAll()

        if isinstance(field_filter, PassOnly):
            missing = set(self._relations) - field_filter.fields
            if missing:
                return Result.err(f"PassOnly root must include relations: {missing}")

        return SerdePolicy.create(self.model, field_filter, self._relations)


class PolicyTraversal:
    """
    Traverses a validated Policy tree and emits flattened paths. This traversal is reused by serializer and column generator.
    """
    @staticmethod
    def walk(model: type, policy: SerdePolicy, visit_column, visit_relation, prefix: str = "") -> None:
        mapper = inspect(model)
        pk_column = mapper.primary_key[0]
        field_filter = policy.field_filter

        if isinstance(field_filter, PassNone):
            return

        allowed_fields: set[str] | None = None
        if isinstance(field_filter, PassOnly):
            allowed_fields = field_filter.fields

        for column in mapper.columns:
            if column.key == pk_column.key:
                continue
            if allowed_fields and column.key not in allowed_fields:
                continue
            path = f"{prefix}{column.key}" if prefix else column.key
            visit_column(path, column)

        for relationship in mapper.relationships:
            key = relationship.key
            if allowed_fields and key not in allowed_fields:
                continue

            sub_policy = policy.relation_policies.get(key)
            if sub_policy is None:
                sub_policy = SerdePolicy(PassId(), {})

            relation_prefix = f"{prefix}{key}." if prefix else f"{key}."
            visit_relation(relation_prefix, relationship, sub_policy)

            if isinstance(sub_policy.field_filter, PassId):
                continue

            PolicyTraversal.walk(relationship.mapper.class_, sub_policy, visit_column, visit_relation, relation_prefix)


class Serializer(Generic[T]):
    @staticmethod
    def serialize(instance: T, policy: SerdePolicy[T]) -> Record | None:
        mapper = inspect(instance.__class__)
        pk_column = mapper.primary_key[0]
        record_id = str(getattr(instance, pk_column.key))

        if isinstance(policy.field_filter, PassNone):
            return None

        if isinstance(policy.field_filter, PassId):
            return Record(id=record_id)

        fields: dict[str, str | Record] = {}

        def visit_column(path, column):
            value = getattr(instance, column.key)
            fields[path] = encode_value(value)

        def visit_relation(prefix, relationship, sub_policy):
            key = relationship.key
            related = getattr(instance, key)

            if related is None:
                return

            related_mapper = inspect(related.__class__)
            related_pk = related_mapper.primary_key[0]

            related_id = str(getattr(related, related_pk.key))

            if isinstance(sub_policy.field_filter, PassNone):
                return

            if isinstance(sub_policy.field_filter, PassId):
                fields[prefix[:-1]] = Record(id=related_id)
                return

            nested = Serializer.serialize(related, sub_policy)

            if nested:
                fields[prefix[:-1]] = nested

        PolicyTraversal.walk(instance.__class__, policy, visit_column, visit_relation)

        return Record(id=record_id, fields=fields if fields else None)


def flattened_columns(model: type, policy: SerdePolicy) -> list[str]:
    columns: list[str] = []

    def visit_column(path, column):
        columns.append(path)

    def visit_relation(prefix, relationship, sub_policy):
        relation_name = prefix[:-1]
        columns.append(f"{relation_name}.id")

    PolicyTraversal.walk(model, policy, visit_column, visit_relation)
    return columns


class RecordFlattener:
    @staticmethod
    def flatten(record: Record) -> Record:
        flat: dict[str, str] = {}

        def walk(prefix: str, rec: Record):
            if rec.fields is None:
                return

            for key, value in rec.fields.items():
                path = key if prefix == "" else f"{prefix}.{key}"
                if isinstance(value, Record):
                    flat[f"{path}.id"] = value.id
                    if value.fields:
                        walk(path, value)
                else:
                    flat[path] = value

        walk("", record)
        return Record(id=record.id, fields=flat)


class ModelDeserializer(Generic[T]):
    @staticmethod
    def deserialize(model: type[T], record: Record, policy: SerdePolicy[T]) -> T:
        """
        Reconstructs a SQLAlchemy model instance from a flattened Record
        using the validated Policy tree.
        """
        instance = model()
        mapper = inspect(model)
        pk_column = mapper.primary_key[0]

        # set root id
        setattr(instance, pk_column.key, record.id)
        flat = record.fields or {}
        # cache created relation instances
        relation_instances: dict[str, Any] = {}

        def visit_column(path: str, column):
            if path not in flat:
                return

            converted = decode_value(column, flat[path])

            # root column
            if "." not in path:
                setattr(instance, column.key, converted)
                return

            # nested column
            relation_name, field_name = path.split(".", 1)
            related_instance = relation_instances.get(relation_name)
            if related_instance is None:
                return
            setattr(related_instance, field_name, converted)


        def visit_relation(prefix: str, relationship, sub_policy):
            relation_name = prefix[:-1]
            id_key = f"{relation_name}.id"

            if id_key not in flat:
                return

            related_model = relationship.mapper.class_
            related_mapper = inspect(related_model)
            related_pk = related_mapper.primary_key[0]
            related_instance = related_model()
            setattr(related_instance, related_pk.key, flat[id_key])
            setattr(instance, relation_name, related_instance)
            relation_instances[relation_name] = related_instance

        PolicyTraversal.walk(model, policy, visit_column, visit_relation)
        return instance


class FlatRecordDecoder:
    @staticmethod
    def decode(model: type[T], record: Record, policy: SerdePolicy[T]) -> Record:
        """
        Converts flattened Record[str] → Record[typed] using SQLAlchemy
        column types discovered through the policy traversal.
        """

        flat = record.fields or {}
        converted: dict[str, Any] = {}

        def visit_column(path: str, column):
            if path not in flat:
                return

            converted[path] = decode_value(column, flat[path])

        def visit_relation(prefix: str, relationship, sub_policy):
            relation_name = prefix[:-1]
            id_key = f"{relation_name}.id"

            if id_key not in flat:
                return

            related_model = relationship.mapper.class_
            related_mapper = inspect(related_model)
            related_pk = related_mapper.primary_key[0]

            converted[id_key] = decode_value(related_pk, flat[id_key])

        PolicyTraversal.walk(model, policy, visit_column, visit_relation)

        return Record(
            id=record.id,
            fields=converted
        )
