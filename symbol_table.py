"""Hierarchical, scoped symbol table for Mini Java (Phase 03).

Scope layout
    global            - classes
      class           - fields and methods of one class
        method        - parameters and the locals declared directly in the body
          block / for - locals of a nested { } block, an if/else/while body,
                        or a for loop (its header variables included)

Each Scope links to its parent, so lookup() walks outwards. Scopes are left
(exited) at the end of their construct, but every scope ever created is kept
in `all_scopes` so the whole table can be dumped at the end.

Relation to Phase 01: the lexer's identifier table only maps a name to an ID
(no scope or type). This table extends it: each Symbol keeps the Phase 01
`symbol_id` of its identifier token (column LexID in the dump).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from types_util import signature

# Symbol kinds
CLASS, FIELD, METHOD, PARAMETER, VARIABLE = "class", "field", "method", "parameter", "variable"


@dataclass(eq=False)
class Symbol:
    """One symbol-table entry."""
    name: str
    kind: str                       # class, field, method, parameter, variable
    type: str                       # data type; the return type for a method
    line: int
    column: int
    scope: Scope | None = None      # set by SymbolTable.declare()
    param_types: list[str] | None = None   # methods only, in order
    modifiers: tuple[str, ...] = ()        # e.g. ("public", "static")
    members: Scope | None = None    # classes only: the class's own scope
    lex_id: int | None = None       # the Phase 01 symbol_id of the identifier

    def signature(self) -> str:
        return signature(self.name, self.param_types or [])

    def type_text(self) -> str:
        """Type column of the dump: methods show (params) -> return type."""
        if self.kind == METHOD:
            return f"({', '.join(self.param_types or [])}) -> {self.type}"
        return self.type

    def reference(self) -> str:
        """How the annotated parse tree refers to this entry."""
        what = f"method '{self.signature()}'" if self.kind == METHOD else f"{self.kind} '{self.name}'"
        return f"{what}, declared line {self.line}"


@dataclass(eq=False)
class Scope:
    kind: str                       # global, class, method, block, for
    name: str                       # readable name, e.g. "Student.main"
    parent: Scope | None
    depth: int
    entries: dict[str, Symbol] = field(default_factory=dict)       # classes, fields, params, locals
    methods: dict[str, list[Symbol]] = field(default_factory=dict)  # name -> overloads


class SymbolTable:
    def __init__(self):
        self.global_scope = Scope("global", "global", None, 0)
        self.current = self.global_scope
        self.all_scopes: list[Scope] = [self.global_scope]

    # ----- Scope management ---------------------------------------------------

    def enter_scope(self, kind: str, name: str) -> Scope:
        """Create a new scope inside the current one and make it current."""
        scope = Scope(kind, name, self.current, self.current.depth + 1)
        self.all_scopes.append(scope)
        self.current = scope
        return scope

    def reenter_scope(self, scope: Scope) -> None:
        """Make an existing scope current again (pass 2 re-enters the class
        scopes that pass 1 created)."""
        self.current = scope

    def exit_scope(self) -> None:
        """Leave the current scope; its names are no longer visible."""
        if self.current.parent is not None:
            self.current = self.current.parent

    # ----- Declarations -------------------------------------------------------

    def declare(self, symbol: Symbol) -> Symbol | None:
        """Add `symbol` to the current scope.

        Returns None on success, or the earlier Symbol it conflicts with:
        * the same name already in this scope (methods: same parameter types,
          so overloading is allowed),
        * for parameters and locals also a parameter or local of the same
          method in an enclosing block scope. The search stops at the method
          scope, so a local may still shadow a field."""
        conflict = self.find_conflict(symbol)
        if conflict is not None:
            return conflict
        symbol.scope = self.current
        if symbol.kind == METHOD:
            self.current.methods.setdefault(symbol.name, []).append(symbol)
        else:
            self.current.entries[symbol.name] = symbol
        return None

    def find_conflict(self, symbol: Symbol) -> Symbol | None:
        if symbol.kind == METHOD:
            for other in self.current.methods.get(symbol.name, []):
                if other.param_types == symbol.param_types:
                    return other
            return None
        if symbol.kind in (VARIABLE, PARAMETER):
            scope = self.current
            while scope is not None and scope.kind in ("block", "for", "method"):
                if symbol.name in scope.entries:
                    return scope.entries[symbol.name]
                if scope.kind == "method":
                    break
                scope = scope.parent
            return None
        return self.current.entries.get(symbol.name)

    # ----- Lookup -------------------------------------------------------------

    def lookup_current_scope(self, name: str) -> Symbol | None:
        return self.current.entries.get(name)

    def lookup(self, name: str) -> Symbol | None:
        """Find a class, field, parameter or variable, innermost scope first."""
        scope = self.current
        while scope is not None:
            if name in scope.entries:
                return scope.entries[name]
            scope = scope.parent
        return None

    def lookup_class(self, name: str) -> Symbol | None:
        symbol = self.global_scope.entries.get(name)
        return symbol if symbol is not None and symbol.kind == CLASS else None

    @staticmethod
    def lookup_methods(class_scope: Scope, name: str) -> list[Symbol]:
        """All overloads of method `name` declared in a class scope."""
        return class_scope.methods.get(name, [])

    @staticmethod
    def lookup_member(class_scope: Scope, name: str) -> Symbol | None:
        """A field of a class."""
        return class_scope.entries.get(name)

    # ----- Dump ---------------------------------------------------------------

    def dump(self) -> str:
        """Every scope that was created, in creation order, indented by depth."""
        lines = []
        for scope in self.all_scopes:
            indent = "    " * scope.depth
            parent = f", parent: {scope.parent.name}" if scope.parent else ""
            lines.append(f"{indent}Scope '{scope.name}' ({scope.kind}{parent})")
            symbols = list(scope.entries.values())
            symbols += [m for overloads in scope.methods.values() for m in overloads]
            if not symbols:
                lines.append(f"{indent}  (no entries)")
                continue
            symbols.sort(key=lambda s: (s.line, s.column))
            rows = [("Name", "Kind", "Type", "Scope", "Line", "LexID")]
            for s in symbols:
                kind = s.kind if not s.modifiers else f"{s.kind} ({' '.join(s.modifiers)})"
                rows.append((s.name, kind, s.type_text(), scope.name, str(s.line),
                             "-" if s.lex_id is None else str(s.lex_id)))
            widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
            for index, row in enumerate(rows):
                lines.append(indent + "  " + "  ".join(c.ljust(w) for c, w in zip(row, widths)).rstrip())
                if index == 0:
                    lines.append(indent + "  " + "  ".join("-" * w for w in widths))
        return "\n".join(lines)
