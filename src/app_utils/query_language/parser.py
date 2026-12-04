"""Recursive-descent parser with explicit precedence and no token rewriting.

Precedence, highest first: calls/paths/regex membership, not, comparisons,
and, or. Comparisons associate left, as in the original query language.
Quoted atoms remain field names (or regex patterns before `in`), not literals.
"""

import re

from .exceptions import QuerySyntaxError, WrongMethodError
from .nodes import Binary, Call, Contains, Field, Literal, METHODS, Unary
from .tokenizer import TokenType as T, syntax_error

_NUMBER = re.compile(r"-?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?\Z")


class Parser:
    def __init__(self, tokens, source=""):
        self.source = source
        self.tokens = tuple(tokens)
        self.position = 0

    @property
    def current(self):
        return self.tokens[self.position]

    def advance(self):
        token = self.current
        self.position += 1
        return token

    def match(self, kind):
        if self.current.kind == kind:
            return self.advance()
        return None

    def expect(self, kind, message):
        token = self.match(kind)
        if token is None:
            self.error(message)
        return token

    def error(self, message, token=None, exception=QuerySyntaxError):
        token = token or self.current
        syntax_error(self.source, token.start, message, exception)

    def parse(self):
        self.position = 0
        if self.current.kind == T.EOF:
            return Literal(True)
        try:
            node = self.parse_or()
        except RecursionError:
            self.error("Query nesting is too deep")
        self.expect(T.EOF, "Unexpected token after expression")
        return node

    def parse_or(self):
        node = self.parse_and()
        while self.match(T.OR):
            node = Binary("or", node, self.parse_and())
        return node

    def parse_and(self):
        node = self.parse_comparison()
        while self.match(T.AND):
            node = Binary("and", node, self.parse_comparison())
        return node

    def parse_comparison(self):
        node = self.parse_unary()
        while self.current.kind == T.OPERATOR:
            operator = self.advance().value
            node = Binary(operator, node, self.parse_unary())
        return node

    def parse_unary(self):
        if self.match(T.NOT):
            return Unary(self.parse_unary())
        return self.parse_membership()

    def parse_membership(self):
        start = self.position
        node = self.parse_primary()
        if self.match(T.IN):
            if (
                not isinstance(node, (Field, Literal))
                or self.tokens[start].kind != T.ATOM
            ):
                self.error(
                    "The left operand of 'in' must be a regex pattern",
                    self.tokens[start],
                )
            # Membership uses the pattern text, rather than looking it up as a
            # field or interpreting a numeric pattern as a numeric literal.
            parts = self.tokens[start : self.position - 1]
            pattern = "".join(token.value for token in parts)
            try:
                compiled = re.compile(pattern)
            except re.error as exc:
                self.error(f"Invalid regular expression: {exc}", self.tokens[start])
            node = Contains(compiled, self.parse_membership())
        return node

    def parse_primary(self):
        if self.match(T.LPAREN):
            node = self.parse_or()
            self.expect(T.RPAREN, "Expected ')' to close expression")
            return node
        atom = self.expect(
            T.ATOM, "Expected a field, number, method call, or parenthesized expression"
        )
        if self.match(T.LPAREN):
            if atom.value not in METHODS:
                self.error(f"Unknown method: {atom.value}", atom, WrongMethodError)
            operand = self.parse_or()
            self.expect(T.RPAREN, "Expected ')' after the method's single argument")
            return Call(atom.value, operand)
        path = [atom.value]
        while self.match(T.LBRACKET):
            if self.current.kind not in (T.ATOM, T.NOT, T.AND, T.OR, T.IN, T.OPERATOR):
                self.error("Expected one field key inside brackets")
            path.append(self.advance().value)
            self.expect(T.RBRACKET, "Expected ']' after field key")
        if len(path) == 1 and _NUMBER.fullmatch(path[0]):
            return Literal(float(path[0]))
        if path[0].startswith("f_$"):
            path[0] = path[0][3:]
        # A quoted full field path was supported by the original language.
        if (
            atom.quoted
            and len(path) == 1
            and "[" in path[0]
            and self.current.kind != T.IN
        ):
            match = re.fullmatch(r"([^\[\]]+)((?:\[[^\[\]]+\])*)", path[0])
            if match is None:
                self.error("Expected a field path", atom)
            path = [match[1], *re.findall(r"\[([^\[\]]+)\]", match[2])]
        return Field(tuple(path))
