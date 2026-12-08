"""Run every program in tests/ and tests/semantic/ and check the number of
errors each phase produces.

Each test file contains a comment that states the expected result:
    // EXPECT: lexical=0 syntax=0               (Phase 02 tests)
    // EXPECT: lexical=0 syntax=0 semantic=3    (Phase 03 tests)
The semantic analyzer runs only for files that give a semantic count and
have no lexical or syntax errors.

Usage: python run_tests.py         summary table
       python run_tests.py -v      also print every error message
"""

import re
import sys
from pathlib import Path

from lexer import Lexer
from semantic_analyzer import SemanticAnalyzer
from syntax_parser import Parser

EXPECT = re.compile(r"//\s*EXPECT:\s*lexical=(\d+)\s+syntax=(\d+)(?:\s+semantic=(\d+))?")


def main() -> int:
    verbose = "-v" in sys.argv
    failures = 0
    root = Path(__file__).parent / "tests"
    for path in sorted(root.glob("*.txt")) + sorted(root.glob("semantic/*.txt")):
        source = path.read_text(encoding="utf-8-sig")
        expect = EXPECT.search(source)
        scan = Lexer(source).scan()
        result = Parser(scan.tokens).parse()
        semantic_errors = []
        if expect and expect.group(3) is not None and not scan.errors and result.success:
            semantic_errors = SemanticAnalyzer(result.tree).analyze().errors
        got = [len(scan.errors), len(result.errors)]
        wanted = []
        if expect:
            wanted = [int(expect.group(1)), int(expect.group(2))]
            if expect.group(3) is not None:
                wanted.append(int(expect.group(3)))
                got.append(len(semantic_errors))
        counts = " ".join(f"{label}={n}" for label, n in zip(("lexical", "syntax", "semantic"), got))
        if expect is None:
            status = "NO EXPECT LINE"
            failures += 1
        elif got == wanted:
            status = "PASS"
        else:
            status = "FAIL (expected " + " ".join(
                f"{label}={n}" for label, n in zip(("lexical", "syntax", "semantic"), wanted)) + ")"
            failures += 1
        print(f"{str(path.relative_to(root)):<46} {counts:<32} {status}")
        if verbose:
            for error in scan.errors:
                print(f"    Lexical {error}")
            for error in [*result.errors, *semantic_errors]:
                print(f"    {error}")
    print(f"\n{'All tests passed.' if not failures else f'{failures} test(s) failed.'}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
