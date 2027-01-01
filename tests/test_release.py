"""Check user-facing results and the complete demo in an extracted folder."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from microtools_free.batchcontract import audit_batch
from microtools_free.common import read_json, read_text
from microtools_free.diffing import config_diff
from microtools_free.streamusage import audit_stream

ROOT = Path(__file__).resolve().parent.parent


class ReleaseChecks(unittest.TestCase):
    def test_batch_format_and_provider_errors_are_separate(self):
        result = audit_batch(read_text(ROOT / 'examples/batch-results.jsonl'), kind='result')
        self.assertEqual(result['format_result'], 'File format passed')
        self.assertEqual(result['provider_error_rows'], 1)
        self.assertFalse(audit_batch('{}')['valid'])

    def test_usage_summary_only_promises_equal_counts(self):
        capture = read_text(ROOT / 'examples/stream-complete.sse')
        counts = audit_stream(capture)['latest_observed_usage']
        usage = {'prompt_tokens': counts['prompt_tokens'], 'completion_tokens': counts['completion_tokens'],
                 'total_tokens': counts['total_tokens'], 'prompt_tokens_details': {'cached_tokens': 12},
                 'completion_tokens_details': {'reasoning_tokens': 2}}
        saved = {'id': 'different-record', 'usage': usage}
        result = audit_stream(capture, saved=saved, compare_saved=True)
        self.assertEqual(result['comparison']['summary'], 'Token counts match')
        self.assertIn('counts only', result['scope'])

    def test_hidden_array_slots_do_not_shift_remaining_indices(self):
        result = config_diff({}, {'group': ['before', 'omitted', 'after']}, ignore=['/group/1'])
        self.assertEqual(result['changes'][0]['after'], ['before', None, 'after'])

    def test_extracted_demo_and_sample_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / 'Micro Tools Free'
            for name in ('microtools_free', 'examples'):
                shutil.copytree(ROOT / name, folder / name, ignore=shutil.ignore_patterns('__pycache__'))
            for name in ('Open-Tools.cmd', 'Run-Demo.cmd'):
                shutil.copyfile(ROOT / name, folder / name)
            command = (['cmd.exe', '/d', '/c', 'Run-Demo.cmd'] if os.name == 'nt'
                       else [sys.executable, '-m', 'microtools_free.demo'])
            run = subprocess.run(command, cwd=folder, input=b'\r\n', stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, timeout=60)
            self.assertEqual(run.returncode, 0, run.stdout)
            [generated] = (folder / 'demo-output').iterdir()
            self.assertTrue(read_json(generated / 'demo-summary.json')['all_demo_checks_passed'])
            def outputs(directory):
                return {f.name: f.read_text(encoding='utf-8') for f in directory.iterdir() if f.is_file()}
            self.assertEqual(outputs(generated), outputs(ROOT / 'sample-output'))
