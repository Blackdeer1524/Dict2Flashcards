from collections.abc import Iterator

import pytest

from src.app_utils.query_language import Parser, Tokenizer, TokenType
from src.app_utils.query_language.exceptions import (
    ArgumentTypeError,
    QueryLangException,
    QuerySyntaxError,
)
from src.app_utils.query_language.query_processing import get_card_filter


def test_unary_not_evaluates_vector():
    assert list(get_card_filter("not values")({"values": [True, False, 0]})) == [
        False,
        True,
        True,
    ]


def test_missing_negative_index_is_not_an_index_error():
    assert get_card_filter("values[d_$-9]")({"values": [1, 2]}) is None


def test_empty_wildcard():
    assert get_card_filter("$ANY")({}) == []


def materialize(value):
    if isinstance(value, (Iterator, list, tuple)):
        return [materialize(item) for item in value]
    return value


def test_tokenizer_reports_spans_without_validating_grammar():
    tokens = Tokenizer('word>=2 and "two words"').tokenize()
    assert [(token.kind, token.value, token.start, token.end) for token in tokens] == [
        (TokenType.ATOM, "word", 0, 4),
        (TokenType.OPERATOR, ">=", 4, 6),
        (TokenType.ATOM, "2", 6, 7),
        (TokenType.AND, "and", 8, 11),
        (TokenType.ATOM, "two words", 12, 23),
        (TokenType.EOF, "", 23, 23),
    ]
    tokens = Tokenizer("one two").tokenize()
    with pytest.raises(QuerySyntaxError):
        Parser(tokens, "one two").parse()


@pytest.mark.parametrize(
    "query,expected",
    [
        ("", True),
        ("  \n ", True),
        ("1 or 0 and 0", True),
        ("(1 or 0) and 0", False),
        ("not 1 == 0", True),
        ("not (1 == 0)", True),
        ("not not 1", True),
        ("1 or not 1", True),
        ("2>1 and 3<=3", True),
        ("0 == 1 == 0", True),
        ("-1.5<0 and 1e2==100", True),
        ("any(values>1)", True),
        ("all(values>0)", False),
        ("len(split(text)) == 3", True),
        ("len(missing)", 0),
        ("split(missing)", []),
        ("lower(missing)", ""),
        ("any(missing)", False),
        ("all(missing)", False),
        ("missing == 0", False),
        ("END", "sentinel is a valid field name"),
    ],
)
def test_precedence_methods_and_numeric_literals(query, expected):
    mapping = {
        "values": [0, 1, 2],
        "text": "one two three",
        "END": "sentinel is a valid field name",
    }
    assert materialize(get_card_filter(query)(mapping)) == expected


@pytest.mark.parametrize(
    "query,expected",
    [
        ('tags["level name"]', "B2"),
        ('"tags[level name]"', "B2"),
        (r'"field \"quoted\""', "escaped field"),
        ('"and"', "keyword field"),
        ("values[d_$-1]", 20),
        ("values[d_$20]", None),
        ("values[d_$-20]", None),
        ("f_$d_$1.5", "fractional key"),
        ("f_$1", "string key"),
        ("branches[$ANY][value]", ["first", "second"]),
        ("branches[$SELF]", ["a", "b"]),
        ("one[$ANY][value]", "only"),
    ],
)
def test_field_paths_quotes_numeric_keys_and_wildcards(query, expected):
    mapping = {
        "tags": {"level name": "B2"},
        'field "quoted"': "escaped field",
        "and": "keyword field",
        "values": [10, 20],
        1.5: "fractional key",
        "1": "string key",
        "branches": {"a": {"value": "first"}, "b": {"value": "second"}},
        "one": {"a": {"value": "only"}},
    }
    assert materialize(get_card_filter(query)(mapping)) == expected


def test_vector_cross_product_replays_right_iterator_and_filter_is_reusable():
    compiled = get_card_filter("left == lower(right)")
    data = {"left": ["a", "b"], "right": ["A", "B"]}
    assert list(compiled(data)) == [True, False, False, True]
    assert list(compiled(data)) == [True, False, False, True]
    assert list(compiled({"left": ["c"], "right": ["C", "D"]})) == [True, False]


@pytest.mark.parametrize(
    "query,expected",
    [
        ("left and 1", [0, 2]),
        ("left or 0", [0, 2]),
        ("0 and left", [False, False]),
        ("1 or left", [True, True]),
        ("left and right", [0, 0, 3, 0]),
        ("left or right", [3, 0, 2, 2]),
        ("not left", [True, False]),
    ],
)
def test_legacy_vector_logic_values(query, expected):
    assert list(get_card_filter(query)({"left": [0, 2], "right": [3, 0]})) == expected


@pytest.mark.parametrize(
    "query,expected",
    [
        ("abc in lower(names)", True),
        ("xyz in lower(names)", False),
        ('"[A-Z]+" in names', True),
        (r'"\d+" in word', True),
        ("123 in word", True),
        ("anything in missing", False),
    ],
)
def test_regex_membership_uses_pattern_text_and_accepts_method_iterators(
    query, expected
):
    assert (
        get_card_filter(query)({"names": ["ABC", "DEF"], "word": "abc123"}) is expected
    )


@pytest.mark.parametrize(
    "query",
    [
        "(",
        ")",
        "a b",
        "a and",
        "a and or b",
        "a in",
        "len()",
        "len(a,b)",
        "unknown(a)",
        "a[",
        "a]",
        "a[]",
        "a[b][",
        "a[b]tail",
        "a[[b]]",
        '"unterminated',
        "a = 1",
        "a ! 1",
        '"(" in names',
    ],
)
def test_malformed_queries_raise_language_errors_with_source_positions(query):
    with pytest.raises(QueryLangException) as error:
        get_card_filter(query)
    assert "column" in str(error.value) and "^" in str(error.value)


@pytest.mark.parametrize(
    "query", ["split(2)", "lower(2)", "all(2)", "reduce(2)", "a in 2", "word < 2"]
)
def test_invalid_operand_types_raise_language_errors(query):
    with pytest.raises(ArgumentTypeError):
        materialize(get_card_filter(query)({"word": "text"}))


def test_parser_does_not_mutate_tokens_and_can_reparse():
    tokens = Tokenizer("any(values>0)").tokenize()
    original = list(tokens)
    parser = Parser(tokens, "any(values>0)")
    assert parser.parse().compute({"values": [0, 1]})
    assert not parser.parse().compute({"values": [0]})
    assert tokens == original


def test_excessive_nesting_reports_a_language_error():
    with pytest.raises(QuerySyntaxError, match="nesting is too deep"):
        get_card_filter("(" * 2000 + "word" + ")" * 2000)
