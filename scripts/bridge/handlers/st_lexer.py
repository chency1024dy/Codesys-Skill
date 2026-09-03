# -*- coding: utf-8 -*-
"""Small, conservative IEC 61131-3 lexer used by read-only analysis.

The bridge runs in IronPython 2 inside CODESYS, so this module deliberately
avoids dataclasses, annotations, f-strings, and third-party packages.  It is
not a compiler.  Its job is to remove comments, literals, and pragmas without
losing source positions before the reference index applies narrow patterns.
"""

import time


TWO_CHARACTER_SYMBOLS = (
    ":=", "=>", "<=", ">=", "<>", "..", "**", "->",
)


def to_text(value):
    if value is None:
        return ""
    try:
        return unicode(value)
    except Exception:
        return str(value)


def _position(text, offset):
    """Return one-based line/column for an offset.

    This helper is used only for malformed-token diagnostics.  Normal token
    positions are maintained incrementally by ``lex``.
    """
    prefix = text[:offset]
    return prefix.count("\n") + 1, offset - prefix.rfind("\n")


def _token(kind, value, start, end, line, column, end_line, end_column):
    row = {
        "kind": kind,
        "value": value,
        "offset": start,
        "endOffset": end,
        "line": line,
        "column": column,
        "endLine": end_line,
        "endColumn": end_column,
    }
    if kind == "identifier":
        row["normalized"] = value.upper()
    return row


def _advance(text, index, line, column, count=1):
    limit = min(len(text), index + count)
    while index < limit:
        current = text[index]
        if current == "\n":
            line += 1
            column = 1
        elif current == "\r" and (
            index + 1 >= len(text) or text[index + 1] != "\n"
        ):
            # Preserve original offsets instead of normalizing newlines.  A
            # CRLF pair is counted when its LF is consumed; a lone CR is also
            # a line ending.
            line += 1
            column = 1
        else:
            column += 1
        index += 1
    return index, line, column


def lex(source, max_tokens=None, deadline=None, clock=None):
    """Tokenize source and return ``{"tokens": ..., "issues": ...}``.

    Nested ``(* ... *)`` comments, ``//`` comments, both IEC string quote
    styles, ``$`` string escapes, and CODESYS ``{...}`` pragmas are handled.
    Comment and literal contents are never returned as identifiers.
    """
    # Keep the original newline bytes so offset/endOffset always address the
    # source returned by CODESYS.  _advance handles CRLF and lone CR line ends.
    text = to_text(source)
    tokens = []
    issues = []
    index = 0
    line = 1
    column = 1
    length = len(text)
    clock = clock or time.time
    next_deadline_check = [0]

    def check_deadline(force=False):
        if deadline is None:
            return
        if force or index >= next_deadline_check[0]:
            if clock() > deadline:
                raise ValueError("duration_limit_exceeded")
            # Checking every character makes large sources unnecessarily
            # expensive.  256 source characters still keeps cancellation
            # responsive while bounding clock calls.
            next_deadline_check[0] = index + 256

    def append_token(kind, value, start, start_line, start_column):
        if max_tokens is not None and len(tokens) >= max_tokens:
            raise ValueError("token_limit_exceeded")
        tokens.append(
            _token(
                kind,
                value,
                start,
                index,
                start_line,
                start_column,
                line,
                column,
            )
        )

    while index < length:
        check_deadline()
        char = text[index]

        if char.isspace():
            index, line, column = _advance(text, index, line, column)
            continue

        # IEC line comment.
        if text.startswith("//", index):
            while index < length and text[index] not in ("\r", "\n"):
                index, line, column = _advance(text, index, line, column)
                check_deadline()
            continue

        # IEC block comments can be nested in CODESYS.
        if text.startswith("(*", index):
            start = index
            start_line = line
            start_column = column
            depth = 1
            index, line, column = _advance(text, index, line, column, 2)
            while index < length and depth:
                if text.startswith("(*", index):
                    depth += 1
                    index, line, column = _advance(text, index, line, column, 2)
                elif text.startswith("*)", index):
                    depth -= 1
                    index, line, column = _advance(text, index, line, column, 2)
                else:
                    index, line, column = _advance(text, index, line, column)
                check_deadline()
            if depth:
                issues.append({
                    "code": "unterminated_block_comment",
                    "message": "Unterminated IEC block comment",
                    "offset": start,
                    "line": start_line,
                    "column": start_column,
                })
            continue

        # CODESYS pragmas are metadata, not executable ST.  Preserve one
        # opaque token so conditional-compilation uncertainty can be reported.
        if char == "{":
            start = index
            start_line = line
            start_column = column
            index, line, column = _advance(text, index, line, column)
            quote = None
            escaped = False
            while index < length:
                current = text[index]
                if quote is not None:
                    if escaped:
                        escaped = False
                    elif current == "$":
                        escaped = True
                    elif current == quote:
                        quote = None
                elif current in ("'", '"'):
                    quote = current
                elif current == "}":
                    index, line, column = _advance(text, index, line, column)
                    break
                index, line, column = _advance(text, index, line, column)
                check_deadline()
            value = text[start:index]
            append_token("pragma", value, start, start_line, start_column)
            if not value.endswith("}"):
                issues.append({
                    "code": "unterminated_pragma",
                    "message": "Unterminated CODESYS pragma",
                    "offset": start,
                    "line": start_line,
                    "column": start_column,
                })
            continue

        # IEC STRING and WSTRING literals.  A dollar escapes the following
        # character, including a quote.
        if char in ("'", '"'):
            quote = char
            start = index
            start_line = line
            start_column = column
            index, line, column = _advance(text, index, line, column)
            closed = False
            while index < length:
                current = text[index]
                if current == "$" and index + 1 < length:
                    index, line, column = _advance(text, index, line, column, 2)
                    check_deadline()
                    continue
                index, line, column = _advance(text, index, line, column)
                check_deadline()
                if current == quote:
                    closed = True
                    break
            append_token("string", text[start:index], start, start_line, start_column)
            if not closed:
                issues.append({
                    "code": "unterminated_string",
                    "message": "Unterminated IEC string literal",
                    "offset": start,
                    "line": start_line,
                    "column": start_column,
                })
            continue

        if char == "_" or char.isalpha():
            start = index
            start_line = line
            start_column = column
            index, line, column = _advance(text, index, line, column)
            while index < length:
                current = text[index]
                if current == "_" or current.isalnum():
                    index, line, column = _advance(text, index, line, column)
                    check_deadline()
                else:
                    break
            append_token(
                "identifier", text[start:index], start, start_line, start_column
            )
            continue

        if char.isdigit():
            start = index
            start_line = line
            start_column = column
            index, line, column = _advance(text, index, line, column)
            while index < length:
                current = text[index]
                if current.isalnum() or current in ("_", ".", "#"):
                    index, line, column = _advance(text, index, line, column)
                    check_deadline()
                else:
                    break
            append_token("number", text[start:index], start, start_line, start_column)
            continue

        start = index
        start_line = line
        start_column = column
        symbol = None
        for candidate in TWO_CHARACTER_SYMBOLS:
            if text.startswith(candidate, index):
                symbol = candidate
                break
        if symbol is None:
            symbol = char
        index, line, column = _advance(
            text, index, line, column, len(symbol)
        )
        append_token("symbol", symbol, start, start_line, start_column)

    check_deadline(True)
    return {"tokens": tokens, "issues": issues, "sourceLength": length}


def significant(tokens):
    """Return tokens relevant to lexical reference patterns."""
    return [row for row in tokens if row.get("kind") not in ("string", "pragma")]
