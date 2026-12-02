"""Mini Java compiler driver: Phase 01 (lexer) followed by Phase 02 (parser).

Usage: python main.py <input-file> [--tokens]

  --tokens   also print the token stream produced by the lexer

Exit codes: 0 = no errors, 1 = lexical and/or syntax errors,
            2 = incorrect usage or an unreadable file.
"""

import sys
from pathlib import Path

from lexer import Lexer
from syntax_parser import Parser


def compile_source(source: str, show_tokens: bool = False) -> int:
    """Run both phases on `source`, print the results, return the exit code."""
    scan = Lexer(source).scan()
    # The parser always runs, even after lexical errors: the lexer simply left
    # the bad characters out of the token stream, so parsing is still safe.
    result = Parser(scan.tokens).parse()

    if show_tokens:
        print("=== Tokens ===")
        for token in scan.tokens:
            print(f"{token.type:<13} {token.lexeme!r:<20} line {token.line}, column {token.column}")
        print()

    print("=== Lexical Analysis ===")
    if scan.errors:
        for error in scan.errors:
            print(f"Lexical {error}")          # "Lexical Error: invalid character ..."
    else:
        print("No lexical errors.")
    print()

    print("=== Syntax Analysis ===")
    if not scan.errors and result.success:
        print("Syntax Analysis Successful.")
        print()
        print(result.tree.pretty())
        return 0

    for error in result.errors:
        print(error)
    print("Syntax Analysis Failed.")
    if scan.errors:
        print(f"{len(scan.errors)} lexical error(s) found.")
    print(f"{len(result.errors)} syntax error(s) found.")
    print("The parse tree is not printed because errors were found.")
    return 1


def main(argv: list[str]) -> int:
    args = [a for a in argv if a != "--tokens"]
    if len(args) != 1:
        print("Usage: python main.py <input-file> [--tokens]", file=sys.stderr)
        return 2
    try:
        source = Path(args[0]).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as error:
        print(f"Cannot read input: {error}", file=sys.stderr)
        return 2
    return compile_source(source, show_tokens="--tokens" in argv)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
