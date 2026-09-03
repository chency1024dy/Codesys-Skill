import importlib.util
from pathlib import Path
import unittest


HANDLERS = Path(__file__).resolve().parents[1] / "scripts" / "bridge" / "handlers"


def load_module(name):
    spec = importlib.util.spec_from_file_location(name, HANDLERS / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


lexer = load_module("st_lexer")


class StLexerTests(unittest.TestCase):
    def values(self, source):
        return [row["value"] for row in lexer.significant(lexer.lex(source)["tokens"])]

    def test_comments_literals_and_pragmas_do_not_emit_identifiers(self):
        source = """PROGRAM P
// GhostCall()
(* Outer (* NestedType *) GhostGlobal.Value *)
{attribute 'GhostAttribute'}
VAR
    Actual : RealType;
END_VAR
Actual := RealCall('Ghost$'Call', \"GhostWide\");
END_PROGRAM
"""
        values = self.values(source)
        self.assertIn("Actual", values)
        self.assertIn("RealType", values)
        self.assertIn("RealCall", values)
        self.assertNotIn("GhostCall", values)
        self.assertNotIn("NestedType", values)
        self.assertNotIn("GhostGlobal", values)
        self.assertNotIn("GhostAttribute", values)
        self.assertNotIn("GhostWide", values)

    def test_nested_comment_preserves_following_source_position(self):
        result = lexer.lex("(* a\n(* b *)\n*)\nCall();")
        call = [row for row in result["tokens"] if row.get("value") == "Call"][0]
        self.assertEqual((call["line"], call["column"]), (4, 1))

    def test_unterminated_constructs_are_reported(self):
        for source, code in (
            ("(* missing", "unterminated_block_comment"),
            ("'missing", "unterminated_string"),
            ("{missing", "unterminated_pragma"),
        ):
            with self.subTest(source=source):
                result = lexer.lex(source)
                self.assertIn(code, [row["code"] for row in result["issues"]])

    def test_limit_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "token_limit_exceeded"):
            lexer.lex("A B C", max_tokens=2)

    def test_identifier_matching_is_case_insensitive_but_spelling_is_preserved(self):
        token = lexer.lex("Mixed_Case1")["tokens"][0]
        self.assertEqual(token["value"], "Mixed_Case1")
        self.assertEqual(token["normalized"], "MIXED_CASE1")

    def test_crlf_offsets_address_the_original_source(self):
        source = "First();\r\nCall();\rLast();"
        result = lexer.lex(source)
        by_name = {
            row["value"]: row
            for row in result["tokens"]
            if row.get("kind") == "identifier"
        }
        self.assertEqual(by_name["Call"]["offset"], source.index("Call"))
        self.assertEqual(by_name["Call"]["endOffset"], source.index("Call") + 4)
        self.assertEqual(
            (by_name["Call"]["line"], by_name["Call"]["column"]),
            (2, 1),
        )
        self.assertEqual(
            (by_name["Last"]["line"], by_name["Last"]["column"]),
            (3, 1),
        )

    def test_duration_limit_interrupts_lexing(self):
        with self.assertRaisesRegex(ValueError, "duration_limit_exceeded"):
            lexer.lex("A B C", deadline=0.0, clock=lambda: 1.0)


if __name__ == "__main__":
    unittest.main()
