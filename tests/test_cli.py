from pathlib import Path
import json
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]


class TestCLIIntegration(unittest.TestCase):
    def invoke(self, mode, payload):
        return subprocess.run([sys.executable,'-B','-m','kernel_rollout',mode], input=payload, text=True,
                              check=True, capture_output=True, cwd=ROOT)

    def test_run_and_verify_can_be_connected_via_public_wire_format(self):
        wire = (ROOT/'fixtures'/'ordinary.jsonl').read_text()
        playback = self.invoke('run', wire)
        self.assertEqual(playback.stderr, '')
        completed = [json.loads(line) for line in playback.stdout.splitlines()]
        self.assertEqual([line['events'][-1]['state'] for line in completed], ['committed','canceled'])
        original = [json.loads(line) for line in wire.splitlines()]
        checks = [json.dumps({'manifest': record['manifest'], 'events': receipt['events']})
                  for record, receipt in zip(original, completed, strict=True)]
        verified = self.invoke('verify', '\n'.join(checks)+'\n')
        self.assertTrue(all(json.loads(line)['valid'] for line in verified.stdout.splitlines()))

    def test_inspection_accepts_published_snapshot_fixture(self):
        snapshot = self.invoke('inspect', (ROOT/'fixtures'/'snapshot.jsonl').read_text())
        result = json.loads(snapshot.stdout)
        self.assertEqual(result['installed'], ['k00','k02'])
        self.assertEqual(result['rows'][0]['value'], 100)

    def test_unknown_mode_errors_before_accepting_input(self):
        result = subprocess.run([sys.executable,'-B','-m','kernel_rollout','typo'], input='{}\n',
                                text=True, capture_output=True, cwd=ROOT)
        self.assertEqual(result.returncode, 2)
        self.assertIn('invalid choice', result.stderr)
