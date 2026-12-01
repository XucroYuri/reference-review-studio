#!/usr/bin/env python3
"""Serve the real review desk and a component state gallery with disposable fixtures."""

import argparse
from hashlib import sha256
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import sys
from urllib.parse import urlsplit

from build_design import SAMPLES


DESIGN = Path(__file__).resolve().parent
sys.path.insert(0, str(DESIGN.parent))
from albums import Albums  # noqa: E402
from app import Studio, handler  # noqa: E402


ALBUM = '室外光线'
ALBUM_FILES = [
    ('01-庭院.jpg', [90, 72, 376], ''),
    ('02-石阶.jpg', [85, 66, 376], ''),
    ('03-门廊.jpg', [97, 55, 376], 'blur'),
]
STATIC = {f'/design/{name}': name for name in (
    'preview.css', 'preview.js', 'review-desk.penpot', 'wireframes.svg',
)}
STATIC['/design'] = STATIC['/design/'] = 'preview.html'


class DemoAlbums(Albums):
    """Use known fixture bounds in place of the optional album face detector."""

    def scan(self, job, library, root, **options):
        if root != self.roots[0]:
            raise ValueError('请在演示中扫描整个合成图库。')
        self.seed(library)
        self.progress(job, 'ready', len(ALBUM_FILES), len(ALBUM_FILES))

    def seed(self, library):
        gallery = self.roots[0]
        with self.connect() as db:
            db.execute('INSERT OR IGNORE INTO libraries (id,path,name) VALUES (?,?,?)',
                       (library, str(gallery), '合成肖像'))
            for name, crop, reason in ALBUM_FILES:
                relative = f'{ALBUM}/{name}'
                stat = (gallery / relative).stat()
                db.execute('''INSERT OR IGNORE INTO photos
                    (library,relative,album,modified,size,token,indexed,width,height,box,reason,sharpness)
                    VALUES (?,?,?,?,?,?,1,540,810,?,?,80)''',
                           (library, relative, ALBUM, stat.st_mtime_ns, stat.st_size, 'design', json.dumps(crop), reason))


def fixtures(project):
    gallery = project / '合成图库'
    album = gallery / ALBUM
    album.mkdir(parents=True)
    items = []
    for index, (title, asset) in enumerate(SAMPLES):
        filename = f'{asset}.jpg'
        shutil.copyfile(DESIGN / 'assets' / filename, project / filename)
        shutil.copyfile(project / filename, album / ALBUM_FILES[index][0])
        items.append(dict(id=f'design:{index + 1:02}', title=title, image=filename,
                          batch=ALBUM, role='虚构角色',
                          references=[dict(image='portrait-2.jpg', label='门廊参考图')],
                          prompt=f'在自然光下拍摄虚构角色。构图：{title}。'))
    (project / 'project.json').write_text(json.dumps(dict(title='合成肖像演示', items=items), ensure_ascii=False),
                                          encoding='utf-8')
    auto = {'design:01': {'wardrobe': {'score': 4, 'method': '合成演示', 'provisional': True}}}
    (project / 'auto.json').write_text(json.dumps(auto, ensure_ascii=False), encoding='utf-8')
    fixture_model = project / 'preview-fixture.txt'
    fixture_model.write_text('Crop coordinates are seeded from fixtures.\n', encoding='utf-8')
    albums = DemoAlbums(project, [gallery], fixture_model)
    albums.seed(sha256(str(gallery).encode()).hexdigest()[:24])
    return Studio(project), albums


def preview_handler(studio, albums):
    class PreviewHandler(handler(studio, albums)):
        def send_header(self, name, value):
            if name == 'Content-Security-Policy':
                # Allow the two loopback Storybook origins for the isolated fixture server.
                value = value.replace("frame-ancestors 'none'", "frame-ancestors 'self' http://127.0.0.1:6006 http://localhost:6006")
            super().send_header(name, value)

        def do_GET(self):
            path = STATIC.get(urlsplit(self.path).path)
            if path:
                if self.allowed():
                    self.file(DESIGN / path, cache='no-store')
            else:
                super().do_GET()

        def do_POST(self):
            if urlsplit(self.path).path != '/design/reset':
                return super().do_POST()
            if not self.allowed():
                return
            if self.headers.get('Origin') != f'http://{self.headers["Host"]}':
                self.send_error(403)
                return
            conn = studio.connect()
            try:
                with conn:
                    conn.execute('DELETE FROM ratings')
                    conn.execute('DELETE FROM changes')
                    conn.execute('DELETE FROM review_requests')
            finally:
                conn.close()
            with albums.connect() as conn:
                conn.execute("UPDATE photos SET override_box=NULL, visibility='auto', crop_pick=0, full_pick=0, note=''")
            self.send_json({'reset': True})

    return PreviewHandler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8769)
    args = parser.parse_args()
    try:
        import PIL  # noqa: F401
    except ImportError:
        parser.exit(1, 'Install the isolated preview dependency from design/requirements.txt.\n')
    with TemporaryDirectory(prefix='review-desk-design-') as name:
        studio, albums = fixtures(Path(name))
        with ThreadingHTTPServer(('127.0.0.1', args.port), preview_handler(studio, albums)) as server:
            print(f'Open http://127.0.0.1:{server.server_port}/design/', flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass


if __name__ == '__main__':
    main()
