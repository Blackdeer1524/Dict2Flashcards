from src.app_utils.query_language.query_processing import get_card_filter


def test_unary_not_evaluates_vector():
    assert list(get_card_filter("not values")({"values": [True, False, 0]})) == [False, True, True]


def test_missing_negative_index_is_not_an_index_error():
    assert get_card_filter("values[d_$-9]")({"values": [1, 2]}) is None


def test_empty_wildcard():
    assert get_card_filter("$ANY")({}) == []
