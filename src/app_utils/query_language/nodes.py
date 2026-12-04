"""Immutable query expressions and evaluation, independent of tokenization."""

from collections.abc import Iterable, Mapping, Sized
from dataclasses import dataclass
from itertools import chain
import operator
import re
from types import GeneratorType
from typing import Any, Protocol

from .exceptions import ArgumentTypeError, ResultPrint, WrongMethodError

VECTOR_TYPES = (list, tuple, GeneratorType, chain)
COMPARISONS = {
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
    "==": operator.eq,
    "!=": operator.ne,
}
METHODS = frozenset(("len", "split", "any", "all", "lower", "upper", "reduce", "print"))


class Expression(Protocol):
    def compute(self, mapping: Mapping) -> Any: ...


@dataclass(frozen=True, slots=True)
class Literal:
    value: object

    def compute(self, mapping):
        return self.value


@dataclass(frozen=True, slots=True)
class Field:
    path: tuple[str, ...]

    def compute(self, mapping):
        results = []

        def visit(entry, depth):
            if entry is None:
                return
            if depth == len(self.path):
                results.append(list(entry) if isinstance(entry, Mapping) else entry)
                return
            key = self.path[depth]
            if key.startswith("d_$"):
                numeric = key[3:]
                try:
                    key = float(numeric)
                except ValueError:
                    return
                if isinstance(entry, (list, tuple)):
                    if key.is_integer() and -len(entry) <= key < len(entry):
                        visit(entry[int(key)], depth + 1)
                    return
            if key == "$ANY":
                if isinstance(entry, Mapping):
                    entries = entry.values()
                elif isinstance(entry, Iterable):
                    entries = entry
                else:
                    return
                for value in entries:
                    visit(value, depth + 1)
            elif isinstance(entry, Mapping):
                visit(entry if key == "$SELF" else entry.get(key), depth + 1)

        visit(mapping, 0)
        # Preserve the language's scalar result for a single matching branch.
        if not results:
            return [] if "$ANY" in self.path else None
        return results[0] if len(results) == 1 else results


@dataclass(frozen=True, slots=True)
class Unary:
    operand: Expression

    def compute(self, mapping):
        value = self.operand.compute(mapping)
        return (
            (not item for item in value)
            if isinstance(value, VECTOR_TYPES)
            else not value
        )


@dataclass(frozen=True, slots=True)
class Binary:
    operator: str
    left: Expression
    right: Expression

    def compute(self, mapping):
        left, right = self.left.compute(mapping), self.right.compute(mapping)

        def scalar(a, b):
            if self.operator == "and":
                return a and b if a else False
            if self.operator == "or":
                return True if a else b
            try:
                return COMPARISONS[self.operator](a, b)
            except TypeError as exc:
                raise ArgumentTypeError(
                    f"Cannot compare {type(a).__name__} and {type(b).__name__} using {self.operator}"
                ) from exc

        left_vector, right_vector = (
            isinstance(left, VECTOR_TYPES),
            isinstance(right, VECTOR_TYPES),
        )
        if left_vector and right_vector:
            # Every left item must see the complete right side, including when
            # that side was produced by a lazy method such as lower().
            right = tuple(right)
            if self.operator == "and":
                return (a and b for a in left for b in right)
            if self.operator == "or":
                return (a or b for a in left for b in right)
            return (scalar(a, b) for a in left for b in right)
        if left_vector:
            if self.operator == "and":
                return (a if right else False for a in left)
            if self.operator == "or":
                return (True if right else a for a in left)
            return (scalar(a, right) for a in left)
        if right_vector:
            return (scalar(left, b) for b in right)
        return scalar(left, right)


@dataclass(frozen=True, slots=True)
class Contains:
    pattern: re.Pattern
    operand: Expression

    def compute(self, mapping):
        collection = self.operand.compute(mapping)
        if collection is None:
            return False
        if isinstance(collection, str):
            return self.pattern.search(collection) is not None
        if not isinstance(collection, Iterable):
            raise ArgumentTypeError(
                "Regex membership expects a string or an iterable of strings"
            )
        found = False
        for value in collection:
            if not isinstance(value, str):
                raise ArgumentTypeError(
                    f"Regex membership expects strings, got {type(value).__name__}"
                )
            found = self.pattern.search(value) is not None or found
        return found


def apply_method(name, value):
    if name == "print":
        raise ResultPrint(
            list(value) if isinstance(value, (GeneratorType, chain)) else value
        )
    if name == "len":
        if isinstance(value, Sized):
            return len(value)
        return sum(1 for _ in value) if isinstance(value, Iterable) else 0
    if name in ("any", "all"):
        if value is None:
            return False
        if not isinstance(value, Iterable):
            raise ArgumentTypeError(
                f"{name}() expects an iterable, got {type(value).__name__}"
            )
        return any(value) if name == "any" else all(value)
    if name == "reduce":
        if value is None:
            return []
        if not isinstance(value, Iterable):
            raise ArgumentTypeError("reduce() expects nested collections")
        collections = list(value)
        if any(not isinstance(item, VECTOR_TYPES) for item in collections):
            raise ArgumentTypeError(
                "reduce() expects nested collections, not strings or scalar values"
            )
        return chain.from_iterable(collections)
    if name in ("split", "lower", "upper"):
        if value is None:
            return [] if name == "split" else ""

        def transform(item):
            if not isinstance(item, str):
                raise ArgumentTypeError(
                    f"{name}() expects strings, got {type(item).__name__}"
                )
            return item.split(" ") if name == "split" else getattr(item, name)()

        if isinstance(value, str):
            return transform(value)
        if not isinstance(value, Iterable):
            raise ArgumentTypeError(
                f"{name}() expects a string or an iterable of strings"
            )
        return (transform(item) for item in value)
    raise WrongMethodError(f"Unknown method: {name}")


@dataclass(frozen=True, slots=True)
class Call:
    name: str
    operand: Expression

    def compute(self, mapping):
        return apply_method(self.name, self.operand.compute(mapping))
