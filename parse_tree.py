"""Parse tree for the Mini Java parser (Phase 02).

The parser builds a tree of ParseNode objects. Phase 03 (semantic analysis)
walks the same tree, so the structure is deliberately simple:

* Non-terminal node: `name` is the grammar rule ("ClassDecl", "IfStmt", ...),
  `token` is None and `children` holds the sub-trees in source order.
* Terminal node (leaf): `name` is the token type ("IDENTIFIER", "SEMICOLON",
  ...), `token` is the Phase 01 Token (lexeme, line, column) and there are no
  children.

Phase 03 adds two fields that the semantic analyzer fills in:
* `type`   - the data type of an expression node or identifier/literal leaf,
* `symbol` - the symbol-table entry an identifier refers to.
"""

from __future__ import annotations

from collections.abc import Iterator

from lexer import Token


class ParseNode:
    """One node of the parse tree (see the module docstring)."""

    __slots__ = ("name", "token", "children", "type", "symbol")

    def __init__(self, name: str, token: Token | None = None,
                 children: list[ParseNode | None] | None = None):
        self.name = name
        self.token = token
        self.children: list[ParseNode] = []
        self.type: str | None = None   # set by the semantic analyzer (Phase 03)
        self.symbol = None             # symbol_table.Symbol, set in Phase 03
        for child in children or []:
            self.add(child)

    @classmethod
    def leaf(cls, token: Token) -> ParseNode:
        """Create a terminal node for a token."""
        return cls(token.type, token)

    @property
    def is_terminal(self) -> bool:
        return self.token is not None

    def add(self, child: ParseNode | None) -> ParseNode | None:
        """Append a child. None is ignored, which keeps the parser code short
        for optional parts (for example a semicolon that was reported missing)."""
        if child is not None:
            self.children.append(child)
        return child

    # ----- Helpers for later phases -------------------------------------------

    def child(self, name: str) -> ParseNode | None:
        """Return the first direct child called `name`, or None."""
        return next((c for c in self.children if c.name == name), None)

    def children_named(self, name: str) -> list[ParseNode]:
        """Return every direct child called `name`."""
        return [c for c in self.children if c.name == name]

    def walk(self) -> Iterator[ParseNode]:
        """Visit this node and all its descendants in pre-order."""
        yield self
        for child in self.children:
            yield from child.walk()

    def first_token(self) -> Token | None:
        """The leftmost token in this sub-tree (useful for error positions)."""
        return next((n.token for n in self.walk() if n.token is not None), None)

    # ----- Printing -----------------------------------------------------------

    def label(self) -> str:
        """Terminals print as `TOKEN_TYPE (lexeme)`; an empty non-terminal
        (one that derived epsilon) prints as `Name (epsilon)`."""
        if self.token is not None:
            return f"{self.name} ({self.token.lexeme})"
        if not self.children:
            return f"{self.name} (epsilon)"
        return self.name

    def annotated_label(self) -> str:
        """label() plus the Phase 03 information, e.g.
        `IDENTIFIER (age) : int -> variable 'age', declared line 3`."""
        text = self.label()
        if self.type is not None:
            text += f" : {self.type}"
        if self.symbol is not None:
            text += f" -> {self.symbol.reference()}"
        return text

    def pretty(self, annotated: bool = False) -> str:
        """Return the whole tree as indented text, one node per line.
        With annotated=True the Phase 03 types and symbol references are shown."""
        lines = [self.annotated_label() if annotated else self.label()]
        self._pretty_children("", lines, annotated)
        return "\n".join(lines)

    def _pretty_children(self, prefix: str, lines: list[str], annotated: bool) -> None:
        for index, child in enumerate(self.children):
            last = index == len(self.children) - 1
            label = child.annotated_label() if annotated else child.label()
            lines.append(prefix + ("`-- " if last else "|-- ") + label)
            child._pretty_children(prefix + ("    " if last else "|   "), lines, annotated)

    def __repr__(self) -> str:
        return f"ParseNode({self.label()!r}, {len(self.children)} children)"
