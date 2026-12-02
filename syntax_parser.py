"""Recursive-descent parser for Mini Java (Phase 02 - Syntax Analysis).

Input : the token list produced by the Phase 01 Lexer (it always ends in EOF).
Output: a ParseResult holding the parse tree (parse_tree.ParseNode) and the
        list of syntax errors.

Technique
---------
* One method per grammar non-terminal (_parse_class_decl, _parse_if_stmt, ...).
  The EBNF rule each method implements is written in its docstring.
* 1-token lookahead: _peek() looks, _advance() consumes, _match() consumes a
  token only if it is the expected one, _expect() requires it.
* Every EBNF repetition { ... } is a while loop, so there is no left recursion.
* Only statement disambiguation looks further ahead (at most 3 tokens), see
  _starts_var_decl() and _parse_assign_or_expr_stmt().

Error handling (panic mode)
---------------------------
* _fail() records "Expected X ... but found Y" and raises ParseError.
* ParseError unwinds to the nearest recovery point: a statement, an if/while/
  for header, a class member or a class. That point skips tokens until a
  synchronizing token and parsing continues, so one run reports many errors.
* Every recovery consumes at least one token or stops at a token that the
  caller's loop cannot get stuck on, so the parser never loops forever.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import NoReturn

from lexer import Token
from parse_tree import ParseNode


# ----- Token groups (names are exactly the Phase 01 token types) --------------

TYPE_KEYWORDS = frozenset({"INT", "FLOAT", "BOOLEAN_TYPE", "CHAR", "STRING_TYPE"})
MODIFIERS = frozenset({"PUBLIC", "STATIC"})
LITERALS = frozenset({"NUMBER", "STRING", "BOOLEAN"})

# Keywords that can only begin a statement: used as synchronizing tokens.
STATEMENT_KEYWORDS = frozenset({"IF", "WHILE", "FOR", "RETURN"}) | TYPE_KEYWORDS
# FIRST(Statement).
STATEMENT_START = STATEMENT_KEYWORDS | {"IDENTIFIER", "LCUR"}

# How each token type is written in an error message.
TOKEN_SPELLING = {
    "CLASS": "class", "PUBLIC": "public", "STATIC": "static", "VOID": "void",
    "INT": "int", "FLOAT": "float", "BOOLEAN_TYPE": "boolean", "CHAR": "char",
    "STRING_TYPE": "String", "IF": "if", "ELSE": "else", "WHILE": "while",
    "FOR": "for", "RETURN": "return", "ASSIGN": "=",
    "LPAR": "(", "RPAR": ")", "LCUR": "{", "RCUR": "}", "LSQU": "[", "RSQU": "]",
    "SEMICOLON": ";", "COMMA": ",", "DOT": ".",
}
TOKEN_DESCRIPTION = {
    "IDENTIFIER": "identifier", "NUMBER": "number", "STRING": "string literal",
    "BOOLEAN": "boolean literal", "EOF": "end of file",
}


def describe(token_type: str, lexeme: str | None = None) -> str:
    """Readable name of an expected token: "';'", "identifier", ..."""
    if lexeme is not None:
        return f"'{lexeme}'"
    if token_type in TOKEN_SPELLING:
        return f"'{TOKEN_SPELLING[token_type]}'"
    return TOKEN_DESCRIPTION.get(token_type, token_type)


def join_alternatives(items: tuple[str, ...]) -> str:
    """("a", "b", "c") -> "a, b or c"."""
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " or " + items[-1]


# ----- Results ----------------------------------------------------------------

@dataclass(frozen=True)
class SyntaxErrorInfo:
    """One syntax error; the position is that of the unexpected token."""
    line: int
    column: int
    expected: str
    found: str

    def __str__(self) -> str:
        return (f"Syntax Error: Expected {self.expected} at line {self.line}, "
                f"column {self.column}, but found {self.found}.")


@dataclass
class ParseResult:
    tree: ParseNode            # complete only when `errors` is empty
    errors: list[SyntaxErrorInfo]

    @property
    def success(self) -> bool:
        return not self.errors


class ParseError(Exception):
    """Raised after an error has been recorded; caught at recovery points."""


# ----- The parser -------------------------------------------------------------

class Parser:
    def __init__(self, tokens: list[Token]):
        self.tokens = list(tokens)
        if not self.tokens or self.tokens[-1].type != "EOF":   # defensive
            last = self.tokens[-1] if self.tokens else None
            self.tokens.append(Token("EOF", "", last.line if last else 1,
                                     last.column if last else 1))
        self.pos = 0
        self.errors: list[SyntaxErrorInfo] = []
        self._last_error_pos = -1

    def parse(self) -> ParseResult:
        tree = self._parse_program()
        return ParseResult(tree, self.errors)

    # =========================================================================
    # Basic helpers: peek / advance / match / expect
    # =========================================================================

    def _peek(self, offset: int = 0) -> Token:
        """Look ahead without consuming. Past the end it keeps returning EOF."""
        return self.tokens[min(self.pos + offset, len(self.tokens) - 1)]

    def _previous(self) -> Token:
        return self.tokens[self.pos - 1] if self.pos > 0 else self.tokens[0]

    def _advance(self) -> Token:
        """Consume and return the current token. EOF is never consumed."""
        token = self.tokens[self.pos]
        if token.type != "EOF":
            self.pos += 1
        return token

    def _check(self, token_type: str, lexeme: str | None = None) -> bool:
        token = self._peek()
        return token.type == token_type and (lexeme is None or token.lexeme == lexeme)

    def _check_any(self, token_types) -> bool:
        return self._peek().type in token_types

    def _check_op(self, token_type: str, lexemes) -> bool:
        """True if the current token is an operator of `token_type` (MATHOP or
        LOGOP) whose lexeme is one of `lexemes`."""
        token = self._peek()
        return token.type == token_type and token.lexeme in lexemes

    def _match(self, token_type: str, lexeme: str | None = None) -> ParseNode | None:
        """Consume the token if it matches and return its leaf, else None."""
        if self._check(token_type, lexeme):
            return ParseNode.leaf(self._advance())
        return None

    def _expect(self, token_type: str, lexeme: str | None = None) -> ParseNode:
        """Consume a required token, or report it missing and raise."""
        if self._check(token_type, lexeme):
            return ParseNode.leaf(self._advance())
        self._fail(describe(token_type, lexeme))

    # =========================================================================
    # Error reporting and recovery
    # =========================================================================

    def _report(self, *expected: str) -> None:
        """Record an error at the current token. A second error at the same
        token is suppressed: it is almost always a cascade of the first."""
        if self.pos == self._last_error_pos:
            return
        self._last_error_pos = self.pos
        token = self._peek()
        found = "end of file" if token.type == "EOF" else f"'{token.lexeme}'"
        self.errors.append(SyntaxErrorInfo(token.line, token.column,
                                           join_alternatives(expected), found))

    def _fail(self, *expected: str) -> NoReturn:
        self._report(*expected)
        raise ParseError

    def _expect_semicolon(self) -> ParseNode | None:
        """SEMICOLON that ends a statement or field.

        If the semicolon is missing and the next token is on a later line (or
        is '}' / EOF), the error is reported and parsing simply continues as
        if the ';' were there. This keeps the following statement, e.g.
            int age = 20        <- error reported here
            if (age >= 18) ...  <- still parsed normally
        On the same line we cannot tell where the statement ends, so normal
        panic mode is used."""
        if self._check("SEMICOLON"):
            return ParseNode.leaf(self._advance())
        token = self._peek()
        if token.type in ("RCUR", "EOF") or token.line > self._previous().line:
            self._report("';'")
            return None
        self._fail("';'")

    def _skip_until(self, stop_types, start: int | None = None) -> None:
        """Skip tokens until one of `stop_types` (not consumed) or EOF.
        If no token was consumed since `start`, one token is skipped first
        so the caller always makes progress."""
        if start is not None and self.pos == start:
            self._advance()
        while not self._check("EOF") and not self._check_any(stop_types):
            self._advance()

    def _skip_balanced_block(self) -> None:
        """Skip a whole { ... } group, including nested braces."""
        depth = 0
        while not self._check("EOF"):
            token = self._advance()
            if token.type == "LCUR":
                depth += 1
            elif token.type == "RCUR":
                depth -= 1
                if depth <= 0:
                    return

    def _synchronize_statement(self, start: int) -> None:
        """Panic mode for a statement.
        Synchronizing tokens: ';' (consumed: the bad statement ends there),
        '}' (the enclosing block ends), '{' and statement keywords (IF, WHILE,
        FOR, RETURN, type keywords: a new statement starts there)."""
        if self.pos == start and not self._check_any(("RCUR", "EOF")):
            if self._advance().type == "SEMICOLON":
                return
        while not self._check("EOF"):
            token = self._peek()
            if token.type == "SEMICOLON":
                self._advance()
                return
            if token.type in STATEMENT_KEYWORDS or token.type in ("RCUR", "LCUR"):
                return
            self._advance()

    def _recover_header(self, stop_at_semicolon: bool) -> None:
        """Panic mode inside an if/while/for header: skip to the start of the
        body so that the body is still parsed. Stops before '{', '}' or a
        statement keyword, or after a ')' that is followed by a statement.
        For if/while a ';' also ends the header (for headers contain ';')."""
        while not self._check("EOF"):
            token = self._peek()
            if token.type in ("LCUR", "RCUR") or token.type in STATEMENT_KEYWORDS:
                return
            if token.type == "SEMICOLON" and stop_at_semicolon:
                self._advance()
                return
            self._advance()
            if token.type == "RPAR" and self._check_any(STATEMENT_START):
                return

    def _synchronize_member(self, start: int) -> None:
        """Panic mode for a class member. Stops at ';' (consumed), at a
        member start (PUBLIC, STATIC, VOID), at '}' / CLASS, or skips a whole
        { ... } body."""
        if self.pos == start:
            if self._check("LCUR"):
                self._skip_balanced_block()
                return
            self._advance()
        while not self._check("EOF"):
            token = self._peek()
            if token.type == "SEMICOLON":
                self._advance()
                return
            if token.type == "LCUR":
                self._skip_balanced_block()
                return
            if token.type in ("RCUR", "CLASS", "PUBLIC", "STATIC", "VOID"):
                return
            self._advance()

    # =========================================================================
    # Program structure
    # =========================================================================

    def _parse_program(self) -> ParseNode:
        """Program = ClassDecl { ClassDecl } EOF"""
        node = ParseNode("Program")
        node.add(self._parse_class_decl())
        while not self._check("EOF"):
            node.add(self._parse_class_decl())
        return node

    def _parse_class_decl(self) -> ParseNode | None:
        """ClassDecl = CLASS IDENTIFIER LCUR MemberList RCUR"""
        start = self.pos
        node = ParseNode("ClassDecl")
        try:
            node.add(self._expect("CLASS"))
            node.add(self._expect("IDENTIFIER"))
            node.add(self._expect("LCUR"))
        except ParseError:
            # Skip to the class body '{' (and parse it) or to the next class.
            self._skip_until(("LCUR", "CLASS"), start)
            if not self._check("LCUR"):
                return None
            node.add(ParseNode.leaf(self._advance()))
        node.add(self._parse_member_list())
        try:
            node.add(self._expect("RCUR"))
        except ParseError:
            pass  # MemberList stopped at CLASS or EOF: the caller resumes there
        return node

    def _parse_member_list(self) -> ParseNode:
        """MemberList = { Member }"""
        node = ParseNode("MemberList")
        while not self._check_any(("RCUR", "CLASS", "EOF")):
            node.add(self._parse_member())
        return node

    def _parse_member(self) -> ParseNode | None:
        """Member = Modifiers ( VOID MethodName MethodRest
                              | Type MethodName ( MethodRest | FieldRest ) )

        FieldDecl and MethodDecl share the prefix "Modifiers Type IDENTIFIER",
        so the choice is made after that prefix (left factoring): '(' means a
        method, anything else a field. The tree still uses the instructor's
        node names FieldDecl and MethodDecl."""
        start = self.pos
        try:
            modifiers = self._parse_modifiers()
            if self._check("VOID"):
                return_type = ParseNode("ReturnType", children=[ParseNode.leaf(self._advance())])
                decl = self._parse_method_rest(modifiers, return_type, self._parse_method_name())
            elif self._starts_type():
                type_node = self._parse_type()
                name = self._expect("IDENTIFIER")
                if self._check("LPAR"):
                    decl = self._parse_method_rest(modifiers,
                                                   ParseNode("ReturnType", children=[type_node]),
                                                   ParseNode("MethodName", children=[name]))
                else:
                    decl = self._parse_field_rest(modifiers, type_node, name)
            else:
                self._fail("'void'", "type")
            return ParseNode("Member", children=[decl])
        except ParseError:
            self._synchronize_member(start)
            return None

    def _parse_modifiers(self) -> ParseNode:
        """Modifiers = { PUBLIC | STATIC }"""
        node = ParseNode("Modifiers")
        while self._check_any(MODIFIERS):
            node.add(ParseNode.leaf(self._advance()))
        return node

    def _parse_method_name(self) -> ParseNode:
        """MethodName = IDENTIFIER   (`main` is an IDENTIFIER in Phase 01)"""
        return ParseNode("MethodName", children=[self._expect("IDENTIFIER")])

    def _parse_field_rest(self, modifiers: ParseNode, type_node: ParseNode,
                          name: ParseNode) -> ParseNode:
        """FieldRest = [ ASSIGN Expression ] SEMICOLON
        (factors FieldDecl's two alternatives: with and without initializer)"""
        node = ParseNode("FieldDecl", children=[modifiers, type_node, name])
        assign = self._match("ASSIGN")
        if assign:
            node.add(assign)
            node.add(self._parse_expression())
        node.add(self._expect_semicolon())
        return node

    def _parse_method_rest(self, modifiers: ParseNode, return_type: ParseNode,
                           name: ParseNode) -> ParseNode:
        """MethodRest = LPAR ParamList RPAR Block"""
        node = ParseNode("MethodDecl", children=[modifiers, return_type, name])
        try:
            node.add(self._expect("LPAR"))
            node.add(self._parse_param_list())
            node.add(self._expect("RPAR"))
        except ParseError:
            # Broken header: skip to the body so its statements are still checked.
            self._skip_until(("LCUR", "RCUR", "SEMICOLON", "CLASS", "PUBLIC", "STATIC", "VOID"))
            if not self._check("LCUR"):
                raise
        node.add(self._parse_block())
        return node

    def _starts_type(self) -> bool:
        return self._check_any(TYPE_KEYWORDS) or self._check("IDENTIFIER")

    def _parse_type(self) -> ParseNode:
        """Type = ( INT | FLOAT | BOOLEAN_TYPE | CHAR | STRING_TYPE | IDENTIFIER ) { LSQU RSQU }"""
        node = ParseNode("Type")
        if not self._starts_type():
            self._fail("type")
        node.add(ParseNode.leaf(self._advance()))
        while self._check("LSQU"):
            node.add(self._expect("LSQU"))
            node.add(self._expect("RSQU"))
        return node

    def _parse_param_list(self) -> ParseNode:
        """ParamList = [ Param { COMMA Param } ]"""
        node = ParseNode("ParamList")
        if self._check("RPAR"):
            return node                       # epsilon
        node.add(self._parse_param())
        while not self._check("RPAR"):
            if not self._check("COMMA"):
                self._fail("','", "')'")
            node.add(ParseNode.leaf(self._advance()))
            node.add(self._parse_param())
        return node

    def _parse_param(self) -> ParseNode:
        """Param = Type IDENTIFIER"""
        return ParseNode("Param", children=[self._parse_type(), self._expect("IDENTIFIER")])

    # =========================================================================
    # Statements
    # =========================================================================

    def _parse_block(self) -> ParseNode:
        """Block = LCUR StmtList RCUR"""
        node = ParseNode("Block")
        node.add(self._expect("LCUR"))
        node.add(self._parse_stmt_list())
        node.add(self._expect("RCUR"))
        return node

    def _parse_stmt_list(self) -> ParseNode:
        """StmtList = { Statement }"""
        node = ParseNode("StmtList")
        while not self._check_any(("RCUR", "EOF")):
            node.add(self._parse_statement())
        return node

    def _parse_statement(self) -> ParseNode | None:
        """Statement = VarDecl SEMICOLON | AssignStmt SEMICOLON
                     | ExprStmt SEMICOLON | ReturnStmt SEMICOLON
                     | IfStmt | WhileStmt | ForStmt | Block

        This is the main recovery point: on a syntax error the rest of the
        statement is skipped (panic mode) and None is returned."""
        start = self.pos
        node = ParseNode("Statement")
        try:
            if self._check("IF"):
                node.add(self._parse_if_stmt())
            elif self._check("WHILE"):
                node.add(self._parse_while_stmt())
            elif self._check("FOR"):
                node.add(self._parse_for_stmt())
            elif self._check("LCUR"):
                node.add(self._parse_block())
            elif self._check("RETURN"):
                node.add(self._parse_return_stmt())
                node.add(self._expect_semicolon())
            elif self._starts_var_decl():
                node.add(self._parse_var_decl())
                node.add(self._expect_semicolon())
            elif self._check("IDENTIFIER"):
                node.add(self._parse_assign_or_expr_stmt(allow_call=True))
                node.add(self._expect_semicolon())
            else:
                self._fail("statement")
            return node
        except ParseError:
            self._synchronize_statement(start)
            return None

    def _starts_var_decl(self) -> bool:
        """Statement disambiguation (VarDecl vs AssignStmt vs ExprStmt).
          type keyword            -> VarDecl      int x ...
          IDENTIFIER IDENTIFIER   -> VarDecl      Student s ...
          IDENTIFIER [ ]          -> VarDecl      Student[] list ...
        Empty brackets never occur in an expression, so the last case is
        safe. Everything else starting with IDENTIFIER is an assignment or a
        method call, see _parse_assign_or_expr_stmt()."""
        if self._check_any(TYPE_KEYWORDS):
            return True
        if not self._check("IDENTIFIER"):
            return False
        second = self._peek(1).type
        return second == "IDENTIFIER" or (second == "LSQU" and self._peek(2).type == "RSQU")

    def _parse_var_decl(self) -> ParseNode:
        """VarDecl = Type VarDeclarator { COMMA VarDeclarator }"""
        node = ParseNode("VarDecl", children=[self._parse_type(), self._parse_var_declarator()])
        while self._check("COMMA"):
            node.add(ParseNode.leaf(self._advance()))
            node.add(self._parse_var_declarator())
        return node

    def _parse_var_declarator(self) -> ParseNode:
        """VarDeclarator = IDENTIFIER [ ASSIGN Expression ]"""
        node = ParseNode("VarDeclarator", children=[self._expect("IDENTIFIER")])
        assign = self._match("ASSIGN")
        if assign:
            node.add(assign)
            node.add(self._parse_expression())
        return node

    def _parse_assign_or_expr_stmt(self, allow_call: bool) -> ParseNode:
        """AssignStmt = LValue ASSIGN Expression
           ExprStmt   = PostfixExpr            (must end in a method call)
           LValue     = IDENTIFIER { LSQU Expression RSQU | DOT IDENTIFIER }

        Both start with the same postfix chain (x, a[i], obj.f, obj.m(...)),
        so the chain is parsed once and the next token decides:
          * chain ends in a call               -> ExprStmt   foo(); obj.m(1);
          * chain has no call and '=' follows  -> AssignStmt x = 1; a[i] = 2;
          * anything else is a syntax error.
        `allow_call` is False in ForInit, where only an assignment is allowed."""
        target = self._parse_postfix_expr()
        if self._ends_in_call(target):
            if not allow_call:
                self._fail("'='")
            return ParseNode("ExprStmt", children=[target])
        if self._contains_call(target):          # e.g. foo().x  (neither form)
            self._fail("'('")
        if not self._check("ASSIGN"):
            last = target.children[-1] if target.name == "PostfixExpr" else target
            if allow_call and last.name != "ArrayIndex":
                self._fail("'='", "'('")
            self._fail("'='")
        return ParseNode("AssignStmt", children=[self._to_lvalue(target),
                                                 self._expect("ASSIGN"),
                                                 self._parse_expression()])

    @staticmethod
    def _parts(target: ParseNode) -> list[ParseNode]:
        """[Primary, selector, selector, ...] of a postfix chain."""
        return target.children if target.name == "PostfixExpr" else [target]

    @classmethod
    def _is_call(cls, part: ParseNode) -> bool:
        return part.name == "MethodCall" or (part.name == "Primary" and part.child("LPAR") is not None)

    @classmethod
    def _ends_in_call(cls, target: ParseNode) -> bool:
        return cls._is_call(cls._parts(target)[-1])

    @classmethod
    def _contains_call(cls, target: ParseNode) -> bool:
        return any(cls._is_call(part) for part in cls._parts(target))

    @classmethod
    def _to_lvalue(cls, target: ParseNode) -> ParseNode:
        """Turn a call-free chain into LValue: IDENTIFIER, then its selectors."""
        primary, *selectors = cls._parts(target)
        return ParseNode("LValue", children=[primary.children[0], *selectors])

    def _parse_return_stmt(self) -> ParseNode:
        """ReturnStmt = RETURN [ Expression ]"""
        node = ParseNode("ReturnStmt", children=[self._expect("RETURN")])
        if self._starts_expression():
            node.add(self._parse_expression())
        return node

    def _parse_condition(self, node: ParseNode) -> None:
        """The `LPAR Expression RPAR` part of if/while, with its own recovery
        so that a bad condition does not discard the body."""
        try:
            node.add(self._expect("LPAR"))
            if self._check("RPAR"):
                self._fail("condition expression")
            node.add(self._parse_expression())
            node.add(self._expect("RPAR"))
        except ParseError:
            self._recover_header(stop_at_semicolon=True)

    def _parse_if_stmt(self) -> ParseNode:
        """IfStmt = IF LPAR Expression RPAR Statement [ ELSE Statement ]

        The two instructor alternatives are left-factored into one rule with
        an optional ELSE part. The ELSE is taken greedily right after the
        then-branch, so it binds to the nearest unmatched IF (dangling else)."""
        node = ParseNode("IfStmt", children=[self._expect("IF")])
        self._parse_condition(node)
        node.add(self._parse_statement())
        else_leaf = self._match("ELSE")
        if else_leaf:
            node.add(else_leaf)
            node.add(self._parse_statement())
        return node

    def _parse_while_stmt(self) -> ParseNode:
        """WhileStmt = WHILE LPAR Expression RPAR Statement"""
        node = ParseNode("WhileStmt", children=[self._expect("WHILE")])
        self._parse_condition(node)
        node.add(self._parse_statement())
        return node

    def _parse_for_stmt(self) -> ParseNode:
        """ForStmt = FOR LPAR ForInit SEMICOLON Expression SEMICOLON ForUpdate RPAR Statement"""
        node = ParseNode("ForStmt", children=[self._expect("FOR")])
        try:
            node.add(self._expect("LPAR"))
            node.add(self._parse_for_init())
            node.add(self._expect("SEMICOLON"))
            node.add(self._parse_expression())
            node.add(self._expect("SEMICOLON"))
            node.add(self._parse_for_update())
            node.add(self._expect("RPAR"))
        except ParseError:
            self._recover_header(stop_at_semicolon=False)
        node.add(self._parse_statement())
        return node

    def _parse_for_init(self) -> ParseNode:
        """ForInit = [ VarDecl | AssignStmt ]"""
        node = ParseNode("ForInit")
        if self._check("SEMICOLON"):
            return node                       # epsilon
        if self._starts_var_decl():
            node.add(self._parse_var_decl())
        elif self._check("IDENTIFIER"):
            node.add(self._parse_assign_or_expr_stmt(allow_call=False))
        else:
            self._fail("variable declaration", "assignment", "';'")
        return node

    def _parse_for_update(self) -> ParseNode:
        """ForUpdate = [ AssignStmt | ExprStmt ]"""
        node = ParseNode("ForUpdate")
        if self._check("RPAR"):
            return node                       # epsilon
        if not self._check("IDENTIFIER"):
            self._fail("assignment", "method call", "')'")
        node.add(self._parse_assign_or_expr_stmt(allow_call=True))
        return node

    # =========================================================================
    # Expressions (lowest to highest precedence)
    #
    # A level only creates a node when it actually applies its operator, so
    # `x` is Expression -> Primary -> IDENTIFIER instead of a chain through
    # all eight levels. The order of the calls still enforces precedence.
    # =========================================================================

    def _starts_expression(self) -> bool:
        """FIRST(Expression)"""
        return (self._check_any(LITERALS | {"IDENTIFIER", "LPAR"})
                or self._check("LOGOP", "!") or self._check("MATHOP", "-"))

    def _parse_expression(self) -> ParseNode:
        """Expression = OrExpr"""
        return ParseNode("Expression", children=[self._parse_or_expr()])

    def _parse_binary(self, name: str, operand: Callable[[], ParseNode],
                      op_type: str, op_lexemes: set[str]) -> ParseNode:
        """Shared code for every rule of the form
               Name = Operand { op Operand }
        The loop makes the operator left-associative; children are stored
        flat: [Operand, op, Operand, op, Operand]."""
        first = operand()
        if not self._check_op(op_type, op_lexemes):
            return first                      # no operator at this level
        node = ParseNode(name, children=[first])
        while self._check_op(op_type, op_lexemes):
            node.add(ParseNode.leaf(self._advance()))
            node.add(operand())
        return node

    def _parse_or_expr(self) -> ParseNode:
        """OrExpr = AndExpr { LOGOP("||") AndExpr }"""
        return self._parse_binary("OrExpr", self._parse_and_expr, "LOGOP", {"||"})

    def _parse_and_expr(self) -> ParseNode:
        """AndExpr = EqExpr { LOGOP("&&") EqExpr }"""
        return self._parse_binary("AndExpr", self._parse_eq_expr, "LOGOP", {"&&"})

    def _parse_eq_expr(self) -> ParseNode:
        """EqExpr = RelExpr { LOGOP("==" | "!=") RelExpr }"""
        return self._parse_binary("EqExpr", self._parse_rel_expr, "LOGOP", {"==", "!="})

    def _parse_rel_expr(self) -> ParseNode:
        """RelExpr = AddExpr { LOGOP("<" | "<=" | ">" | ">=") AddExpr }"""
        return self._parse_binary("RelExpr", self._parse_add_expr, "LOGOP", {"<", "<=", ">", ">="})

    def _parse_add_expr(self) -> ParseNode:
        """AddExpr = MulExpr { MATHOP("+" | "-") MulExpr }"""
        return self._parse_binary("AddExpr", self._parse_mul_expr, "MATHOP", {"+", "-"})

    def _parse_mul_expr(self) -> ParseNode:
        """MulExpr = UnaryExpr { MATHOP("*" | "/" | "%") UnaryExpr }"""
        return self._parse_binary("MulExpr", self._parse_unary_expr, "MATHOP", {"*", "/", "%"})

    def _parse_unary_expr(self) -> ParseNode:
        """UnaryExpr = ( LOGOP("!") | MATHOP("-") ) UnaryExpr | PostfixExpr
        Recursion on the right makes unary operators right-associative: !!x, - -x."""
        if self._check("LOGOP", "!") or self._check("MATHOP", "-"):
            operator = ParseNode.leaf(self._advance())
            return ParseNode("UnaryExpr", children=[operator, self._parse_unary_expr()])
        return self._parse_postfix_expr()

    def _parse_postfix_expr(self) -> ParseNode:
        """PostfixExpr = Primary { ArrayIndex | FieldAccess | MethodCall }
           ArrayIndex  = LSQU Expression RSQU
           FieldAccess = DOT IDENTIFIER
           MethodCall  = DOT IDENTIFIER LPAR ArgList RPAR"""
        primary = self._parse_primary()
        if not self._check_any(("LSQU", "DOT")):
            return primary
        node = ParseNode("PostfixExpr", children=[primary])
        while self._check_any(("LSQU", "DOT")):
            if self._check("LSQU"):
                node.add(ParseNode("ArrayIndex", children=[
                    ParseNode.leaf(self._advance()), self._parse_expression(), self._expect("RSQU")]))
            else:
                dot = ParseNode.leaf(self._advance())
                name = self._expect("IDENTIFIER")
                if self._check("LPAR"):
                    node.add(ParseNode("MethodCall", children=[
                        dot, name, ParseNode.leaf(self._advance()),
                        self._parse_arg_list(), self._expect("RPAR")]))
                else:
                    node.add(ParseNode("FieldAccess", children=[dot, name]))
        return node

    def _parse_primary(self) -> ParseNode:
        """Primary = IDENTIFIER [ LPAR ArgList RPAR ]
                   | NUMBER | STRING | BOOLEAN
                   | LPAR Expression RPAR"""
        node = ParseNode("Primary")
        if self._check("IDENTIFIER"):
            node.add(ParseNode.leaf(self._advance()))
            if self._check("LPAR"):           # method call: foo(args)
                node.add(ParseNode.leaf(self._advance()))
                node.add(self._parse_arg_list())
                node.add(self._expect("RPAR"))
        elif self._check_any(LITERALS):
            node.add(ParseNode.leaf(self._advance()))
        elif self._check("LPAR"):
            node.add(ParseNode.leaf(self._advance()))
            node.add(self._parse_expression())
            node.add(self._expect("RPAR"))
        else:
            self._fail("expression")
        return node

    def _parse_arg_list(self) -> ParseNode:
        """ArgList = [ Expression { COMMA Expression } ]"""
        node = ParseNode("ArgList")
        if self._check("RPAR"):
            return node                       # epsilon
        node.add(self._parse_expression())
        while not self._check("RPAR"):
            if not self._check("COMMA"):
                self._fail("','", "')'")
            node.add(ParseNode.leaf(self._advance()))
            node.add(self._parse_expression())
        return node
