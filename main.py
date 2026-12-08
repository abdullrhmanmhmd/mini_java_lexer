"""Mini Java compiler driver: Phase 01 (lexer) -> Phase 02 (parser)
-> Phase 03 (semantic analyzer).

Usage: python main.py <input-file> [--tokens] [--parse-tree] [--symbols]

  --tokens       also print the token stream produced by the lexer
  --parse-tree   also print the plain Phase 02 parse tree
  --symbols      on semantic errors, also print the symbol table built so far

The semantic analyzer only runs when there are no lexical or syntax errors.
Exit codes: 0 = valid program, 1 = lexical, syntax or semantic errors,
            2 = incorrect usage or an unreadable file.
"""

import sys
from pathlib import Path

from lexer import Lexer
from semantic_analyzer import SemanticAnalyzer
from syntax_parser import Parser

OPTIONS = {"--tokens", "--parse-tree", "--symbols"}


def compile_source(source: str, options: set[str] = frozenset()) -> int:
    """Run all phases on `source`, print the results, return the exit code."""
    scan = Lexer(source).scan()
    # The parser always runs, even after lexical errors: the lexer simply left
    # the bad characters out of the token stream, so parsing is still safe.
    parse = Parser(scan.tokens).parse()

    if "--tokens" in options:
        print("=== Tokens ===")
        for token in scan.tokens:
            print(f"{token.type:<13} {token.lexeme!r:<20} line {token.line}, column {token.column}")
        print()

    # ----- Phase 01 -----------------------------------------------------------
    print("=== Lexical Analysis ===")
    if scan.errors:
        for error in scan.errors:
            print(f"Lexical {error}")          # "Lexical Error: invalid character ..."
    else:
        print("No lexical errors.")
    print()

    # ----- Phase 02 -----------------------------------------------------------
    print("=== Syntax Analysis ===")
    if scan.errors or not parse.success:
        for error in parse.errors:
            print(error)
        print("Syntax Analysis Failed.")
        if scan.errors:
            print(f"{len(scan.errors)} lexical error(s) found.")
        print(f"{len(parse.errors)} syntax error(s) found.")
        print("Semantic analysis was not run because the program has errors.")
        return 1
    print("Syntax Analysis Successful.")
    if "--parse-tree" in options:
        print()
        print(parse.tree.pretty())
    print()

    # ----- Phase 03 -----------------------------------------------------------
    print("=== Semantic Analysis ===")
    result = SemanticAnalyzer(parse.tree).analyze()
    if not result.success:
        for error in result.errors:
            print(error)
        print("Semantic Analysis Failed.")
        print(f"{len(result.errors)} semantic error(s) found.")
        if "--symbols" in options:
            print()
            print("=== Symbol Table (as far as it was built) ===")
            print(result.table.dump())
        return 1

    print("Semantic Analysis Successful. Program is valid.")
    print()
    print("=== Symbol Table ===")
    print(result.table.dump())
    print()
    print("=== Annotated Parse Tree ===")
    print(parse.tree.pretty(annotated=True))
    return 0


def main(argv: list[str]) -> int:
    files = [a for a in argv if a not in OPTIONS]
    if len(files) != 1:
        print("Usage: python main.py <input-file> [--tokens] [--parse-tree] [--symbols]",
              file=sys.stderr)
        return 2
    try:
        source = Path(files[0]).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as error:
        print(f"Cannot read input: {error}", file=sys.stderr)
        return 2
    return compile_source(source, set(argv) & OPTIONS)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
