# Mini Java Compiler: Phase 02, Syntax Analyzer

CSCI415 Compiler Design. Implemented in Python 3.10+ (standard library only). No parser generators were used.

| File | Role |
|---|---|
| `lexer.py` | Phase 01 lexical analyzer, unchanged; it produces the token stream |
| `syntax_parser.py` | Recursive-descent parser, error reporting and panic-mode recovery |
| `parse_tree.py` | `ParseNode`, the parse tree data structure, and its printer |
| `main.py` | Driver: `python main.py <file>` runs the lexer, then the parser |
| `run_tests.py`, `tests/` | 4 valid and 9 invalid test programs with their expected error counts |

## a. Grammar (EBNF, final form)

`{ x }` means zero or more and `[ x ]` means optional. Terminals are the exact Phase 01 token types. `LOGOP("&&")` means a `LOGOP` token with that lexeme.

```ebnf
Program       = ClassDecl { ClassDecl } EOF ;
ClassDecl     = CLASS IDENTIFIER LCUR MemberList RCUR ;
MemberList    = { Member } ;
Member        = Modifiers ( VOID MethodName MethodRest
                          | Type IDENTIFIER ( MethodRest | FieldRest ) ) ;
FieldRest     = [ ASSIGN Expression ] SEMICOLON ;      (* -> FieldDecl node  *)
MethodRest    = LPAR ParamList RPAR Block ;            (* -> MethodDecl node *)
MethodName    = IDENTIFIER ;
Modifiers     = { PUBLIC | STATIC } ;
Type          = ( INT | FLOAT | BOOLEAN_TYPE | CHAR | STRING_TYPE | IDENTIFIER ) { LSQU RSQU } ;
ParamList     = [ Param { COMMA Param } ] ;
Param         = Type IDENTIFIER ;

Block         = LCUR StmtList RCUR ;
StmtList      = { Statement } ;
Statement     = VarDecl SEMICOLON | AssignStmt SEMICOLON | ExprStmt SEMICOLON
              | ReturnStmt SEMICOLON | IfStmt | WhileStmt | ForStmt | Block ;
VarDecl       = Type VarDeclarator { COMMA VarDeclarator } ;
VarDeclarator = IDENTIFIER [ ASSIGN Expression ] ;
AssignStmt    = LValue ASSIGN Expression ;
LValue        = IDENTIFIER { ArrayIndex | FieldAccess } ;
ExprStmt      = PostfixExpr ;                  (* must end in a method call *)
ReturnStmt    = RETURN [ Expression ] ;
IfStmt        = IF LPAR Expression RPAR Statement [ ELSE Statement ] ;
WhileStmt     = WHILE LPAR Expression RPAR Statement ;
ForStmt       = FOR LPAR ForInit SEMICOLON Expression SEMICOLON ForUpdate RPAR Statement ;
ForInit       = [ VarDecl | AssignStmt ] ;
ForUpdate     = [ AssignStmt | ExprStmt ] ;

Expression    = OrExpr ;
OrExpr        = AndExpr   { LOGOP("||") AndExpr } ;
AndExpr       = EqExpr    { LOGOP("&&") EqExpr } ;
EqExpr        = RelExpr   { LOGOP("==" | "!=") RelExpr } ;
RelExpr       = AddExpr   { LOGOP("<" | "<=" | ">" | ">=") AddExpr } ;
AddExpr       = MulExpr   { MATHOP("+" | "-") MulExpr } ;
MulExpr       = UnaryExpr { MATHOP("*" | "/" | "%") UnaryExpr } ;
UnaryExpr     = ( LOGOP("!") | MATHOP("-") ) UnaryExpr | PostfixExpr ;
PostfixExpr   = Primary { ArrayIndex | FieldAccess | MethodCall } ;
ArrayIndex    = LSQU Expression RSQU ;
FieldAccess   = DOT IDENTIFIER ;
MethodCall    = DOT IDENTIFIER LPAR ArgList RPAR ;
Primary       = IDENTIFIER [ LPAR ArgList RPAR ] | NUMBER | STRING | BOOLEAN
              | LPAR Expression RPAR ;
ArgList       = [ Expression { COMMA Expression } ] ;
```

**Precedence, lowest to highest:** `||`, `&&`, `== !=`, `< <= > >=`, `+ -`, `* / %`, unary `! -`, then postfix (`[ ]`, `.`, calls). All binary operators are left-associative because each `{ }` loop folds from the left. Unary operators are right-associative.

**Properties:**
- **No left recursion.** Rules such as `AddExpr → AddExpr + MulExpr` are written as repetitions `{ }`, and every repetition is a `while` loop in the code.
- **Left factoring.** The instructor's two `FieldDecl` alternatives become one rule with an optional initializer (`FieldRest`). `FieldDecl` and `MethodDecl` share their prefix `Modifiers Type IDENTIFIER`, and the next token (`(` or not) decides between them. The two `IfStmt` alternatives become one rule with an optional `[ ELSE Statement ]`.
- **No ambiguity (dangling else).** After the then-statement, the parser consumes an `ELSE` immediately if one follows, so each `else` binds to the nearest unmatched `if`.

**Statement disambiguation.** `VarDecl`, `AssignStmt` and `ExprStmt` can all begin with `IDENTIFIER`, and this is the only place that needs more than one token of lookahead (at most 3). A type keyword, `IDENTIFIER IDENTIFIER` (`Student s`) or `IDENTIFIER [ ]` (`Student[] s`) starts a `VarDecl`; empty brackets never occur inside an expression. Otherwise the parser reads the shared postfix chain once (`x`, `a[i]`, `o.f`, `o.m()`). If the chain ends in a call, the statement is an `ExprStmt`. If it contains no call and is followed by `=`, the chain becomes the `LValue` of an `AssignStmt`.

**Departures from the instructor's rules:**
- `MethodName` is just `IDENTIFIER`. Phase 01 has no `MAIN` token and lexes `main` as an ordinary identifier, so `IDENTIFIER | MAIN` reduces to `IDENTIFIER`.
- `Modifiers` contains only `PUBLIC` and `STATIC`, because those are the only modifiers Phase 01 defines.

## b. Parsing technique: recursive descent

There is one method per non-terminal: `_parse_class_decl`, `_parse_if_stmt`, `_parse_add_expr`, and so on. Each method's docstring holds the EBNF rule it implements. The parser uses four helpers:
- `_peek(k)` looks ahead without consuming.
- `_advance()` consumes a token, but never moves past `EOF`.
- `_match(t)` consumes a token only if it has type `t`.
- `_expect(t)` requires a token of type `t` and reports an error if it is missing.

All eight binary-operator levels share one helper, `_parse_binary`, which implements `Name = Operand { op Operand }`.

**Why recursive descent:**
- After left factoring and removing left recursion, the grammar is LL(1) apart from the small documented lookahead for statements, so a predictive top-down parser fits it directly.
- The code mirrors the grammar rule by rule, which makes it easy to read, explain and extend.
- No parse tables or generator are needed, which the assignment requires.
- Error messages and recovery points can be written exactly where each construct is parsed.

## c. Parse tree structure

The tree uses a single class, `ParseNode`, defined in `parse_tree.py`:

| Field | Non-terminal node | Terminal node (leaf) |
|---|---|---|
| `name` | Rule name: `ClassDecl`, `IfStmt`, `AddExpr`, … | Token type: `IDENTIFIER`, `SEMICOLON`, … |
| `token` | `None` | The Phase 01 `Token` (lexeme, line, column) |
| `children` | Sub-trees in source order | Empty |

`ParseNode` also provides `child(name)`, `children_named(name)`, `walk()` (pre-order) and `first_token()` for Phase 03.

The tree is printed with `pretty()`. Terminals print as `TOKEN_TYPE (lexeme)`, and a rule that matched nothing prints as `Name (epsilon)`. Every declaration and statement rule produces a node: `Program`, `ClassDecl`, `MemberList`, `Member`, `FieldDecl`, `MethodDecl`, `Block`, `StmtList`, `Statement`, `IfStmt`, and so on.

Expression levels are collapsed. A level creates a node only when it actually applies its operator. For example, `age + 1` becomes `Expression → AddExpr → [Primary → IDENTIFIER (age), MATHOP (+), Primary → NUMBER (1)]` instead of a chain through all eight levels. Precedence is still visible in the shape of the tree: in `a + b * c`, the `MulExpr` is a child of the `AddExpr`. The children of a binary node are stored flat, `[operand, op, operand, op, operand]`, and are read left to right (left-associative).

## d. Syntax error detection and recovery

**Detection.** An error occurs whenever the current token cannot continue the rule being parsed:
- `_expect` finds the wrong token,
- no alternative of a rule matches (for example, no `Primary` can start with `*`),
- an if or while condition is empty,
- a list is missing `,` or `)`.

Every error is reported in this format:

```
Syntax Error: Expected ';' at line 7, column 9, but found 'if'.
```

The line and column are those of the unexpected token, and alternatives are listed (`Expected ',' or ')'`). If a second error occurs at the same token, it is not reported, because it is almost always a cascade of the first.

**Panic-mode recovery.** After an error is recorded, a `ParseError` exception unwinds the stack to the nearest recovery point:

| Recovery point | Skips tokens until |
|---|---|
| Statement | `;` (consumed); or `}`, `{`, `if`, `while`, `for`, `return`, or a type keyword (not consumed) |
| if / while / for header | the start of the body (`{`, a statement keyword, or a `)` followed by a statement), so the body is still checked |
| Method header | the method body `{` |
| Class member | `;`, the next `public` / `static` / `void`, `}` or `class`; a stray `{ … }` is skipped as a whole |
| Class | `{` or the next `class` |

**Missing `;`.** If the token after a statement is on a later line, or is `}`, the error is reported and parsing continues as if the `;` were present. So in the sample `int age = 20` ⏎ `if (…)`, the `if` statement is not lost. On the same line the end of the statement is unclear, so normal panic mode is used.

**Termination.** Every recovery either consumes at least one token or stops at a token where the enclosing loop terminates (`}`, `EOF`). `_advance()` never moves past `EOF`. A fuzz test of 4,000 randomly mutated programs produced no crashes and no hangs.

**Lexical errors.** Phase 01 reports invalid characters and identifiers, unclosed strings and unclosed comments, and leaves the bad text out of the token stream. The parser still runs on the remaining tokens. Lexical and syntax errors are printed together, followed by a summary (`N lexical error(s) found.`, `M syntax error(s) found.`). If there is any error, the parse tree is not printed. A dropped token can cause a follow-on syntax error; for example, `int 2nd = 5;` becomes `int = 5;`. `tests/invalid_08_lexical_errors.txt` shows this case.

**Test results.** `python run_tests.py` checks the exact lexical and syntax error counts of all 13 test programs, and all 13 pass.
