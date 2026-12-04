"""Explicit external actions must not be inferred from registration or failure."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from adapters import codex_send, github_status, marketplace
from core import Store

class AdapterTests(unittest.TestCase):
    def test_failed_codex_queue_never_records_success(self):
        with tempfile.TemporaryDirectory() as directory:
            store=Store(Path(directory)/'test.sqlite3')
            with patch('adapters.run',side_effect=RuntimeError('offline')):
                with self.assertRaises(RuntimeError): codex_send(store,'selected-thread','User instruction')
            self.assertEqual(store.state()['events'],[])
            with patch('adapters.run',return_value='queued') as run:
                result=codex_send(store,'selected-thread','User instruction')
            self.assertTrue(result['queued'])
            self.assertFalse(result['execution_confirmed'])
            self.assertEqual(run.call_args.args[1],['queue','--thread','selected-thread','--message','User instruction'])
            self.assertEqual(store.state()['events'][0]['type'],'codex.queued')

    def test_invalid_repository_never_runs_a_command(self):
        with patch('adapters.run') as run:
            for repo in ['--help/repo','owner/repo/extra','owner/repo; echo secret']:
                with self.assertRaises(ValueError):github_status(repo)
            run.assert_not_called()

    def test_catalog_inspection_does_not_install_or_buy(self):
        with patch('adapters.run',return_value=json.dumps({'available':[]})) as run:
            result=marketplace()
        self.assertFalse(result['installed_by_this_call'])
        self.assertFalse(result['purchased_by_this_call'])
        self.assertEqual(run.call_args.args[1],['plugin','list','--available','--json'])

if __name__=='__main__':unittest.main()
