"""Context-free query tokens with source positions; grammar belongs to Parser."""

from dataclasses import dataclass
from enum import Enum, auto

from .exceptions import QuerySyntaxError


class TokenType(Enum):
    ATOM = auto()
    OPERATOR = auto()
    NOT = auto()
    AND = auto()
    OR = auto()
    IN = auto()
    LPAREN = auto()
    RPAREN = auto()
    LBRACKET = auto()
    RBRACKET = auto()
    COMMA = auto()
    EOF = auto()


@dataclass(frozen=True, slots=True)
class Token:
    kind: TokenType
    value: str
    start: int
    end: int
    quoted: bool = False


def syntax_error(source, position, message, exception=QuerySyntaxError):
    raise exception(
        f"{message} at column {position + 1}\n{source}\n{' ' * position}^", caught=True
    )


class Tokenizer:
    _punctuation = {
        "(": TokenType.LPAREN,
        ")": TokenType.RPAREN,
        "[": TokenType.LBRACKET,
        "]": TokenType.RBRACKET,
        ",": TokenType.COMMA,
    }
    _keywords = {
        "not": TokenType.NOT,
        "and": TokenType.AND,
        "or": TokenType.OR,
        "in": TokenType.IN,
    }

    def __init__(self, expression: str):
        self.expression = expression

    def tokenize(self) -> list[Token]:
        source, tokens, position = self.expression, [], 0
        while position < len(source):
            char = source[position]
            if char.isspace():
                position += 1
                continue
            start = position
            if char == '"':
                position += 1
                value = []
                while position < len(source) and source[position] != '"':
                    if (
                        source[position] == "\\"
                        and position + 1 < len(source)
                        and source[position + 1] in ('"', "\\")
                    ):
                        position += 1
                    value.append(source[position])
                    position += 1
                if position == len(source):
                    syntax_error(source, start, "Unclosed quoted token")
                position += 1
                tokens.append(
                    Token(TokenType.ATOM, "".join(value), start, position, quoted=True)
                )
                continue
            if char in self._punctuation:
                position += 1
                tokens.append(Token(self._punctuation[char], char, start, position))
                continue
            if char in "<>=!":
                position += 1
                if position < len(source) and source[position] == "=":
                    position += 1
                value = source[start:position]
                if value not in ("<", "<=", ">", ">=", "==", "!="):
                    syntax_error(source, start, f"Unknown operator {value!r}")
                tokens.append(Token(TokenType.OPERATOR, value, start, position))
                continue
            while (
                position < len(source)
                and not source[position].isspace()
                and source[position] not in '()[],<>=!"'
            ):
                position += 1
            value = source[start:position]
            tokens.append(
                Token(self._keywords.get(value, TokenType.ATOM), value, start, position)
            )
        tokens.append(Token(TokenType.EOF, "", len(source), len(source)))
        return tokens

    def get_tokens(self):
        return self.tokenize()
