import json
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread
import tempfile
import unittest
import urllib.error
import urllib.request

import app
from app import Studio, handler


class ServerTests(unittest.TestCase):
    def setUp(self):
        from examples.make_demo import picture
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'project'
        self.root.mkdir()
        picture(self.root / 'output.png', 11, True, (38, 116, 108))
        picture(self.root / 'reference.png', 0, False, (72, 94, 115))
        (self.root / 'project.json').write_text(json.dumps({'items': [
            dict(id='sample', batch='pilot', role='demo', title='Test', image='output.png',
                 references=[dict(image='reference.png', label='参考')])]}))
        (self.root / 'auto.json').write_text(json.dumps({'sample': {'pose': {
            'score': 4, 'method': 'test', 'provisional': True}}}))
        self.studio = Studio(self.root)
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), handler(self.studio))
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f'http://127.0.0.1:{self.server.server_port}'

    def call(self, path, method='GET', body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base + path, data=data, method=method)
        request.add_header('Content-Type', 'application/json')
        for key, value in (headers or {}).items():
            request.add_header(key, value)
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, response.headers, response.read()
        except urllib.error.HTTPError as error:
            return error.code, error.headers, error.read()

    def test_static_media_and_thumb_routes(self):
        status, headers, body = self.call('/media/sample/output')
        self.assertEqual(status, 200)
        self.assertEqual(headers.get('Content-Type'), 'image/png')
        self.assertEqual(headers.get('X-Content-Type-Options'), 'nosniff')
        self.assertGreater(len(body), 100)
        status, headers, body = self.call('/thumb/sample/output')
        self.assertEqual(status, 200)
        if app.Image is None:
            self.assertEqual(headers.get('Content-Type'), 'image/png')
        else:
            self.assertEqual(headers.get('Content-Type'), 'image/jpeg')
            self.assertTrue(body.startswith(b'\xff\xd8'))
        self.assertEqual(self.call('/') [0], 200)

    def test_toolbar_icon_sprite_contains_renderable_symbols(self):
        import xml.etree.ElementTree as ET
        status, headers, body = self.call('/icons.svg')
        self.assertEqual(status, 200)
        self.assertEqual(headers.get_content_type(), 'image/svg+xml')
        symbols = {node.get('id') for node in ET.fromstring(body).findall('{http://www.w3.org/2000/svg}symbol')}
        self.assertTrue({'layout-list', 'sliders-horizontal', 'zoom-in', 'rotate-ccw'} <= symbols)

    def test_unknown_api_routes_answer_json(self):
        status, headers, body = self.call('/api/nope')
        self.assertEqual(status, 404)
        self.assertIn('application/json', headers.get('Content-Type'))
        self.assertIn('error', json.loads(body))
        status, headers, body = self.call('/api/nope', 'POST', {})
        self.assertEqual(status, 404)
        self.assertIn('application/json', headers.get('Content-Type'))

    def test_rating_and_undo_roundtrip(self):
        status, _, body = self.call('/api/rating', 'POST', dict(item='sample', dimension='pose', score=3))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)['saved'])
        self.assertEqual(json.loads(self.call('/api/project')[2])['ratings']['sample']['pose']['score'], 3)
        status, _, body = self.call('/api/undo', 'POST', dict(item='sample', dimension='pose'))
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)['state'], 'pending')
        self.assertNotIn('sample', json.loads(self.call('/api/project')[2])['ratings'])

    def test_preference_and_rating_expose_composite_undo(self):
        def post(path, **payload):
            status, _, raw = self.call(f'/api/{path}', 'POST', dict(item='sample', **payload))
            return status, json.loads(raw)

        self.assertEqual(post('preference')[0], 400)
        status, preference = post('preference', level=1, autofill=True)
        self.assertEqual(status, 200)
        self.assertEqual(preference['rows']['pose']['reviewer'], '系统')
        self.assertFalse(preference['recheck'])
        status, rating = post('rating', dimension='pose', score=0, reviewer='Lin')
        self.assertEqual(status, 200)
        self.assertTrue(rating['saved'])
        self.assertEqual(rating['rows']['pose']['score'], 0)
        self.assertEqual(post('undo', undo_id=preference['undo_id'])[0], 409)
        self.assertEqual(post('undo', undo_id=rating['undo_id'])[0], 200)
        status, undone = post('undo', undo_id=preference['undo_id'])
        self.assertEqual(status, 200)
        self.assertTrue(all(row is None for row in undone['rows'].values()))
        status, cleared = post('preference', level=None)
        self.assertEqual(status, 200)
        self.assertIsNone(cleared['undo_id'])

    def test_host_and_origin_guard(self):
        status, _, _ = self.call('/api/project', headers={'Host': 'evil.example'})
        self.assertEqual(status, 403)
        status, _, _ = self.call('/api/rating', 'POST', dict(item='sample', dimension='pose', score=3),
                                 headers={'Origin': 'http://evil.example'})
        self.assertEqual(status, 403)
        status, _, body = self.call('/api/rating', 'POST', dict(item='sample', dimension='pose', score=3),
                                    headers={'Origin': self.base})
        self.assertIn(status, (200, 400))


if __name__ == '__main__':
    unittest.main()
