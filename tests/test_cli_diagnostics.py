"""Command checks for recorded inputs. All data is fictional."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from microtools_free.cli import main


def lines(rows):
    """CRLF-delimited records without a final newline, as exported by some apps."""
    return "\r\n".join(json.dumps(row, ensure_ascii=False) for row in rows)


class RecordedFiles(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def run_tool(self, name, source, *args, saved=None):
        path = self.folder / ("body.sse" if name == "streamusageaudit" else "rows.jsonl")
        path.write_bytes(source.encode("utf-8"))
        argv = [name, str(path), *args]
        if saved is not None:
            record = self.folder / "saved.json"
            record.write_bytes(json.dumps(saved, ensure_ascii=True).encode("ascii"))
            argv += ["--saved", str(record)]
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(argv)
        if code == 2:
            self.assertTrue(err.getvalue().strip())
            return code, {}
        self.assertEqual(err.getvalue(), "")
        return code, json.loads(out.getvalue())


def counts():
    return {"prompt_tokens": 120, "completion_tokens": 12, "total_tokens": 132,
            "prompt_tokens_details": {"cached_tokens": 0},
            "completion_tokens_details": {"reasoning_tokens": 3}}


def capture(*, finish_second=True, include_usage=True, end=True):
    def event(choices, usage=None):
        chunk = {"id": "chatcmpl-fiction", "object": "chat.completion.chunk",
                 "created": 1800000000, "model": "sample-model",
                 "choices": choices, "usage": usage}
        return "data: " + json.dumps(chunk, ensure_ascii=False) + "\r\n\r\n"

    text = "\ufeff: keep-alive\r\n\r\n"
    text += event([{"index": i, "delta": {"content": "Example 測試"}, "finish_reason": None}
                   for i in (1, 0)])
    text += event([{"index": 0, "delta": {}, "finish_reason": "tool_calls"}])
    if finish_second:
        text += event([{"index": 1, "delta": {}, "finish_reason": "stop"}])
    if include_usage:
        text += event([], counts())
    return text + ("data: [DONE]\r\n\r\n" if end else "")


class StreamUsageAudit(RecordedFiles):
    def test_interleaved_choices_and_usage_only_final_chunk(self):
        code, report = self.run_tool("streamusageaudit", capture(), "--saved-is-usage",
                                     saved=counts())
        self.assertEqual(code, 0)
        self.assertEqual(report["comparison"]["status"], "matched")
        self.assertEqual(report["null_usage_events"], 3)
        self.assertEqual(report["valid_usage_snapshots"], 1)
        self.assertTrue(report["finish_markers_for_observed_choices"])
        self.assertNotIn("chatcmpl-fiction", json.dumps(report))
        self.assertNotIn("Example", json.dumps(report))

    def test_equal_counts_do_not_hide_unfinished_second_choice(self):
        code, report = self.run_tool("streamusageaudit", capture(finish_second=False),
                                     saved={"usage": counts()})
        self.assertEqual(code, 1)
        self.assertEqual(report["comparison"]["status"], "matched")
        self.assertFalse(report["finish_markers_for_observed_choices"])
        self.assertEqual(report["issues_by_code"], {"unfinished_choices": 1})

    def test_recording_stops_between_final_choice_and_usage(self):
        code, report = self.run_tool("streamusageaudit", capture(include_usage=False, end=False),
                                     saved={"usage": counts()})
        self.assertEqual(code, 1)
        self.assertIsNone(report["latest_observed_usage"])
        self.assertEqual(report["comparison"]["status"], "capture_usage_unknown")
        self.assertEqual(report["issues_by_code"], {"missing_done": 1, "missing_capture_usage": 1})

    def test_explicit_zero_and_missing_cached_tokens_are_different(self):
        saved = counts()
        del saved["prompt_tokens_details"]
        code, report = self.run_tool("streamusageaudit", capture(), saved={"usage": saved})
        self.assertEqual(code, 1)
        self.assertEqual(report["comparison"]["differences"],
                         [{"field": "cached_tokens", "captured": 0, "saved": None}])

    def test_invalid_unicode_in_saved_response_is_rejected(self):
        # An exported message clipped halfway through a UTF-16 character.
        saved = {"usage": counts(), "choices": [{"message": {"content": "test\ud83d"}}]}
        code, report = self.run_tool("streamusageaudit", capture(), saved=saved)
        self.assertIn(code, (1, 2), "An unpaired surrogate in the saved file passed as clean")


def attempt(op, number, start, receipt, headers=None, status=429):
    return {"operation_id": op, "attempt": number, "started_at": start,
            "response_at": receipt, "status_code": status, "response_headers": headers or {}}


class RetryLens(RecordedFiles):
    def test_reordered_cross_midnight_rows_with_two_timezones(self):
        rows = [
            attempt("client-a", 2, "2026-01-01T05:30:00.250+05:30", "2026-01-01T00:00:01Z",
                    status=200),
            attempt("client-b", 1, "2025-12-31T23:59:59Z", "2026-01-01T00:00:00Z"),
            attempt("client-a", 1, "2025-12-31T15:59:59-08:00", "2025-12-31T23:59:59.750Z",
                    {"Retry-After": "Thu, 01 Jan 2026 00:00:01 GMT", "retry-after-ms": "1250"}),
        ]
        code, report = self.run_tool("retrylens", lines(rows))
        self.assertEqual(code, 1)
        self.assertEqual(report["issues_by_code"], {"before_retry_hint": 1})
        transition = report["operations"][0]["transitions"][0]
        self.assertEqual((transition["previous_line"], transition["line"]), (3, 1))
        self.assertEqual(transition["wait_seconds"], 0.5)
        self.assertTrue(transition["before_standard_hint"] and transition["before_ms_hint"])
        self.assertEqual(report["peak_attempt_starts_in_window"], 2)

    def test_interrupted_group_does_not_invalidate_other_operations(self):
        rows = [
            attempt(op, i, f"2026-04-01T12:00:0{i}Z", f"2026-04-01T12:00:0{i}.25Z")
            for op, i in [("a", 1), ("b", 1), ("a", 2), ("b", 2), ("a", 3)]
        ]
        rows[-1]["response_at"] = None
        code, report = self.run_tool("retrylens", lines(rows))
        self.assertEqual(code, 1)
        self.assertEqual(report["compared_follow_ups"], 1)
        self.assertEqual([op["timing_comparable"] for op in report["operations"]], [False, True])
        self.assertEqual(report["operations"][1]["transitions"][0]["wait_seconds"], 0.75)

    def test_subsecond_window_excludes_starts_exactly_at_boundary(self):
        rows = []
        for i, us in enumerate((0, 99999, 100000, 199999)):
            stamp = f"2026-01-01T00:00:00.{us:06d}Z"
            rows.append(attempt(str(i), 1, stamp, stamp, status=200))
        code, report = self.run_tool("retrylens", lines(rows), "--burst-window", "0.1")
        self.assertEqual(code, 0)
        self.assertEqual(report["peak_attempt_starts_in_window"], 2)

    def test_offset_minutes_cannot_be_sixty(self):
        # RFC 3339 section 5.6 permits 00 through 59 minutes in numeric offsets.
        row = attempt("a", 1, "2026-01-01T06:00:00+05:60", "2026-01-01T06:00:01+05:60")
        code, report = self.run_tool("retrylens", lines([row]))
        self.assertEqual(code, 1, "Malformed +05:60 timestamp was accepted")
        self.assertIn("invalid_timestamp", report["issues_by_code"])
        self.assertEqual(report["valid_records"], 0)


class BatchContractCheck(RecordedFiles):
    def test_input_ids_are_exact_and_duplicate_survives_invalid_first_row(self):
        rows = [{"custom_id": key, "method": "POST", "url": "/v1/responses",
                 "body": {"model": "fictional", "input": "Example"}}
                for key in ("001", "1", "001", "a", "A")]
        rows[0]["method"] = "GET"
        code, report = self.run_tool("batchcontractcheck", "\ufeff" + lines(rows))
        self.assertEqual(code, 1)
        self.assertEqual((report["accepted_rows"], report["rejected_rows"]), (3, 2))
        self.assertEqual(report["issues_by_code"], {"invalid_method": 1, "duplicate_custom_id": 1})
        duplicate = next(r for r in report["issues"] if r["code"] == "duplicate_custom_id")
        self.assertEqual((duplicate["first_line"], duplicate["line"]), (1, 3))

    def test_mixed_error_types_are_counted_independently_of_format(self):
        rows = [
            {"id": "b", "custom_id": "request-2", "response": None,
             "error": {"code": "batch_expired", "message": "Synthetic issue"}},
            {"id": "a", "custom_id": "request-1", "error": None,
             "response": {"status_code": 429, "request_id": None,
                          "body": {"error": {"message": "Synthetic issue"}}}},
        ]
        code, report = self.run_tool("batchcontractcheck", lines(rows), "--kind", "error")
        self.assertEqual(code, 0)
        self.assertEqual(report["accepted_rows"], 2)
        self.assertEqual((report["provider_error_rows"], report["http_error_rows"]), (1, 1))
        self.assertNotIn("Synthetic issue", json.dumps(report))

    def test_incomplete_response_body_is_outside_the_envelope_check(self):
        # Illustrates why a passing envelope check cannot establish job success.
        row = {"id": "batch-row", "custom_id": "case-A", "error": None,
               "response": {"status_code": 200, "request_id": "req-A",
                            "body": {"status": "incomplete", "output": []}}}
        code, report = self.run_tool("batchcontractcheck", lines([row]), "--kind", "result")
        self.assertEqual(code, 0)
        self.assertTrue(report["valid"])
        self.assertEqual((report["provider_error_rows"], report["http_error_rows"]), (0, 0))

    def test_issue_cap_preserves_rejected_physical_row_counts(self):
        good = {"custom_id": "good", "url": "/v1/responses", "method": "POST", "body": {}}
        source = lines([good, {}, good]) + "\r\n\r\n" + json.dumps(dict(good, custom_id="last"))
        code, report = self.run_tool("batchcontractcheck", source, "--max-issues", "1")
        self.assertEqual(code, 1)
        self.assertEqual((report["physical_lines"], report["parsed_object_rows"]), (5, 4))
        self.assertEqual((report["accepted_rows"], report["rejected_rows"]), (2, 3))
        self.assertTrue(report["issue_details_truncated"])
        self.assertEqual(len(report["issues"]), 1)
        self.assertEqual(report["issues_by_code"]["duplicate_custom_id"], 1)
        self.assertEqual(report["issues_by_code"]["blank_line"], 1)


if __name__ == "__main__":
    unittest.main()
