"""Semantic analyzer for Mini Java (Phase 03).

Input : the Phase 02 parse tree (a syntactically valid program).
Output: a SemanticResult with the symbol table and the list of semantic
        errors. The tree is annotated in place: every expression node and
        identifier/literal leaf gets `node.type`, and every identifier that
        names a declared entity gets `node.symbol`.

Two passes over the tree
------------------------
Pass 1 (_collect_declarations): declare every class, then every field and
    method (with parameter and return types). Methods and fields can
    therefore be used before their declaration in the file. Also checks that
    a `public static void main` exists.
Pass 2 (_analyze_bodies): check field initializers and method bodies.
    Scopes are entered and left as the walk goes, locals are declared, and
    every expression method returns its type and stores it on the node.

Error type
----------
An expression that contains an error gets the type "error". The type rules
(types_util) treat "error" as compatible with everything, so a single mistake
is reported once instead of causing a chain of errors.
"""

from __future__ import annotations

from dataclasses import dataclass

from lexer import Token
from parse_tree import ParseNode
from symbol_table import (CLASS, FIELD, METHOD, PARAMETER, VARIABLE,
                          Scope, Symbol, SymbolTable)
from types_util import (BOOLEAN, ERROR, INT, TYPE_KEYWORD_TO_TYPE, VOID,
                        binary_result, compatible, element_type, is_array,
                        literal_type, signature, unary_result)

BINARY_NODES = {"OrExpr", "AndExpr", "EqExpr", "RelExpr", "AddExpr", "MulExpr"}


# ----- Results ----------------------------------------------------------------

@dataclass(frozen=True)
class SemanticError:
    line: int
    column: int
    kind: str          # e.g. "Undeclared variable 'total'"
    detail: str = ""   # e.g. "Variable 'age' is declared as int, but ..."
    note: str = ""     # e.g. "first declared at line 4"

    def __str__(self) -> str:
        note = f" ({self.note})" if self.note else ""
        detail = f" {self.detail}" if self.detail else ""
        return f"Semantic Error: {self.kind} at line {self.line}, column {self.column}{note}.{detail}"


@dataclass
class SemanticResult:
    table: SymbolTable
    errors: list[SemanticError]

    @property
    def success(self) -> bool:
        return not self.errors


def article(type_name: str) -> str:
    """'an int', 'a float' - for readable messages."""
    return "an" if type_name[:1].lower() in "aeiou" else "a"


def source_text(node: ParseNode) -> str:
    """The source text of a small sub-tree, e.g. a[i+1] (used in messages)."""
    return "".join(n.token.lexeme for n in node.walk() if n.token is not None)


# ----- The analyzer -----------------------------------------------------------

class SemanticAnalyzer:
    def __init__(self, tree: ParseNode):
        self.tree = tree
        self.table = SymbolTable()
        self.errors: list[SemanticError] = []
        self.current_class: Symbol | None = None
        self.current_method: Symbol | None = None
        # Scopes of the current method that were already left; used to say
        # "used outside its scope" instead of just "undeclared".
        self.closed_scopes: list[Scope] = []
        # Links from declaration nodes to their symbols (filled in pass 1).
        self.class_of: dict[ParseNode, Symbol] = {}
        self.method_of: dict[ParseNode, Symbol] = {}

    def analyze(self) -> SemanticResult:
        self._collect_declarations()
        self._analyze_bodies()
        self.errors.sort(key=lambda e: (e.line, e.column))
        return SemanticResult(self.table, self.errors)

    # =========================================================================
    # Helpers
    # =========================================================================

    def _error(self, where: ParseNode | Token, kind: str, detail: str = "", note: str = "") -> None:
        """Record an error at a token, or at the first token of a sub-tree."""
        token = where if isinstance(where, Token) else (where.token or where.first_token())
        self.errors.append(SemanticError(token.line, token.column, kind, detail, note))

    def _leave_scope(self) -> None:
        """exit_scope(), remembering the closed scope for better messages."""
        self.closed_scopes.append(self.table.current)
        self.table.exit_scope()

    def _resolve_type(self, type_node: ParseNode) -> str:
        """Type node -> type string, e.g. "int", "Student[]".
        A class name must be a declared class, otherwise the type is error."""
        base_leaf = type_node.children[0]
        if base_leaf.name == "IDENTIFIER":
            class_symbol = self.table.lookup_class(base_leaf.token.lexeme)
            if class_symbol is None:
                self._error(base_leaf, f"Undeclared class '{base_leaf.token.lexeme}' used as a type")
                type_node.type = ERROR
                return ERROR
            base_leaf.symbol = class_symbol
            result = class_symbol.name
        else:
            result = TYPE_KEYWORD_TO_TYPE[base_leaf.name]
        result += "[]" * len(type_node.children_named("LSQU"))
        type_node.type = result
        return result

    def _report_redeclaration(self, leaf: ParseNode, symbol: Symbol, conflict: Symbol) -> None:
        """One message per kind of redeclaration."""
        label = {VARIABLE: "Variable", PARAMETER: "Parameter", FIELD: "Field",
                 CLASS: "Class", METHOD: "Method"}[symbol.kind]
        name = symbol.signature() if symbol.kind == METHOD else symbol.name
        note = f"first declared at line {conflict.line}"
        method = self.current_method.name if self.current_method else "?"
        if symbol.kind == VARIABLE and conflict.kind == PARAMETER:
            kind = f"Variable '{name}' is already declared as a parameter of method '{method}'"
        elif symbol.kind == VARIABLE and conflict.scope is not self.table.current:
            kind = f"Variable '{name}' is already declared in an enclosing scope of method '{method}'"
        else:
            kind = f"{label} '{name}' is already declared in this scope"
        self._error(leaf, kind, note=note)

    # =========================================================================
    # Pass 1: classes, fields and methods
    # =========================================================================

    def _collect_declarations(self) -> None:
        classes = self.tree.children_named("ClassDecl")

        # 1a. Every class first, so class types can be used anywhere.
        for class_decl in classes:
            name_leaf = class_decl.children[1]
            token = name_leaf.token
            symbol = Symbol(token.lexeme, CLASS, token.lexeme, token.line, token.column,
                            lex_id=token.symbol_id)
            conflict = self.table.declare(symbol)
            if conflict is not None:
                self._report_redeclaration(name_leaf, symbol, conflict)
            # The class scope is created even for a duplicate class, so that
            # its body is still checked.
            symbol.members = self.table.enter_scope("class", token.lexeme)
            self.table.exit_scope()
            name_leaf.symbol = symbol
            self.class_of[class_decl] = symbol

        # 1b. Fields and methods of each class.
        for class_decl in classes:
            class_symbol = self.class_of[class_decl]
            self.current_class = class_symbol
            self.table.reenter_scope(class_symbol.members)
            for member in class_decl.child("MemberList").children:
                decl = member.children[0]
                if decl.name == "FieldDecl":
                    self._declare_field(decl)
                else:
                    self._declare_method(decl)
            self.table.exit_scope()
        self.current_class = None

        # 1c. Entry point.
        if not self._has_main():
            self._error(self.tree, "Missing entry point",
                        "No class declares the method 'public static void main'.")

    @staticmethod
    def _modifiers(decl: ParseNode) -> tuple[str, ...]:
        return tuple(leaf.token.lexeme for leaf in decl.child("Modifiers").children)

    def _declare_field(self, decl: ParseNode) -> None:
        """FieldDecl: Modifiers Type IDENTIFIER [ASSIGN Expression] SEMICOLON"""
        field_type = self._resolve_type(decl.child("Type"))
        name_leaf = decl.child("IDENTIFIER")
        token = name_leaf.token
        symbol = Symbol(token.lexeme, FIELD, field_type, token.line, token.column,
                        modifiers=self._modifiers(decl), lex_id=token.symbol_id)
        conflict = self.table.declare(symbol)
        if conflict is not None:
            self._report_redeclaration(name_leaf, symbol, conflict)
        name_leaf.symbol, name_leaf.type = symbol, field_type

    def _declare_method(self, decl: ParseNode) -> None:
        """MethodDecl: Modifiers ReturnType MethodName LPAR ParamList RPAR Block"""
        return_node = decl.child("ReturnType").children[0]
        return_type = VOID if return_node.name == "VOID" else self._resolve_type(return_node)
        param_types = [self._resolve_type(p.child("Type"))
                       for p in decl.child("ParamList").children_named("Param")]
        name_leaf = decl.child("MethodName").children[0]
        token = name_leaf.token
        symbol = Symbol(token.lexeme, METHOD, return_type, token.line, token.column,
                        param_types=param_types, modifiers=self._modifiers(decl),
                        lex_id=token.symbol_id)
        conflict = self.table.declare(symbol)
        if conflict is not None:
            self._report_redeclaration(name_leaf, symbol, conflict)
        name_leaf.symbol, name_leaf.type = symbol, return_type
        self.method_of[decl] = symbol

    def _has_main(self) -> bool:
        for class_symbol in self.class_of.values():
            for method in self.table.lookup_methods(class_symbol.members, "main"):
                if method.type == VOID and {"public", "static"} <= set(method.modifiers):
                    return True
        return False

    # =========================================================================
    # Pass 2: field initializers and method bodies
    # =========================================================================

    def _analyze_bodies(self) -> None:
        for class_decl in self.tree.children_named("ClassDecl"):
            self.current_class = self.class_of[class_decl]
            self.table.reenter_scope(self.current_class.members)
            for member in class_decl.child("MemberList").children:
                decl = member.children[0]
                if decl.name == "FieldDecl":
                    self._analyze_field_initializer(decl)
                else:
                    self._analyze_method(decl)
            self.table.exit_scope()
        self.current_class = None

    def _analyze_field_initializer(self, decl: ParseNode) -> None:
        initializer = decl.child("Expression")
        if initializer is None:
            return
        symbol = decl.child("IDENTIFIER").symbol
        value_type = self._expr(initializer)
        if not compatible(symbol.type, value_type):
            self._error(initializer, "Type mismatch",
                        f"Field '{symbol.name}' is declared as {symbol.type}, "
                        f"but {article(value_type)} {value_type} value was provided.")

    def _analyze_method(self, decl: ParseNode) -> None:
        method = self.method_of[decl]
        self.current_method = method
        self.closed_scopes = []
        self.table.enter_scope("method", f"{self.current_class.name}.{method.name}")

        # Parameters (their types were resolved in pass 1).
        params = decl.child("ParamList").children_named("Param")
        for param, param_type in zip(params, method.param_types):
            name_leaf = param.child("IDENTIFIER")
            token = name_leaf.token
            symbol = Symbol(token.lexeme, PARAMETER, param_type, token.line, token.column,
                            lex_id=token.symbol_id)
            conflict = self.table.declare(symbol)
            if conflict is not None:
                self._report_redeclaration(name_leaf, symbol, conflict)
            name_leaf.symbol, name_leaf.type = symbol, param_type

        # The body's top-level locals share the method scope with the
        # parameters; nested blocks get their own scopes.
        body = decl.child("Block")
        self._analyze_statements(body)

        if method.type != VOID and not self._returns(body):
            self._error(decl.child("MethodName"), "Missing return statement",
                        f"Method '{method.name}' must return a value of type "
                        f"{method.type} on every path.")
        self.table.exit_scope()
        self.current_method = None

    # ----- "All paths return" -------------------------------------------------

    def _returns(self, node: ParseNode) -> bool:
        """True if executing `node` always ends in a return statement.
        return -> yes;  block -> if any of its statements returns;
        if -> only with an else and both branches returning;
        while / for -> no (the body might not run)."""
        if node.name == "Statement":
            return self._returns(node.children[0])
        if node.name == "ReturnStmt":
            return True
        if node.name == "Block":
            return any(self._returns(s) for s in node.child("StmtList").children)
        if node.name == "IfStmt":
            branches = node.children_named("Statement")
            return len(branches) == 2 and all(self._returns(b) for b in branches)
        return False

    # ----- Statements ---------------------------------------------------------

    def _analyze_statements(self, block: ParseNode) -> None:
        """The statements of a block, in the current scope."""
        for statement in block.child("StmtList").children:
            self._analyze_statement(statement)

    def _analyze_block(self, block: ParseNode, label: str = "block") -> None:
        """A nested { ... } block: its own scope."""
        self.table.enter_scope("block", f"{label} (line {block.first_token().line})")
        self._analyze_statements(block)
        self._leave_scope()

    def _analyze_body(self, statement: ParseNode, label: str) -> None:
        """Body of if / else / while / for. It always gets its own scope,
        also when it is a single statement without braces."""
        inner = statement.children[0]
        if inner.name == "Block":
            self._analyze_block(inner, label)
        else:
            self.table.enter_scope("block", f"{label} (line {statement.first_token().line})")
            self._analyze_statement(statement)
            self._leave_scope()

    def _analyze_statement(self, statement: ParseNode) -> None:
        inner = statement.children[0]
        handler = {
            "VarDecl": self._analyze_var_decl,
            "AssignStmt": self._analyze_assign,
            "ExprStmt": lambda n: self._expr(n.children[0]),
            "ReturnStmt": self._analyze_return,
            "IfStmt": self._analyze_if,
            "WhileStmt": self._analyze_while,
            "ForStmt": self._analyze_for,
            "Block": self._analyze_block,
        }[inner.name]
        handler(inner)

    def _analyze_var_decl(self, node: ParseNode) -> None:
        """VarDecl: Type VarDeclarator { COMMA VarDeclarator }
        The initializer is checked before the name is declared."""
        var_type = self._resolve_type(node.child("Type"))
        for declarator in node.children_named("VarDeclarator"):
            name_leaf = declarator.child("IDENTIFIER")
            token = name_leaf.token
            initializer = declarator.child("Expression")
            if initializer is not None:
                value_type = self._expr(initializer)
                if not compatible(var_type, value_type):
                    self._error(initializer, "Type mismatch",
                                f"Variable '{token.lexeme}' is declared as {var_type}, "
                                f"but {article(value_type)} {value_type} value was provided.")
            symbol = Symbol(token.lexeme, VARIABLE, var_type, token.line, token.column,
                            lex_id=token.symbol_id)
            conflict = self.table.declare(symbol)
            if conflict is not None:
                self._report_redeclaration(name_leaf, symbol, conflict)
            name_leaf.symbol, name_leaf.type = symbol, var_type

    def _analyze_assign(self, node: ParseNode) -> None:
        """AssignStmt: LValue ASSIGN Expression"""
        lvalue = node.child("LValue")
        target_type = self._analyze_lvalue(lvalue)
        expression = node.child("Expression")
        value_type = self._expr(expression)
        if not compatible(target_type, value_type):
            target = lvalue.children[0].symbol
            if len(lvalue.children) == 1 and target is not None:   # plain name: x = ...
                detail = (f"{target.kind.capitalize()} '{target.name}' is declared as {target_type}, "
                          f"but {article(value_type)} {value_type} value was provided.")
            else:                                                   # a[i] = ..., o.f = ...
                detail = (f"Cannot assign {article(value_type)} {value_type} value to "
                          f"'{source_text(lvalue)}' of type {target_type}.")
            self._error(expression, "Type mismatch", detail)

    def _analyze_lvalue(self, lvalue: ParseNode) -> str:
        """LValue: IDENTIFIER { ArrayIndex | FieldAccess }"""
        head, *selectors = lvalue.children
        current = self._resolve_variable(head)
        text = head.token.lexeme
        for selector in selectors:
            current = self._apply_selector(current, text, head, selector)
            text += source_text(selector)
        lvalue.type = current
        return current

    def _analyze_return(self, node: ParseNode) -> None:
        """ReturnStmt: RETURN [ Expression ]"""
        method = self.current_method
        expression = node.child("Expression")
        value_type = self._expr(expression) if expression is not None else None
        if method.type == VOID:
            if expression is not None:
                self._error(expression, "Void method returns a value",
                            f"Method '{method.name}' is declared void and cannot return a value.")
        elif expression is None:
            self._error(node, "Missing return value",
                        f"Method '{method.name}' must return {method.type}.")
        elif not compatible(method.type, value_type):
            self._error(expression, "Wrong return type",
                        f"Method '{method.name}' must return {method.type}, "
                        f"but {article(value_type)} {value_type} value was returned.")

    def _check_condition(self, expression: ParseNode, keyword: str) -> None:
        condition_type = self._expr(expression)
        if condition_type not in (BOOLEAN, ERROR):
            self._error(expression, "Non-boolean condition",
                        f"The condition of '{keyword}' must be boolean, but found {condition_type}.")

    def _analyze_if(self, node: ParseNode) -> None:
        """IfStmt: IF LPAR Expression RPAR Statement [ ELSE Statement ]"""
        self._check_condition(node.child("Expression"), "if")
        branches = node.children_named("Statement")
        self._analyze_body(branches[0], "if")
        if len(branches) == 2:
            self._analyze_body(branches[1], "else")

    def _analyze_while(self, node: ParseNode) -> None:
        """WhileStmt: WHILE LPAR Expression RPAR Statement"""
        self._check_condition(node.child("Expression"), "while")
        self._analyze_body(node.child("Statement"), "while")

    def _analyze_for(self, node: ParseNode) -> None:
        """ForStmt: FOR LPAR ForInit ; Expression ; ForUpdate RPAR Statement
        The whole loop has its own scope, so a variable declared in ForInit
        is not visible after the loop."""
        self.table.enter_scope("for", f"for (line {node.first_token().line})")
        for part in node.child("ForInit").children:
            self._analyze_simple(part)
        self._check_condition(node.child("Expression"), "for")
        for part in node.child("ForUpdate").children:
            self._analyze_simple(part)
        self._analyze_body(node.child("Statement"), "for-body")
        self._leave_scope()

    def _analyze_simple(self, node: ParseNode) -> None:
        """A VarDecl, AssignStmt or ExprStmt inside a for header."""
        if node.name == "VarDecl":
            self._analyze_var_decl(node)
        elif node.name == "AssignStmt":
            self._analyze_assign(node)
        else:
            self._expr(node.children[0])

    # =========================================================================
    # Expressions: each method returns the type and stores it on the node
    # =========================================================================

    def _expr(self, node: ParseNode) -> str:
        if node.name == "Expression":
            result = self._expr(node.children[0])
        elif node.name in BINARY_NODES:
            result = self._expr_binary(node)
        elif node.name == "UnaryExpr":
            result = self._expr_unary(node)
        elif node.name == "PostfixExpr":
            result = self._expr_postfix(node)
        else:
            result = self._expr_primary(node)
        node.type = result
        return result

    def _expr_binary(self, node: ParseNode) -> str:
        """Children are [operand, op, operand, op, operand]: fold left to right."""
        result = self._expr(node.children[0])
        for index in range(1, len(node.children), 2):
            operator = node.children[index]
            right = self._expr(node.children[index + 1])
            new_result, problem = binary_result(operator.token.lexeme, result, right)
            if problem:
                self._error(operator, f"Invalid operands for operator '{operator.token.lexeme}'",
                            f"Expected {problem}, but found {result} and {right}.")
            result = new_result
        return result

    def _expr_unary(self, node: ParseNode) -> str:
        operator, operand_node = node.children
        operand = self._expr(operand_node)
        result, problem = unary_result(operator.token.lexeme, operand)
        if problem:
            self._error(operator, f"Invalid operand for operator '{operator.token.lexeme}'",
                        f"Expected {problem}, but found {operand}.")
        return result

    def _expr_primary(self, node: ParseNode) -> str:
        """Primary: IDENTIFIER [ LPAR ArgList RPAR ] | literal | LPAR Expression RPAR"""
        first = node.children[0]
        if first.name == "IDENTIFIER":
            if node.child("ArgList") is None:
                return self._resolve_variable(first)
            # Unqualified call foo(args): a method of the current class.
            arg_types = self._arg_types(node.child("ArgList"))
            return self._resolve_call(self.current_class, first, arg_types, qualified=False)
        if first.name == "LPAR":
            return self._expr(node.child("Expression"))
        first.type = literal_type(first.name, first.token.lexeme)
        return first.type

    def _expr_postfix(self, node: ParseNode) -> str:
        """PostfixExpr: Primary { ArrayIndex | FieldAccess | MethodCall }
        If the Primary is a bare class name followed by '.', it is a static
        access such as Counter.getTotal()."""
        primary, *selectors = node.children
        head = primary.children[0]
        is_bare_name = head.name == "IDENTIFIER" and len(primary.children) == 1
        symbol = self.table.lookup(head.token.lexeme) if is_bare_name else None
        if symbol is not None and symbol.kind == CLASS and selectors[0].name != "ArrayIndex":
            head.symbol = symbol
            head.type = primary.type = current = symbol.name
        else:
            current = self._expr(primary)
        text = source_text(primary)
        for selector in selectors:
            current = self._apply_selector(current, text, head, selector)
            text += source_text(selector)
        return current

    def _apply_selector(self, receiver: str, receiver_text: str, head: ParseNode,
                        selector: ParseNode) -> str:
        """Type of `receiver` followed by [index], .field or .method(args).
        Inner expressions are always analyzed, even if the receiver already
        has the error type, so their own errors are still found."""
        if selector.name == "ArrayIndex":
            index = selector.child("Expression")
            index_type = self._expr(index)
            if index_type not in (INT, ERROR):
                self._error(index, "Invalid array index",
                            f"An array index must be int, but found {index_type}.")
            if receiver == ERROR:
                result = ERROR
            elif not is_array(receiver):
                self._error(head, "Indexing a non-array",
                            f"'{receiver_text}' has type {receiver}, which is not an array.")
                result = ERROR
            else:
                result = element_type(receiver)

        elif selector.name == "FieldAccess":
            name_leaf = selector.child("IDENTIFIER")
            name = name_leaf.token.lexeme
            class_symbol = None if is_array(receiver) else self.table.lookup_class(receiver)
            if receiver == ERROR:
                result = ERROR
            elif is_array(receiver) and name == "length":
                result = INT                       # arr.length
            elif class_symbol is None:
                self._error(name_leaf, "Invalid member access",
                            f"Cannot access field '{name}' of a value of type {receiver}.")
                result = ERROR
            else:
                field = self.table.lookup_member(class_symbol.members, name)
                if field is None:
                    self._error(name_leaf, f"Undeclared field '{name}'",
                                f"Class '{class_symbol.name}' has no field '{name}'.")
                    result = ERROR
                else:
                    name_leaf.symbol = field
                    result = field.type
            name_leaf.type = result

        else:  # MethodCall
            name_leaf = selector.child("IDENTIFIER")
            arg_types = self._arg_types(selector.child("ArgList"))
            class_symbol = None if is_array(receiver) else self.table.lookup_class(receiver)
            if receiver == ERROR:
                result = ERROR
            elif class_symbol is None:
                self._error(name_leaf, "Invalid method call",
                            f"Cannot call method '{name_leaf.token.lexeme}' on a value of type {receiver}.")
                result = ERROR
            else:
                result = self._resolve_call(class_symbol, name_leaf, arg_types, qualified=True)

        selector.type = result
        return result

    def _arg_types(self, arg_list: ParseNode) -> list[str]:
        return [self._expr(arg) for arg in arg_list.children_named("Expression")]

    # ----- Name resolution ----------------------------------------------------

    def _resolve_variable(self, leaf: ParseNode) -> str:
        """An identifier used as a value: a variable, parameter or field."""
        name = leaf.token.lexeme
        symbol = self.table.lookup(name)
        if symbol is None:
            old = next((s.entries[name] for s in reversed(self.closed_scopes) if name in s.entries), None)
            if old is not None:
                self._error(leaf, f"Variable '{name}' is used outside its scope",
                            note=f"declared at line {old.line} in scope '{old.scope.name}', which has ended")
            else:
                self._error(leaf, f"Undeclared variable '{name}'")
            result = ERROR
        elif symbol.kind == CLASS:
            self._error(leaf, "Invalid use of class name",
                        f"'{name}' is a class, not a variable.")
            result = ERROR
        else:
            leaf.symbol = symbol
            result = symbol.type
        leaf.type = result
        return result

    def _resolve_call(self, class_symbol: Symbol, name_leaf: ParseNode,
                      arg_types: list[str], qualified: bool) -> str:
        """Pick the method `name(arg_types)` in a class and return its type.
        An exact match wins; otherwise the single candidate that accepts the
        arguments with int -> float widening is used."""
        name = name_leaf.token.lexeme
        candidates = self.table.lookup_methods(class_symbol.members, name)
        chosen = None
        if not candidates:
            detail = (f"Class '{class_symbol.name}' has no method '{name}'." if qualified
                      else f"No method '{name}' is declared in class '{class_symbol.name}'.")
            self._error(name_leaf, f"Undeclared method '{name}'", detail)
        elif ERROR in arg_types:
            # An argument is already wrong: resolve only if it is unambiguous.
            same_arity = [m for m in candidates if len(m.param_types) == len(arg_types)]
            chosen = same_arity[0] if len(same_arity) == 1 else None
        else:
            exact = [m for m in candidates if m.param_types == arg_types]
            applicable = [m for m in candidates
                          if len(m.param_types) == len(arg_types)
                          and all(compatible(p, a) for p, a in zip(m.param_types, arg_types))]
            if exact:
                chosen = exact[0]
            elif len(applicable) == 1:
                chosen = applicable[0]
            elif applicable:
                self._error(name_leaf, "Ambiguous method call",
                            f"{signature(name, arg_types)} matches "
                            f"{' and '.join(m.signature() for m in applicable)}.")
            else:
                same_count = any(len(m.param_types) == len(arg_types) for m in candidates)
                expected = " or ".join(m.signature() for m in candidates)
                self._error(name_leaf, "Wrong argument types" if same_count else "Wrong number of arguments",
                            f"Method '{name}' expects {expected}, but was called with "
                            f"{signature(name, arg_types)}.")
        if chosen is None:
            # Still give the call a type if every overload returns the same one,
            # so the surrounding expression is not reported again.
            return_types = {m.type for m in candidates}
            result = return_types.pop() if len(return_types) == 1 else ERROR
        else:
            name_leaf.symbol = chosen
            result = chosen.type
        name_leaf.type = result
        return result
