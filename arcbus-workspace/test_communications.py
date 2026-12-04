from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import unittest
from communications import Communications
from core import Conflict, Store
from mcp_server import call


class CommunicationsTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'chat.sqlite3'
        self.chat=Communications(self.path)

    def test_concurrent_retry_and_restart(self):
        def send(_): return self.chat.send('general','Arko','hello','same-id')['seq']
        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(len(set(pool.map(send,range(16)))),1)
        reopened=Communications(self.path)
        self.assertEqual(len(reopened.read()['messages']),1)
        with self.assertRaises(Conflict): reopened.send('general','Arko','changed','same-id')

    def test_channels_and_cursor(self):
        first=self.chat.send('general','Arko','first','a')
        self.chat.send('operations','Codex','status','b')
        second=self.chat.send('general','Arc','second','c')
        page=self.chat.read('general',first['seq'])
        self.assertEqual([r['body'] for r in page['messages']],['second'])
        self.assertEqual(page['cursor'],second['seq'])
        self.assertEqual(self.chat.read('general',second['seq'])['messages'],[])

    def test_validation(self):
        with self.assertRaises(ValueError): self.chat.read('../x')
        with self.assertRaises(ValueError): self.chat.read(after=-1)
        with self.assertRaises(ValueError): self.chat.send('general','','hello','id')

    def test_mcp_adapter(self):
        store=Store(Path(self.temp.name)/'workspace.sqlite3')
        call(store,'arc_comms_send',{'channel':'engineering','sender':'test agent',
             'text':'explicit handoff','request_id':'mcp-test'})
        result=call(store,'arc_comms_read',{'channel':'engineering'})['structuredContent']
        self.assertEqual(result['messages'][0]['body'],'explicit handoff')
