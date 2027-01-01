"""File comparison and JSONL command regression checks using fictional inputs."""
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from microtools_free.cli import main


class CliCheck(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def save(self, name, data):
        path = self.root / name
        path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
        return path

    def cli(self, *args):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main([str(arg) for arg in args])
        return code, out.getvalue(), err.getvalue()

    def report(self, expected, *args):
        code, out, err = self.cli(*args)
        self.assertEqual(err, "")
        self.assertEqual(code, expected, out[:350])
        return json.loads(out)

    def pair(self, left, right):
        return self.save("before", left), self.save("after", right)


class PromptTests(CliCheck):
    def test_unicode_and_changed_number_in_text_mode(self):
        files = self.pair("退款期限 30 天\n", "退款期限 14 天\n")
        code, diff, err = self.cli("promptdiff", *files, "--format", "text")
        self.assertEqual((code, err), (1, ""))
        self.assertIn("-退款期限 30 天\n+退款期限 14 天\n", diff)

    def test_line_ending_change_and_optional_normalisation(self):
        files = self.pair("One\r\nTwo\r\n", "One\nTwo\n")
        report = self.report(1, "promptdiff", *files)
        self.assertTrue(report["changed"])
        self.assertNotIn("No newline at end", report["diff"])
        self.assertFalse(self.report(0, "promptdiff", *files, "--ignore-whitespace")["changed"])

    def test_normalisation_keeps_hashes_of_original_text(self):
        left, right = "  Check\t stock\n", "Check stock"
        report = self.report(0, "promptdiff", *self.pair(left, right), "--ignore-whitespace")
        for key, text in [("before", left), ("after", right)]:
            self.assertEqual(report[key + "_text_sha256"], sha256(text.encode()).hexdigest())
        self.assertEqual(report["diff"], "")

    def test_an_actual_missing_final_newline_is_marked_once(self):
        report = self.report(1, "promptdiff", *self.pair("Done\n", "Done"))
        self.assertEqual(report["diff"].count("No newline at end of file"), 1)

    def test_internal_unicode_separator_is_not_a_missing_final_newline(self):
        files = self.pair("Intro\u2028Review\n", "Intro\u2028Decline\n")
        report = self.report(1, "promptdiff", *files)
        self.assertNotIn("No newline at end of file", report["diff"])

    def test_normalisation_still_distinguishes_word_order(self):
        report = self.report(1, "promptdiff", *self.pair("Approve now", "Now approve"), "--ignore-whitespace")
        self.assertTrue(report["changed"])

    def test_optional_bom_is_ignored_and_empty_files_are_equal(self):
        report = self.report(0, "promptdiff", *self.pair("\ufeff", ""))
        self.assertEqual(report["before_characters"], 0)
        self.assertEqual(report["before_lines"], 0)

    def test_oversize_file_is_reported_without_a_partial_output(self):
        left, right = self.pair("", "Text")
        with left.open("wb") as handle:
            handle.truncate(20 * 1024 * 1024 + 1)
        dest = self.root / "report.txt"
        code, _, err = self.cli("promptdiff", left, right, "--output", dest)
        self.assertEqual(code, 2)
        self.assertIn("20", err)
        self.assertFalse(dest.exists())


class ConfigTests(CliCheck):
    def test_numeric_spelling_and_object_order_are_immaterial(self):
        files = self.pair('{"n":1,"k":[0.25]}', '{"k":[25e-2],"n":1.0}')
        self.assertEqual(self.report(0, "configdiff", *files)["changes"], [])

    def test_boolean_and_number_remain_distinct_in_arrays(self):
        files = self.pair('{"a":[true,0]}', '{"a":[1,false]}')
        changes = self.report(1, "configdiff", *files)["changes"]
        self.assertEqual([row["path"] for row in changes], ["/a/0", "/a/1"])

    def test_large_integer_identifiers_remain_distinct(self):
        files = self.pair('{"id":9007199254740992}', '{"id":9007199254740993}')
        changes = self.report(1, "configdiff", *files)["changes"]
        self.assertEqual(changes[0]["after"], 9007199254740993)

    def test_distinct_decimal_values_do_not_silently_compare_equal(self):
        files = self.pair('{"threshold":0.1}', '{"threshold":0.10000000000000001}')
        code, out, err = self.cli("configdiff", *files)
        self.assertIn(code, (1, 2), out + err)
        if code == 1:
            self.assertTrue(json.loads(out)["changed"])
        else:
            self.assertTrue(err.strip())

    def test_escaped_paths_and_multiple_ignored_fields(self):
        files = self.pair('{"a/b":{"t~s":1},"history":[1,2]}',
                          '{"a/b":{"t~s":2},"history":[2,3]}')
        report = self.report(1, "configdiff", *files, "--ignore", "/a~1b/t~0s", "--ignore", "/history/0")
        self.assertEqual([row["path"] for row in report["changes"]], ["/history/1"])

    def test_ignored_value_is_absent_when_parent_is_added_removed_or_replaced(self):
        record = '{"metadata":{"updated":"DATE_TO_OMIT","owner":"TEAM_TO_KEEP"}}'
        seen = []
        for action, left, right in [("add", "{}", record), ("remove", record, "{}"),
                                    ("replace", '{"metadata":null}', record)]:
            report = self.report(1, "configdiff", *self.pair(left, right), "--ignore", "/metadata/updated")
            serialised = json.dumps(report["changes"])
            self.assertIn("TEAM_TO_KEEP", serialised)
            if "DATE_TO_OMIT" in serialised:
                seen.append(action)
        self.assertEqual(seen, [], "An ignored descendant appeared in the report")

    def test_duplicate_keys_overflow_and_bad_pointers_are_rejected(self):
        for left, pointer in [('{"n":1,"n":2}', "/a"), ('{"n":1e400}', "/a"), ("{}", "/bad~3")]:
            with self.subTest(left=left, pointer=pointer):
                code, _, err = self.cli("configdiff", *self.pair(left, "{}"), "--ignore", pointer)
                self.assertEqual(code, 2)
                self.assertTrue(err.strip())

    def test_more_than_a_thousand_changes_not_silently_truncated(self):
        files = self.pair("[]", json.dumps(list(range(1201))))
        report = self.report(1, "configdiff", *files)
        self.assertEqual(len(report["changes"]), 1201)
        self.assertEqual(report["changes"][-1]["path"], "/1200")


class DoctorTests(CliCheck):
    def test_earlier_rejected_record_still_reserves_id(self):
        src = self.save("in.jsonl", '{"id":"first"}\n{"id":"first","q":"valid"}\n{"id":"second","q":null}\n')
        dest = self.root / "out.jsonl"
        report = self.report(1, "jsonldoctor", src, "--require", "q", "--write-valid", dest, "--drop-invalid")
        self.assertEqual(report["issues_by_code"], {"missing_field": 1, "duplicate_id": 1})
        self.assertEqual(report["issues"][1]["first_line"], 1)
        self.assertEqual(dest.read_bytes(), b'{"id":"second","q":null}\n')

    def test_full_totals_survive_tight_issue_limit(self):
        src = self.save("in.jsonl", '{"id":"a"}\n\nnot-json\n[]\n{"id":"a"}\n{}\n')
        report = self.report(1, "jsonldoctor", src, "--require", "id", "--max-issues", "2")
        self.assertEqual((report["physical_lines"], report["accepted_rows"], report["rejected_rows"]), (6, 1, 5))
        self.assertEqual(report["total_issues"], 5)
        self.assertEqual([issue["line"] for issue in report["issues"]], [2, 3])
        self.assertTrue(report["issue_details_truncated"])
        self.assertEqual(report["issues_by_code"]["duplicate_id"], 1)

    def test_default_and_maximum_issue_limits(self):
        src = self.save("in.jsonl", "\n" * 2001)
        for limit, flags in [(200, []), (2000, ["--max-issues", "2000"])]:
            report = self.report(1, "jsonldoctor", src, *flags)
            self.assertEqual(len(report["issues"]), limit)
            self.assertEqual(report["total_issues"], 2001)
        self.assertEqual(self.cli("jsonldoctor", src, "--max-issues", "2001")[0], 2)

    def test_physical_line_boundary(self):
        src = self.save("in.jsonl", "\n" * 100000)
        report = self.report(1, "jsonldoctor", src, "--max-issues", "1")
        self.assertEqual(report["physical_lines"], 100000)
        self.assertEqual(report["total_issues"], 100000)
        src = self.save("in.jsonl", "\n" * 100001)
        self.assertEqual(self.cli("jsonldoctor", src)[0], 2)

    def test_copy_preserves_precision_and_line_separator_inside_data(self):
        row = '{ "id":"a", "x":0.10000000000000001, "q":"x\u2028y" }'
        raw = ("\ufeff" + row + "\r\n" + '{"id":"b"}').encode()
        src, dest = self.save("in.jsonl", raw), self.root / "out.jsonl"
        report = self.report(0, "jsonldoctor", src, "--write-valid", dest)
        self.assertEqual(report["physical_lines"], 2)
        self.assertEqual(dest.read_bytes(), (row + '\n{"id":"b"}\n').encode())
        self.assertEqual(src.read_bytes(), raw)

    def test_custom_identifier_no_values_in_report(self):
        src = self.save("in.jsonl", '{"job":"SYNTHETIC-ID","text":"SYNTHETIC-TEXT"}\n{"job":"SYNTHETIC-ID"}\n')
        report = self.report(1, "jsonldoctor", src, "--id-field", "job")
        self.assertEqual(report["issues_by_code"], {"duplicate_id": 1})
        self.assertNotIn("SYNTHETIC", json.dumps(report))
        self.assertEqual(self.report(0, "jsonldoctor", src, "--no-id-check")["accepted_rows"], 2)

    def test_duplicate_keys_and_nonfinite_numbers_rejected_before_copy(self):
        bad = '{"id":"a","id":"b"}\n{"value":NaN}\n{"value":1e400}\n'
        src, dest = self.save("in.jsonl", bad), self.root / "out.jsonl"
        report = self.report(1, "jsonldoctor", src)
        self.assertEqual(report["issues_by_code"], {"invalid_json": 3})
        self.assertEqual(self.cli("jsonldoctor", src, "--write-valid", dest)[0], 2)
        self.assertFalse(dest.exists())

    def test_existing_destination_remains_unchanged(self):
        src, dest = self.save("in.jsonl", "{}\n"), self.save("out.jsonl", "preserve me")
        self.assertEqual(self.cli("jsonldoctor", src, "--write-valid", dest)[0], 2)
        self.assertEqual(dest.read_bytes(), b"preserve me")
