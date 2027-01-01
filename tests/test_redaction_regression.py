"""Fictional log examples for line wrapping and email punctuation."""
import json
import unittest

from microtools_free.logredact import MASK, redact


class RedactionRegressionTests(unittest.TestCase):
    def test_empty_assignment_preserves_following_record(self):
        for source in ("password=\nstatus=ready\n", "token = \r\n  state = settled\r\n"):
            with self.subTest(source=source):
                output, report = redact(source)
                self.assertEqual(output, source)
                self.assertEqual(report["redactions"], 0)

    def test_value_on_next_line_is_still_masked(self):
        for separator in ("\n", "\r\n  ", " \n\t", "\n\n  "):
            with self.subTest(separator=separator):
                source = "api_key=" + separator + "DEMO_VALUE\nstatus=ready\n"
                output, report = redact(source)
                self.assertEqual(output, source.replace("DEMO_VALUE", MASK))
                self.assertEqual(report["redactions"], 1)
                self.assertEqual(redact(output)[0], output)

    def test_wrapped_values_with_padding(self):
        for padding in ("=", "=="):
            with self.subTest(padding=padding):
                output, _ = redact("password=\nDEMO_VALUE" + padding + "\n")
                self.assertEqual(output, "password=\n" + MASK + "\n")

    def test_quote_delimited_wrapped_and_inline_values(self):
        source = "token=\n  'DEMO NOTES'\r\napi_key=\"DEMO WORDS\"\r\n"
        output, report = redact(source)
        self.assertEqual(output, f"token=\n  '{MASK}'\r\napi_key=\"{MASK}\"\r\n")
        self.assertEqual(report["redactions"], 2)

    def test_formatted_json_with_escaped_quotes(self):
        source = '{\n  "password":\n    "DEMO \\"WORDS\\"",\n  "state": "ready"\n}'
        output, _ = redact(source)
        self.assertEqual(json.loads(output), {"password": MASK, "state": "ready"})

    def test_empty_assignment_does_not_consume_next_recognised_key(self):
        source = "password=\nticket_pin=\n  DEMO_PIN\nstatus=ready\n"
        output, _ = redact(source, extra_keys=["ticket_pin"])
        self.assertEqual(output, source.replace("DEMO_PIN", MASK))

    def test_assignment_text_inside_wrapped_quotes_is_a_value(self):
        source = 'password=\n"status=ready"\n'
        self.assertEqual(redact(source)[0], f'password=\n"{MASK}"\n')

    def test_sentence_ending_full_stop_is_separate_from_email(self):
        source = "Contact demo@example.test. Then continue."
        self.assertEqual(redact(source)[0], source)
        self.assertEqual(redact(source, emails=True)[0], f"Contact {MASK}. Then continue.")
