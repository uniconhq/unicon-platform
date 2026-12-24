"""A formula as one line of text, such as `sum(tests.score) / count(tests)`,
read into nodes that each keep the place of the text they came from, so a
problem the check finds can be pointed at the text it is about.

Only `and`, `or` and `not` are words of the formula: every other word is a
name. A `?` is a part not written yet.
"""

import re
from collections.abc import Collection, Iterator
from dataclasses import dataclass
from decimal import Decimal

from unicon.domain.blocks.catalogue import Scope
from unicon.domain.blocks.formula_words import NO_FORMULA

Span = tuple[int, int]
"""Where a node sits in the line: the offset it starts at and the one after it."""


@dataclass(frozen=True, slots=True)
class Number:
    text: str
    span: Span

    @property
    def number(self) -> int | Decimal:
        return number_of(self.text)


def number_of(text: str) -> int | Decimal:
    return Decimal(text) if "." in text else int(text)


@dataclass(frozen=True, slots=True)
class Text:
    text: str
    span: Span


@dataclass(frozen=True, slots=True)
class Name:
    name: str
    span: Span


@dataclass(frozen=True, slots=True)
class Hole:
    span: Span


@dataclass(frozen=True, slots=True)
class Group:
    inner: Node
    span: Span


@dataclass(frozen=True, slots=True)
class Field:
    """A column read off what a block gives, such as `first(all).verdict`."""

    record: Node
    name: str
    span: Span

    @property
    def name_span(self) -> Span:
        return (self.span[1] - len(self.name), self.span[1])


@dataclass(frozen=True, slots=True)
class Entry:
    """One `key: value` of a map."""

    key: str | int | Decimal
    value: Node
    span: Span


@dataclass(frozen=True, slots=True)
class Map:
    entries: tuple[Entry, ...]
    span: Span


@dataclass(frozen=True, slots=True)
class Arg:
    """One input given to a block."""

    name: str | None
    value: Node


@dataclass(frozen=True, slots=True)
class Call:
    """A block, or a symbol between two things (`op` the symbol), with the
    span of its name or symbol."""

    op: str
    args: tuple[Arg, ...]
    span: Span
    op_span: Span


Node = Number | Text | Name | Hole | Group | Field | Map | Call


@dataclass(frozen=True, slots=True)
class Unread:
    """Why a line cannot be read, and where."""

    message: str
    at: int


class _Stop(Exception):
    def __init__(self, unread: Unread) -> None:
        self.unread = unread


INFIX = {
    "or": 1,
    "and": 2,
    "<": 4,
    "<=": 4,
    ">": 4,
    ">=": 4,
    "==": 4,
    "!=": 4,
    "+": 5,
    "-": 5,
    "*": 6,
    "/": 6,
}
_COMPARE = 4
_CHAIN = frozenset({"+", "*", "and", "or"})
"""The symbols whose run, such as `a + b + c`, is one block."""


@dataclass(frozen=True, slots=True)
class _Token:
    kind: str
    text: str
    start: int
    end: int


_NAME = r"[A-Za-z_][A-Za-z0-9_]*+(?:\.[A-Za-z_][A-Za-z0-9_]*+)*+"
_TOKEN = re.compile(
    rf"""(?P<space>[ \t]+)
    | (?P<lp>\() | (?P<rp>\)) | (?P<lbrace>{{) | (?P<rbrace>}}) | (?P<colon>:) | (?P<comma>,)
    | (?P<hole>\?)
    | (?P<sym>[<>=!]= | [-+*/<>] | (?:and|or)(?![A-Za-z0-9_] | \.[A-Za-z_]))
    | "(?P<str>(?:\\["\\] | [^"])*+)"
    | (?<=\))\.(?P<field>{_NAME})
    | (?P<num>[0-9]++(?:\.[0-9]++ | (?!\.)))
    | (?P<id>{_NAME})""",
    re.VERBOSE,
)
_UNREAD = {
    "\n": "A formula is one line.",
    '"': 'This line cannot be read: a text has no closing ".',
    "=": "This line cannot be read: “same as” is written ==.",
    **dict.fromkeys("0123456789", "This line cannot be read: a number is cut off."),
}
"""Why no token starts at a character, where there is more to say than which one."""


def _tokens(source: str) -> Iterator[_Token]:
    index = 0
    while index < len(source):
        found = _TOKEN.match(source, index)
        if found is None:
            char = source[index]
            message = _UNREAD.get(char, f"This line cannot be read: “{char}”.")
            raise _Stop(Unread(message, index))
        kind = found.lastgroup
        assert kind is not None
        text = found[kind]
        if kind == "str":
            text = re.sub(r'\\(["\\])', r"\1", text)
        if kind != "space":
            yield _Token(kind, text, index, found.end())
        index = found.end()


def parse_formula(source: str) -> Node | Unread:
    if not source.strip():
        return Unread(NO_FORMULA, 0)
    try:
        tokens = list(_tokens(source))
        return _Parser(tokens, len(source)).line()
    except _Stop as stop:
        return stop.unread


class _Parser:
    def __init__(self, tokens: list[_Token], length: int) -> None:
        self.tokens = tokens
        self.end = _Token("end", "", length, length)
        self.index = 0

    def peek(self, ahead: int = 0) -> _Token:
        at = self.index + ahead
        return self.tokens[at] if at < len(self.tokens) else self.end

    def eat(self) -> _Token:
        token = self.peek()
        self.index += 1
        return token

    def fail(self, message: str) -> _Stop:
        return _Stop(Unread(message, self.peek().start))

    def expect(self, kind: str, missing: str) -> _Token:
        if self.peek().kind != kind:
            raise self.fail(f"This line cannot be read: a “{missing}” is missing.")
        return self.eat()

    def line(self) -> Node:
        node = self.level(1)
        if self.peek().kind != "end":
            raise self.fail("This line cannot be read: something is left over.")
        return node

    def level(self, tightness: int) -> Node:
        if tightness == 3:
            return self.negation()
        if tightness == 7:
            return self.unary()
        inner = tightness + 1
        node = self.level(inner)
        while (token := self.peek()).kind == "sym" and INFIX.get(token.text) == tightness:
            self.eat()
            right = self.level(inner)
            span = (node.span[0], right.span[1])
            if token.text in _CHAIN and isinstance(node, Call) and node.op == token.text:
                node = Call(token.text, (*node.args, Arg(None, right)), span, node.op_span)
            else:
                pair = (Arg(None, node), Arg(None, right))
                node = Call(token.text, pair, span, (token.start, token.end))
            if tightness == _COMPARE:
                break
        return node

    def negation(self) -> Node:
        token = self.peek()
        if token.kind != "id" or token.text != "not":
            return self.level(_COMPARE)
        self.eat()
        inner = self.negation()
        return Call(
            "not", (Arg(None, inner),), (token.start, inner.span[1]), (token.start, token.end)
        )

    def unary(self) -> Node:
        token = self.peek()
        if token.kind != "sym" or token.text != "-":
            return self.fields()
        self.eat()
        following = self.peek()
        if following.kind == "num":
            self.eat()
            return Number(f"-{following.text}", (token.start, following.end))
        inner = self.unary()
        zero = Number("0", (token.start, token.end))
        span = (token.start, inner.span[1])
        return Call("-", (Arg(None, zero), Arg(None, inner)), span, (token.start, token.end))

    def fields(self) -> Node:
        node = self.primary()
        while (token := self.peek()).kind == "field":
            self.eat()
            node = Field(node, token.text, (node.span[0], token.end))
        return node

    def primary(self) -> Node:
        token = self.peek()
        span = (token.start, token.end)
        match token.kind:
            case "num":
                self.eat()
                return Number(token.text, span)
            case "str":
                self.eat()
                return Text(token.text, span)
            case "hole":
                self.eat()
                return Hole(span)
            case "lbrace":
                self.eat()
                return self.map(token)
            case "id":
                self.eat()
                if token.text == "not":
                    raise _Stop(Unread("This line cannot be read: “not”.", token.start))
                if self.peek().kind != "lp":
                    return Name(token.text, span)
                self.eat()
                args = self.args()
                close = self.expect("rp", ")")
                return Call(token.text, args, (token.start, close.end), span)
            case "lp":
                self.eat()
                inner = self.level(1)
                close = self.expect("rp", ")")
                return Group(inner, (token.start, close.end))
            case "end":
                raise self.fail("This line cannot be read: it stops too soon.")
            case _:
                raise self.fail("This line cannot be read.")

    def args(self) -> tuple[Arg, ...]:
        args: list[Arg] = []
        if self.peek().kind == "rp":
            return ()
        while True:
            named = self.peek()
            if named.kind == "id" and self.peek(1).kind == "colon":
                self.eat()
                self.eat()
                args.append(Arg(named.text, self.level(1)))
            else:
                args.append(Arg(None, self.level(1)))
            if self.peek().kind != "comma":
                return tuple(args)
            self.eat()

    def map(self, opening: _Token) -> Map:
        entries: list[Entry] = []
        if self.peek().kind != "rbrace":
            while True:
                key = self.peek()
                if key.kind not in ("id", "num", "str"):
                    raise self.fail("This line cannot be read: a mapping needs a name.")
                self.eat()
                self.expect("colon", ":")
                value = self.level(1)
                written = number_of(key.text) if key.kind == "num" else key.text
                entries.append(Entry(written, value, (key.start, value.span[1])))
                if self.peek().kind != "comma":
                    break
                self.eat()
        close = self.expect("rbrace", "}")
        return Map(tuple(entries), (opening.start, close.end))


_INFIX_WORDS = {
    "+": "plus",
    "-": "minus",
    "*": "times",
    "/": "divided by",
    "<": "is less than",
    "<=": "is at most",
    ">": "is more than",
    ">=": "is at least",
    "==": "is",
    "!=": "is not",
    "and": "and",
    "or": "or",
}


def describe_formula(node: Node, where: Scope, sets: Collection[str]) -> str:
    """The line read out in words, `sets` the groups of a task's value or
    the tasks of a leaderboard's column, as a formula writes them."""
    return _Words(where, sets).line(node)


class _Words:
    def __init__(self, where: Scope, sets: Collection[str]) -> None:
        self.things = "runs" if where is Scope.TASK else "submissions"
        self.one = "run" if where is Scope.TASK else "submission"
        self.task = where is Scope.TASK
        self.sets = sets

    def line(self, node: Node) -> str:
        text = self.say(node, None)
        return text[:1].upper() + text[1:] + "."

    def column_of(self, name: str) -> tuple[str, str] | None:
        head, dot, rest = name.partition(".")
        return (head, rest) if dot and head in self.sets else None

    def group_in(self, node: Node | None) -> str | None:
        if isinstance(node, Name):
            read = self.column_of(node.name)
            return read[0] if read is not None else None
        if isinstance(node, Group):
            return self.group_in(node.inner)
        if isinstance(node, Call):
            for arg in node.args:
                if (found := self.group_in(arg.value)) is not None:
                    return found
        return None

    def say(self, node: Node | None, of: str | None, parent: float = 0) -> str:
        match node:
            case None | Hole() | Map():
                return "…"
            case Group():
                return self.say(node.inner, of, parent)
            case Number():
                return node.text
            case Text():
                return f"“{node.text}”"
            case Name():
                read = self.column_of(node.name)
                if read is None:
                    return node.name
                if read[0] == of:
                    return read[1]
                return f"{read[1]} of each {read[0]} {self.one}"
            case Field():
                return f"the {node.name} of {self.say(node.record, of)}"
            case Call():
                return self.call(node, of, parent)

    def call(self, node: Call, of: str | None, parent: float) -> str:
        args = [arg.value for arg in node.args]
        first, second, third = [*args, None, None, None][:3]
        named = first.name if isinstance(first, Name) else "…"
        verbs = {"sum": "add up", "min": "the lowest", "max": "the highest"}
        if node.op in verbs and isinstance(first, Name) and self.column_of(first.name):
            group = self.group_in(first)
            return f"{verbs[node.op]} {self.say(first, group)} over the {self.things} in {group}"
        if node.op == "count" and second is None:
            return f"how many {self.things} {named} has"
        if node.op == "first" and self.task:
            where = "" if second is None else f" where {self.say(second, named)}"
            return f"the first run in {named}{where}"
        if node.op == "not":
            return f"not ({self.say(first, of)})"
        if node.op == "if":
            return (
                f"if {self.say(first, of)} then {self.say(second, of)}, else {self.say(third, of)}"
            )
        if node.op == "otherwise":
            return f"{self.say(first, of)}, or {self.say(second, of)} when that is missing"
        tightness = INFIX.get(node.op)
        word = _INFIX_WORDS.get(node.op)
        if tightness is None or word is None or first is None:
            return f"{node.op}(…)"
        parts = [self.say(first, of, tightness)]
        parts += [self.say(each, of, tightness + 0.5) for each in args[1:]]
        text = f" {word} ".join(parts)
        return f"({text})" if parent > tightness else text


def names_in(node: Node) -> tuple[str, ...]:
    """Every name the line reads, once each, in order; a column read off
    what a block gives with `.` is not one."""
    found: list[str] = []
    waiting: list[Node] = [node]
    while waiting:
        current = waiting.pop()
        match current:
            case Name() if current.name not in found:
                found.append(current.name)
            case Group():
                waiting.append(current.inner)
            case Field():
                waiting.append(current.record)
            case Call():
                waiting.extend(arg.value for arg in reversed(current.args))
            case Map():
                waiting.extend(entry.value for entry in reversed(current.entries))
            case _:
                pass
    return tuple(found)
