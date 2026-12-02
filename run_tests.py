"""Run every program in tests/ and check the number of errors it produces.

Each test file starts with a comment that states the expected result:
    // EXPECT: lexical=0 syntax=0

Usage: python run_tests.py         summary table
       python run_tests.py -v      also print every error message
"""

import re
import sys
from pathlib import Path

from lexer import Lexer
from syntax_parser import Parser

EXPECT = re.compile(r"//\s*EXPECT:\s*lexical=(\d+)\s+syntax=(\d+)")


def main() -> int:
    verbose = "-v" in sys.argv
    failures = 0
    for path in sorted(Path(__file__).parent.joinpath("tests").glob("*.txt")):
        source = path.read_text(encoding="utf-8-sig")
        expect = EXPECT.search(source)
        scan = Lexer(source).scan()
        result = Parser(scan.tokens).parse()
        got = (len(scan.errors), len(result.errors))
        if expect is None:
            status = "NO EXPECT LINE"
            failures += 1
        elif got == (int(expect.group(1)), int(expect.group(2))):
            status = "PASS"
        else:
            status = f"FAIL (expected lexical={expect.group(1)} syntax={expect.group(2)})"
            failures += 1
        print(f"{path.name:<38} lexical={got[0]} syntax={got[1]}  {status}")
        if verbose:
            for error in scan.errors:
                print(f"    Lexical {error}")
            for error in result.errors:
                print(f"    {error}")
    print(f"\n{'All tests passed.' if not failures else f'{failures} test(s) failed.'}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
