from typing import Any, Callable, Mapping

from .parser import Parser
from .tokenizer import Tokenizer


def get_card_filter(expression: str) -> Callable[[Mapping], Any]:
    tokens = Tokenizer(expression).tokenize()
    return Parser(tokens, expression).parse().compute
