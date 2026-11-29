"""GPT 호출 상한과 기록 (실제로 부르지 않음)

    python -m unittest tests.test_gpt
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from trader import gpt


class Ask(unittest.TestCase):
    def test_limit_and_log(self):
        tmp = Path(tempfile.mkdtemp())
        ok = mock.Mock(status_code=200)
        ok.json.return_value = {'choices': [{'message': {'content': json.dumps({'enter': True})}}],
                                'usage': {'prompt_tokens': 10, 'completion_tokens': 5}}
        with mock.patch.dict('os.environ', {'OPENAI_API_KEY': 'k'}), \
                mock.patch.object(gpt.requests, 'post', return_value=ok) as post:
            self.assertEqual(gpt.ask('s', 'u', {}, 'n', tag='t', limit=1, log_dir=tmp), {'enter': True})
            with self.assertRaisesRegex(gpt.GPTError, '상한'):
                gpt.ask('s', 'u', {}, 'n', tag='t', limit=1, log_dir=tmp)
            self.assertEqual(post.call_count, 1)                          # 상한이면 부르지 않음
        rec = json.loads(next(tmp.glob('*.jsonl')).read_text(encoding='utf-8'))
        self.assertEqual((rec['tag'], rec['usage']['prompt_tokens']), ('t', 10))
        self.assertNotIn('k', json.dumps(rec['extra']))


if __name__ == '__main__':
    unittest.main()
