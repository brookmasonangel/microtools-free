"""Redaction command checks using fictional inputs."""
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from microtools_free.cli import main


class LogRedact(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.source = self.root / "example.log"

    def call(self, text, *opts, status=0):
        data = text.encode("utf-8")
        self.source.write_bytes(data)
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["logredact", str(self.source), *map(str, opts)])
        self.assertEqual(code, status, err.getvalue())
        if not status:
            self.assertEqual(err.getvalue(), "")
        self.assertEqual(self.source.read_bytes(), data)
        return out.getvalue(), err.getvalue()

    def test_unicode_copy_summary_and_preservation(self):
        output, report = self.root / "redacted.txt", self.root / "stats.json"
        text = '完成 ✅\r\n{"password":"DEMO ONLY","status":"ready"}\r\n'
        stdout, _ = self.call(text, "--output", output, "--report", report)
        self.assertEqual(output.read_bytes(), text.replace('DEMO ONLY','[REDACTED]').encode())
        self.assertNotIn("DEMO ONLY", stdout)
        self.assertNotIn("ready", stdout)
        self.assertEqual(json.loads(report.read_bytes()), json.loads(stdout))
        self.assertEqual(json.loads(stdout)["redactions"], 1)

    def test_literal_metacharacters_and_repeated_values(self):
        path = self.root / "fake.txt"
        path.write_bytes(b'DEMO.+[one]\r\nDEMO.+[one]\r\n')
        out, _ = self.call("DEMO.+[one] DEMO1 DEMO.+[one]", "--preview", "--secrets-file", path)
        self.assertEqual(out, "[REDACTED] DEMO1 [REDACTED]\n")

    def test_structured_header_and_custom_field(self):
        out, _ = self.call('{"Authorization":"Bearer FAKE_ONLY","ticket_pin":"blue sky","id":12}', "--preview", "--key", "ticket_pin")
        self.assertEqual(json.loads(out), {"Authorization": "Bearer [REDACTED]", "ticket_pin":"[REDACTED]", "id":12})

    def test_no_log_on_stdout_when_no_matches(self):
        out, _ = self.call("fictional address 12 Example Street")
        self.assertNotIn("Example Street", out)
        self.assertFalse(json.loads(out)["changed"])

    def test_duplicate_output_does_not_truncate_existing_report(self):
        path = self.root / "existing.txt"
        path.write_bytes(b"original")
        cleaned = self.root / "cleaned.txt"
        self.call("token=DEMO", "--output", cleaned, "--report", path, status=2)
        self.assertEqual(path.read_bytes(), b"original")
        self.assertFalse(cleaned.exists())

    def test_opt_in_email_in_list(self):
        source = "To demo@example.test, copy other@example.test\n"
        self.assertEqual(self.call(source, "--preview")[0], source)
        self.assertEqual(self.call(source, "--preview", "--emails")[0], "To [REDACTED], copy [REDACTED]\n")

    def test_email_at_sentence_end(self):
        out, _ = self.call("Contact demo@example.test.\n", "--preview", "--emails")
        self.assertEqual(out, "Contact [REDACTED].\n")

    def test_empty_field_preserves_next_log_line(self):
        out, _ = self.call("password=\nstatus=ready\n", "--preview")
        self.assertIn("status=ready\n", out)


if __name__ == '__main__':
    unittest.main()
