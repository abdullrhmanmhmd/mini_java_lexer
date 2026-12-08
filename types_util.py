"""Type system for the Mini Java semantic analyzer (Phase 03).

Types are plain strings, which keeps them easy to print and compare:
    "int", "float", "boolean", "char", "String", "void",
    a class name such as "Student",
    an array type such as "int[]" or "Student[][]",
    and the special type "error".

The "error" type is given to any expression that already caused an error.
Every check treats it as compatible with everything, so one mistake does not
produce a chain of follow-on errors.
"""

INT, FLOAT, BOOLEAN, CHAR, STRING, VOID = "int", "float", "boolean", "char", "String", "void"
ERROR = "error"

PRIMITIVE_TYPES = {INT, FLOAT, BOOLEAN, CHAR, STRING}

# Phase 01 type keyword token -> type name.
TYPE_KEYWORD_TO_TYPE = {
    "INT": INT, "FLOAT": FLOAT, "BOOLEAN_TYPE": BOOLEAN,
    "CHAR": CHAR, "STRING_TYPE": STRING,
}


def is_numeric(type_name: str) -> bool:
    return type_name in (INT, FLOAT)


def is_array(type_name: str) -> bool:
    return type_name.endswith("[]")


def element_type(array_type: str) -> str:
    """"int[][]" -> "int[]";  "int[]" -> "int"."""
    return array_type[:-2]


def base_type(type_name: str) -> str:
    """"Student[][]" -> "Student"."""
    while is_array(type_name):
        type_name = element_type(type_name)
    return type_name


def compatible(target: str, source: str) -> bool:
    """Can a value of type `source` be stored in a place of type `target`?

    * yes if either side is "error" (the error was already reported),
    * yes if both types are the same,
    * yes for the only widening conversion: int -> float,
    * no otherwise (this includes void, and char <-> int)."""
    if target == ERROR or source == ERROR:
        return True
    if source == VOID:
        return False
    return target == source or (target == FLOAT and source == INT)


def literal_type(token_type: str, lexeme: str) -> str:
    """Type of a literal token:
    NUMBER without '.' -> int, with '.' -> float;  BOOLEAN -> boolean;
    STRING in double quotes -> String;  STRING in single quotes holding
    exactly one character (an escape like '\\n' counts as one) -> char,
    otherwise String."""
    if token_type == "NUMBER":
        return FLOAT if "." in lexeme else INT
    if token_type == "BOOLEAN":
        return BOOLEAN
    if token_type == "STRING":
        body = lexeme[1:-1]
        if lexeme.startswith("'") and (len(body) == 1 or (len(body) == 2 and body[0] == "\\")):
            return CHAR
        return STRING
    return ERROR


def binary_result(operator: str, left: str, right: str) -> tuple[str, str | None]:
    """Type rule for a binary operator.

    Returns (result_type, problem). `problem` is None when the operands are
    valid, otherwise a description of the operands that were expected.
    If an operand is already "error" the result is "error" with no problem.

      + - * / %       numeric operands; float if either is float, else int
      +               String concatenation: a String with any non-void value
      < <= > >=       numeric operands -> boolean
      == !=           compatible operands (either direction) -> boolean
      && ||           boolean operands -> boolean
    """
    if left == ERROR or right == ERROR:
        return ERROR, None
    if operator == "+" and STRING in (left, right) and VOID not in (left, right):
        return STRING, None
    if operator in ("+", "-", "*", "/", "%"):
        if is_numeric(left) and is_numeric(right):
            return (FLOAT if FLOAT in (left, right) else INT), None
        return ERROR, "numeric operands (int or float)"
    if operator in ("<", "<=", ">", ">="):
        if is_numeric(left) and is_numeric(right):
            return BOOLEAN, None
        return ERROR, "numeric operands (int or float)"
    if operator in ("==", "!="):
        if VOID not in (left, right) and (compatible(left, right) or compatible(right, left)):
            return BOOLEAN, None
        return ERROR, "operands of compatible types"
    if operator in ("&&", "||"):
        if left == BOOLEAN and right == BOOLEAN:
            return BOOLEAN, None
        return ERROR, "boolean operands"
    return ERROR, f"a known operator, not '{operator}'"


def unary_result(operator: str, operand: str) -> tuple[str, str | None]:
    """Type rule for unary '!' (boolean -> boolean) and '-' (numeric -> same)."""
    if operand == ERROR:
        return ERROR, None
    if operator == "!":
        return (BOOLEAN, None) if operand == BOOLEAN else (ERROR, "boolean")
    return (operand, None) if is_numeric(operand) else (ERROR, "int or float")


def signature(name: str, param_types: list[str]) -> str:
    """add, [int, float] -> "add(int, float)"."""
    return f"{name}({', '.join(param_types)})"
