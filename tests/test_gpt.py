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


    def test_gemini_only_for_surge(self):
        tmp = Path(tempfile.mkdtemp())
        ok = mock.Mock(status_code=200)
        ok.json.return_value = {'candidates': [{'content': {'parts': [{'text': '{"enter": false}'}]}}],
                                'usageMetadata': {'promptTokenCount': 7}}
        env = {'GEMINI_API_KEY': 'g', 'OPENAI_API_KEY': ''}
        with mock.patch.dict('os.environ', env), mock.patch.object(gpt.requests, 'post', return_value=ok) as post:
            self.assertEqual(gpt.ask('s', 'u', {}, 'n', tag='surge', limit=1, log_dir=tmp), {'enter': False})
            self.assertIn('generativelanguage', post.call_args.args[0])
            self.assertEqual(post.call_args.kwargs['headers'], {'x-goog-api-key': 'g'})
            with self.assertRaisesRegex(gpt.GPTError, 'OPENAI_API_KEY'):             # 복기는 무료 Gemini로 보내지 않음
                gpt.ask('s', 'u', {}, 'n', tag='review', limit=1, log_dir=tmp)
        rec = json.loads(next(tmp.glob('*.jsonl')).read_text(encoding='utf-8'))
        self.assertEqual(rec['usage']['promptTokenCount'], 7)

    def test_retry_on_overload(self):
        tmp = Path(tempfile.mkdtemp())
        busy = mock.Mock(status_code=503, text='high demand')
        ok = mock.Mock(status_code=200)
        ok.json.return_value = {'choices': [{'message': {'content': '{"enter": true}'}}], 'usage': {}}
        with mock.patch.dict('os.environ', {'OPENAI_API_KEY': 'k'}), mock.patch.object(gpt.time, 'sleep') as sleep, \
                mock.patch.object(gpt.requests, 'post', side_effect=[busy, ok]) as post:
            self.assertEqual(gpt.ask('s', 'u', {}, 'n', tag='t', limit=1, log_dir=tmp), {'enter': True})
            self.assertEqual((post.call_count, sleep.call_count), (2, 1))
        with mock.patch.dict('os.environ', {'OPENAI_API_KEY': 'k'}), mock.patch.object(gpt.time, 'sleep'), \
                mock.patch.object(gpt.requests, 'post', return_value=busy) as post:
            with self.assertRaisesRegex(gpt.GPTError, 'HTTP 503'):
                gpt.ask('s', 'u', {}, 'n', tag='t2', limit=5, log_dir=tmp)
            self.assertEqual(post.call_count, 3)                          # 3번 묻고 포기
        self.assertEqual(gpt.calls_today('t2', log_dir=tmp), 1)          # 다시 묻기는 상한에 한 번만

    def test_timeout_is_logged(self):
        tmp = Path(tempfile.mkdtemp())
        slow = gpt.requests.exceptions.ReadTimeout('Read timed out. (read timeout=90)')
        with mock.patch.dict('os.environ', {'OPENAI_API_KEY': 'k'}), \
                mock.patch.object(gpt.requests, 'post', side_effect=slow) as post:
            with self.assertRaisesRegex(gpt.GPTError, '연결 오류: Read timed out'):
                gpt.ask('s', 'u', {}, 'n', tag='t', limit=5, log_dir=tmp)
            self.assertEqual(post.call_count, 1)                          # 시간 초과는 다시 묻지 않음
        rec = json.loads(next(tmp.glob('*.jsonl')).read_text(encoding='utf-8'))
        self.assertIn('Read timed out', rec['error'])

if __name__ == '__main__':
    unittest.main()
