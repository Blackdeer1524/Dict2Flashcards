"""Compatibility imports; query compilation now uses tokenizer.py and parser.py."""

from .parser import Parser
from .tokenizer import Token, Tokenizer, TokenType


class EvaluationTree:
    """Compatibility wrapper for callers of construct()/get_master_node()."""

    def __init__(self, tokens):
        self.tokens = tokens
        self.root = None

    def construct(self):
        self.root = Parser(self.tokens).parse()

    def get_master_node(self):
        if self.root is None:
            self.construct()
        return self.root
