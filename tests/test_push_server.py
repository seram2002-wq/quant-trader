"""클라우드로 올리는 자료: 키·계정 DB·큰 연구 자료는 빠지고, 분봉은 평소엔 최근 것만

    python -m unittest tests.test_push_server
"""
import os
import shutil
import tarfile
import io
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tools import push_server


class Push(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)
        files = ['.env', 'data/auth/auth.db', 'data/team_store.json', 'data/marcap/x.parquet', 'data/artifact/daily.csv',
                 'data/paper_surge/trades.csv', 'data/minute/20261201/A.csv', 'data/minute/20261203/A.csv',
                 'data/gpt/20261203.jsonl', 'results/journal.md']
        for f in files:
            (self.root / f).parent.mkdir(parents=True, exist_ok=True)
            (self.root / f).write_text('x', encoding='utf-8')
        old = time.time() - 10 * 86400
        os.utime(self.root / 'data/minute/20261201/A.csv', (old, old))
        for p in (mock.patch.object(push_server, 'ROOT', self.root), mock.patch.object(push_server, 'DATA', self.root / 'data'),
                  mock.patch.object(push_server, 'books', return_value=['paper_surge', 'paper_gone'])):
            p.start()
            self.addCleanup(p.stop)

    def test_members(self):
        names = [n for _, n in push_server.members()]
        self.assertEqual(sorted(names), ['data/artifact/daily.csv', 'data/gpt/20261203.jsonl', 'data/minute/20261203/A.csv',
                                         'data/paper_surge/trades.csv', 'results/journal.md'])
        self.assertIn('data/minute/20261201/A.csv', [n for _, n in push_server.members(all_=True)])

    def test_archive_has_only_regular_files_under_data_and_results(self):
        with tarfile.open(fileobj=io.BytesIO(push_server.archive(push_server.members(True)))) as t:
            self.assertTrue(all(m.isfile() and m.name.split('/')[0] in ('data', 'results') for m in t.getmembers()))


if __name__ == '__main__':
    unittest.main()
