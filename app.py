"""Local-first review server. Run with Python 3.10 or newer."""
import argparse
from contextlib import closing
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
import json
import mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
import shutil
import sqlite3
from urllib.parse import parse_qs, unquote, urlsplit

from albums import Albums

try:
    from PIL import Image
except ImportError:  # The review server stays standard-library only when Pillow is absent.
    Image = None

WEB = Path(__file__).resolve().parent / 'web'
SCALE = ['完全不符', '仅少量特征相符', '部分相符，偏差明显', '大致符合，仍有可见偏差', '高度符合，只有轻微偏差', '按现有证据完全符合']
DIMENSIONS = {
    'face': ('面部特征', '脸型、眉眼、鼻唇和下颌，相比同角度身份参考。'),
    'upper_body': ('胸肩与上身比例', '以可见的整体轮廓、肩宽和上身比例为准。'),
    'waist_hips': ('腰腹与胯部比例', '比较腰线、躯干长度和胯部轮廓。'),
    'legs': ('腿部比例', '比较腿长、线条和与躯干的比例。'),
    'pose': ('姿势与动作', '四肢关系、支撑点、手势及朝向。'),
    'expression': ('表情与视线', '眉眼、嘴形、目光和情绪张力。'),
    'wardrobe': ('服装与配饰', '衣型、主色、指定配饰或配饰限制。'),
    'framing': ('视图与取景', '机位、朝向、景别、头脚和规定边界。'),
    'scene': ('场景与光线', '场景线索、道具、背景及照明。'),
    'artifacts': ('技术瑕疵', '手指数量与关节结构、肢体连接、文字乱码、脏点、拼接或重复主体。无可见瑕疵为 5 星。'),
    'prompt': ('提示词整体一致性', '可见画面是否满足整体要求，综合考虑关键指令。'),
}
BODY = {'upper_body', 'waist_hips', 'legs'}
LIKENESS = 'likeness'
AESTHETIC = 'aesthetic'
PREFERENCE = 'preference'
PREFERENCE_LEVELS = {1: '很像 · 喜欢', 2: '有些像 · 不喜欢', 3: '有点儿像 · 可选', 4: '不够像 · 不喜欢', 5: '完全不像 · 很不喜欢'}
AESTHETIC_REASONS = ('显老', '表情改变', '皱纹/肤质', '妆造/风格', '其他', '')
ID = re.compile(r'[\w.:-]{1,180}', re.UNICODE)


class Studio:
    def __init__(self, project, recheck_rate=0.0, recheck_seed='recheck-v1'):
        self.project = project.resolve()
        self.recheck_rate = max(0.0, min(1.0, float(recheck_rate)))
        self.recheck_seed = str(recheck_seed)
        data = json.loads((self.project / 'project.json').read_text(encoding='utf-8'))
        self.title = data.get('title', '角色生成评审台')
        self.roots = [self.project] + [(self.project / p).resolve() for p in data.get('asset_roots', [])]
        self.items = {}
        for item in data['items']:
            item_id = item['id']
            if not ID.fullmatch(item_id) or item_id in self.items:
                raise ValueError(f'Invalid or duplicate item id {item_id!r}')
            for p in [item['image'], *(r['image'] for r in item.get('references', []))]:
                self.asset(p)
            self.items[item_id] = item
        self.db = self.project / 'reviews.sqlite3'
        with closing(self.connect()) as conn:
            conn.executescript('''
                CREATE TABLE IF NOT EXISTS ratings (
                    item TEXT, dimension TEXT, score INTEGER, note TEXT NOT NULL, state TEXT NOT NULL,
                    updated TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (item, dimension));
                CREATE TABLE IF NOT EXISTS changes (
                    id INTEGER PRIMARY KEY, item TEXT, dimension TEXT, score INTEGER, note TEXT,
                    state TEXT, previous_score INTEGER, previous_note TEXT, previous_state TEXT, automatic TEXT,
                    updated TEXT DEFAULT CURRENT_TIMESTAMP);
            ''')
            for table in ('ratings', 'changes'):
                columns = {row[1] for row in conn.execute(f'PRAGMA table_info({table})')}
                if 'reviewer' not in columns:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN reviewer TEXT NOT NULL DEFAULT ''")
            columns = {row[1] for row in conn.execute('PRAGMA table_info(changes)')}
            if 'recheck' not in columns:
                conn.execute('ALTER TABLE changes ADD COLUMN recheck INTEGER NOT NULL DEFAULT 0')

    def connect(self):
        conn = sqlite3.connect(self.db, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def asset(self, value):
        path = (self.project / value).resolve()
        if not any(path.is_relative_to(root) for root in self.roots):
            raise ValueError('Image path is outside configured roots')
        if path.suffix.lower() not in {'.jpg', '.jpeg', '.png', '.webp', '.avif'}:
            raise ValueError('Unsupported image type')
        return path

    def automatic(self):
        path = self.project / 'auto.json'
        return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}

    def rating_rows(self, known=True):
        result = {}
        with closing(self.connect()) as conn:
            for row in conn.execute('SELECT * FROM ratings ORDER BY item, dimension'):
                if known and row['item'] not in self.items:
                    continue
                result.setdefault(row['item'], {})[row['dimension']] = dict(row)
        return result

    def ratings(self):
        return self.rating_rows()

    def feedback(self, payload, pending_only=False, require_approval=False):
        item, dim = payload['item'], payload['dimension']
        score, note = payload.get('score'), payload.get('note', '')
        if item not in self.items or (dim not in DIMENSIONS and dim not in (LIKENESS, AESTHETIC, PREFERENCE)):
            raise ValueError('Unknown item or dimension')
        if dim == LIKENESS:
            if score is not None and (type(score) is not int or score not in (0, 1)):
                raise ValueError('Likeness must be yes, no or pending')
        elif dim == AESTHETIC:
            if score is not None and (type(score) is not int or score not in (0, 1)):
                raise ValueError('Aesthetic must be disliked, acceptable or pending')
        elif dim == PREFERENCE:
            if type(score) is not int or score not in (1, 2, 3, 4, 5):
                raise ValueError('Preference must be an integer from 1 to 5')
        elif score is not None and (type(score) is not int or not 0 <= score <= 5):
            raise ValueError('Rating must be null or an integer from 0 to 5')
        if not isinstance(note, str) or len(note) > 4000:
            raise ValueError('Note must be at most 4000 characters')
        reviewer = payload.get('reviewer', '')
        if not isinstance(reviewer, str) or len(reviewer) > 40:
            raise ValueError('Reviewer must be at most 40 characters')
        if payload.get('recheck') is not None and type(payload.get('recheck')) is not bool:
            raise ValueError('Recheck must be a boolean')
        state = payload.get('state', 'rated' if score is not None else 'pending')
        if state not in {'rated', 'pending', 'not_applicable'} or (state == 'rated') != (score is not None):
            raise ValueError('Inconsistent rating state')
        auto = self.automatic().get(item, {})
        evidence = auto.get(dim)
        if dim == LIKENESS:
            if state == 'not_applicable':
                raise ValueError('Likeness can only be yes, no or pending')
            evidence = payload.get('seen_automatic', auto)
            if not isinstance(evidence, dict):
                raise ValueError('Expected an automatic evidence snapshot')
        elif dim in (AESTHETIC, PREFERENCE):
            if state == 'not_applicable':
                raise ValueError('Preference cannot be not applicable')
            evidence = None
        elif 'seen_automatic' in payload and payload['seen_automatic'] != evidence:
            raise ValueError('自动评分已更新，请刷新页面后复核')
        with closing(self.connect()) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            if require_approval:
                likeness = conn.execute("SELECT score,state FROM ratings WHERE item=? AND dimension='likeness'",
                                        (item,)).fetchone()
                if not likeness or likeness['state'] != 'rated' or likeness['score'] != 1:
                    return False
            previous = conn.execute('SELECT score,note,state FROM ratings WHERE item=? AND dimension=?', (item, dim)).fetchone()
            if pending_only and previous and previous['state'] != 'pending':
                return False
            conn.execute('''INSERT INTO ratings(item,dimension,score,note,state,reviewer) VALUES(?,?,?,?,?,?)
                     ON CONFLICT(item,dimension) DO UPDATE SET score=excluded.score,note=excluded.note,
                     state=excluded.state,reviewer=excluded.reviewer,updated=CURRENT_TIMESTAMP''',
                         (item, dim, score, note, state, reviewer))
            conn.execute('''INSERT INTO changes(item,dimension,score,note,state,previous_score,previous_note,previous_state,automatic,reviewer,recheck)
                            VALUES(?,?,?,?,?,?,?,?,?,?,?)''',
                         (item, dim, score, note, state, *(tuple(previous) if previous else (None, None, None)),
                          json.dumps(evidence, ensure_ascii=False), reviewer,
                          1 if payload.get('recheck') is True else 0))
        return True

    def undo(self, payload):
        """Revert one dimension to the value recorded before its latest change."""
        item, dim = payload['item'], payload['dimension']
        if item not in self.items or (dim not in DIMENSIONS and dim not in (LIKENESS, AESTHETIC, PREFERENCE)):
            raise ValueError('Unknown item or dimension')
        reviewer = payload.get('reviewer', '')
        if not isinstance(reviewer, str) or len(reviewer) > 40:
            raise ValueError('Reviewer must be at most 40 characters')
        evidence = self.automatic().get(item, {}).get(dim)
        if dim == LIKENESS:
            evidence = payload.get('seen_automatic', self.automatic().get(item, {}))
            if not isinstance(evidence, dict):
                raise ValueError('Expected an automatic evidence snapshot')
        with closing(self.connect()) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            current = conn.execute('SELECT score,note,state,reviewer FROM ratings WHERE item=? AND dimension=?',
                                   (item, dim)).fetchone()
            recent = conn.execute('SELECT * FROM changes WHERE item=? AND dimension=? ORDER BY id DESC LIMIT 2',
                                  (item, dim)).fetchall()
            last = recent[0] if recent else None
            previous_change = recent[1] if len(recent) > 1 else None
            if not current or not last:
                raise ValueError('没有可撤销的记录')
            if last['previous_state'] is None and last['previous_score'] is None and last['previous_note'] is None:
                # The first decision on this dimension was undone: the row returns to unrecorded.
                conn.execute('DELETE FROM ratings WHERE item=? AND dimension=?', (item, dim))
                restored = dict(score=None, note='', state='pending')
            else:
                restored_reviewer = (previous_change['reviewer'] if previous_change is not None else None) \
                    or (current['reviewer'] or reviewer)
                restored = dict(score=last['previous_score'], note=last['previous_note'] or '',
                                state=last['previous_state'] or 'pending', reviewer=restored_reviewer)
                conn.execute('''UPDATE ratings SET score=?,note=?,state=?,reviewer=?,updated=CURRENT_TIMESTAMP
                                WHERE item=? AND dimension=?''', (restored['score'], restored['note'],
                                                                  restored['state'], restored_reviewer, item, dim))
            conn.execute('''INSERT INTO changes(item,dimension,score,note,state,previous_score,previous_note,previous_state,automatic,reviewer,recheck)
                            VALUES(?,?,?,?,?,?,?,?,?,?,?)''',
                         (item, dim, restored['score'], restored['note'], restored['state'],
                          current['score'], current['note'], current['state'],
                          json.dumps(evidence, ensure_ascii=False), reviewer, 0))
        return dict(item=item, dimension=dim, **restored)

    def autofill(self, payload):
        """Fill only still-pending, applicable dimensions from evidence; record them as system defaults."""
        item = payload.get('item')
        if item not in self.items:
            raise ValueError('Unknown item')
        decisions = self.ratings().get(item, {})
        likeness = decisions.get('likeness')
        if not likeness or likeness.get('state') != 'rated' or likeness.get('score') != 1:
            raise ValueError('只有已批准的样片才能补齐系统分')
        evidence = self.automatic().get(item, {})
        applicability = self.items[item].get('applicability') or {}
        filled = {}
        for dimension in DIMENSIONS:
            if applicability.get(dimension) is False:
                continue
            current = decisions.get(dimension)
            if current and current.get('state') != 'pending':
                continue
            auto = evidence.get(dimension) if isinstance(evidence.get(dimension), dict) else None
            score = auto.get('score') if auto else None
            if type(score) is int:
                note = '系统默认 · AI 建议'
            else:
                continue
            written = self.feedback(dict(item=item, dimension=dimension, score=score, note=note, state='rated',
                                         reviewer='系统', seen_automatic=auto),
                                    pending_only=True, require_approval=True)
            if written:
                filled[dimension] = dict(score=score, note=note, reviewer='系统')
        return dict(item=item, filled=filled, count=len(filled))

    def aesthetic(self, payload):
        """Record 'like the identity, dislike the look' without losing the identity decision."""
        item = payload.get('item')
        if item not in self.items:
            raise ValueError('Unknown item')
        reason = payload.get('reason', '')
        if reason not in AESTHETIC_REASONS:
            raise ValueError('Unknown aesthetic reason')
        reviewer = payload.get('reviewer', '')
        if not isinstance(reviewer, str) or len(reviewer) > 40:
            raise ValueError('Reviewer must be at most 40 characters')
        current = self.ratings().get(item, {})
        likeness = current.get(LIKENESS)
        likeness_written = False
        if not (likeness and likeness.get('state') == 'rated' and likeness.get('score') == 1):
            self.feedback(dict(item=item, dimension=LIKENESS, score=1, note='', state='rated',
                               reviewer=reviewer, recheck=payload.get('recheck') is True,
                               seen_automatic=self.automatic().get(item, {})))
            likeness_written = True
        self.feedback(dict(item=item, dimension=AESTHETIC, score=0, note=reason, state='rated',
                           reviewer=reviewer, seen_automatic=None))
        rows = self.ratings().get(item, {})
        return dict(item=item, likeness_written=likeness_written,
                    likeness=rows.get(LIKENESS), aesthetic=rows.get(AESTHETIC))

    def preference(self, payload):
        """One ordinal 1-5 preference label, with derived identity and aesthetic rows."""
        item = payload.get('item')
        if item not in self.items:
            raise ValueError('Unknown item')
        level = payload.get('level')
        if type(level) is not int or level not in PREFERENCE_LEVELS:
            raise ValueError('Preference must be an integer from 1 to 5')
        reason = payload.get('reason', '') if level == 2 else ''
        if reason not in AESTHETIC_REASONS:
            raise ValueError('Unknown aesthetic reason')
        reviewer = payload.get('reviewer', '')
        if not isinstance(reviewer, str) or len(reviewer) > 40:
            raise ValueError('Reviewer must be at most 40 characters')
        likeness_score = 1 if level <= 2 else 0 if level >= 4 else None
        likeness_state = 'rated' if likeness_score is not None else 'pending'
        aesthetic_score = 0 if level == 2 else 1
        current = self.ratings().get(item, {})
        written = []
        self.feedback(dict(item=item, dimension=PREFERENCE, score=level, note=reason, state='rated',
                           reviewer=reviewer, seen_automatic=None))
        written.append(PREFERENCE)
        likeness = current.get(LIKENESS)
        if not likeness or likeness.get('score') != likeness_score or likeness.get('state') != likeness_state:
            self.feedback(dict(item=item, dimension=LIKENESS, score=likeness_score, note='',
                               state=likeness_state, reviewer=reviewer,
                               recheck=payload.get('recheck') is True,
                               seen_automatic=self.automatic().get(item, {})))
            written.append(LIKENESS)
        aesthetic = current.get(AESTHETIC)
        if (not aesthetic or aesthetic.get('score') != aesthetic_score
                or aesthetic.get('state') != 'rated' or (aesthetic.get('note') or '') != reason):
            self.feedback(dict(item=item, dimension=AESTHETIC, score=aesthetic_score, note=reason,
                               state='rated', reviewer=reviewer, seen_automatic=None))
            written.append(AESTHETIC)
        rows = self.ratings().get(item, {})
        return dict(item=item, level=level, written=written,
                    preference=rows.get(PREFERENCE), likeness=rows.get(LIKENESS),
                    aesthetic=rows.get(AESTHETIC))

    def sampled_for_recheck(self, item_id):
        if self.recheck_rate <= 0:
            return False
        slot = int(sha256(f'{self.recheck_seed}|{item_id}'.encode()).hexdigest()[:8], 16) % 10000
        return slot < round(self.recheck_rate * 10000)

    def recheck_pending(self):
        decided = {item for item, rows in self.ratings().items()
                   if (rows.get(LIKENESS) or {}).get('state') not in (None, 'pending')}
        sampled = {item for item in self.items if self.sampled_for_recheck(item)}
        if not decided or not sampled:
            return set()
        with closing(self.connect()) as conn:
            checked = {row[0] for row in conn.execute('SELECT DISTINCT item FROM changes WHERE recheck=1')}
        return (sampled & decided) - checked

    def items_payload(self):
        pending = self.recheck_pending()
        return [dict(item, recheck=item['id'] in pending) for item in self.public_items()]

    def progress(self):
        ratings = self.ratings()
        batches = {}
        for item in self.items.values():
            row = batches.setdefault(item.get('batch', ''), dict(total=0, judged=0))
            row['total'] += 1
            likeness = ratings.get(item['id'], {}).get(LIKENESS)
            if likeness and likeness['state'] != 'pending':
                row['judged'] += 1
        return batches

    def coverage(self):
        auto = self.automatic()
        dims = {}
        for dimension in DIMENSIONS:
            bodies = [evidence[dimension] for item, evidence in auto.items() if item in self.items
                      and isinstance(evidence, dict) and isinstance(evidence.get(dimension), dict)]
            dims[dimension] = dict(items=len(bodies),
                                   scored=sum(1 for body in bodies if type(body.get('score')) is int))
        return dict(items=sum(1 for item in auto if item in self.items), total=len(self.items), dimensions=dims)

    def public_items(self):
        for item in self.items.values():
            refs = [{k: v for k, v in r.items() if k != 'image'} for r in item.get('references', [])]
            yield {**{k: v for k, v in item.items() if k not in {'image', 'checks'}}, 'references': refs}

    def export(self):
        all_human = self.rating_rows(known=False)
        human = {item: rows for item, rows in all_human.items() if item in self.items}
        with closing(self.connect()) as conn:
            history = [dict(row) for row in conn.execute('SELECT * FROM changes ORDER BY id')]
        orphans = {item: len(rows) for item, rows in all_human.items() if item not in self.items}
        orphan_ratings = sum(orphans.values())
        orphan_changes = sum(1 for row in history if row['item'] not in self.items)
        history = [row for row in history if row['item'] in self.items]
        likeness = {}
        for item, ratings in human.items():
            if LIKENESS in ratings:
                row = ratings.pop(LIKENESS)
                likeness[item] = {'decision': likeness_label(row['score']), 'note': row['note'], 'updated': row['updated']}
        aesthetic = {}
        preference = {}
        for item, ratings in human.items():
            pref_row = ratings.get(PREFERENCE)
            if pref_row:
                preference[item] = {'level': pref_row.get('score'), 'label': PREFERENCE_LEVELS.get(pref_row.get('score'), ''),
                                    'reason': pref_row.get('note') or '', 'updated': pref_row.get('updated'),
                                    'reviewer': pref_row.get('reviewer') or ''}
            row = ratings.get(AESTHETIC)
            if row:
                aesthetic[item] = {'reason': row.get('note') or '', 'updated': row.get('updated'),
                                   'reviewer': row.get('reviewer') or ''}
        likeness_changes, changes = [], []
        for row in history:
            row['automatic'] = json.loads(row['automatic'])
            if row['dimension'] == LIKENESS:
                row['decision'] = likeness_label(row.pop('score'))
                row['previous_decision'] = likeness_label(row.pop('previous_score'))
                likeness_changes.append(row)
            else:
                changes.append(row)
        return dict(schema=3, scale=SCALE, dimensions=DIMENSIONS, items=list(self.public_items()),
                    automatic=self.automatic(), human=human, changes=changes,
                    likeness=likeness, likeness_changes=likeness_changes, aesthetic=aesthetic, preference=preference,
                    coverage=self.coverage(), progress=self.progress(),
                    orphan_ratings=orphan_ratings, orphan_changes=orphan_changes,
                    orphan_items=sorted(orphans))


def likeness_label(score):
    return {1: 'yes', 0: 'no', None: 'pending'}[score]


THUMB = 480


@lru_cache(maxsize=512)
def thumb_jpeg(path, modified, size, cap):
    """Decode once into a bounded JPEG preview. Returns None when Pillow is unavailable."""
    if Image is None:
        return None
    with Image.open(path) as source:
        source.draft('RGB', (cap, cap))
        image = source.convert('RGB')
        image.thumbnail((cap, cap))
        out = BytesIO()
        image.save(out, format='JPEG', quality=84)
    return out.getvalue()


def handler(studio, albums=None):
    class Handler(BaseHTTPRequestHandler):
        def send_json(self, data, code=200, download=False):
            payload = json.dumps(data, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            if download:
                self.send_header('Content-Disposition', 'attachment; filename="review-feedback.json"')
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def file(self, path, cache=None):
            with path.open('rb') as stream:
                self.send_response(200)
                self.send_header('Content-Type', mimetypes.guess_type(path)[0] or 'application/octet-stream')
                self.send_header('X-Content-Type-Options', 'nosniff')
                if cache:
                    self.send_header('Cache-Control', cache)
                self.send_header('Content-Security-Policy', "default-src 'self'; img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'")
                self.send_header('Content-Length', str(path.stat().st_size))
                self.end_headers()
                shutil.copyfileobj(stream, self.wfile)

        def allowed(self):
            host = self.headers.get('Host', '')
            if host not in {f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}'}:
                self.send_error(403)
                return False
            return True

        def do_GET(self):
            if not self.allowed():
                return
            parts = unquote(urlsplit(self.path).path).strip('/').split('/')
            try:
                if parts == ['api', 'project']:
                    self.send_json(dict(title=studio.title, items=studio.items_payload(), dimensions=DIMENSIONS,
                                        body=sorted(BODY), scale=SCALE, ratings=studio.ratings(),
                                        auto=studio.automatic(), coverage=studio.coverage(),
                                        progress=studio.progress()))
                elif parts == ['api', 'export']:
                    self.send_json(studio.export(), download=True)
                elif albums and parts[:2] == ['api', 'albums']:
                    query = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
                    action = parts[2]
                    if action == 'status':
                        result = albums.overview()
                    elif action == 'browse':
                        result = albums.browse(query.get('path'))
                    elif action == 'list':
                        result = albums.album_list(query['library'])
                    elif action == 'page':
                        result = albums.page(query['library'], query.get('album', '.'),
                                             max(0, int(query.get('page', 0))), query.get('hidden') == '1')
                    else:
                        raise KeyError(action)
                    self.send_json(result)
                elif albums and len(parts) == 3 and parts[0] == 'album-media':
                    data = albums.preview(int(parts[1]), parts[2])
                    self.send_response(200)
                    self.send_header('Content-Type', 'image/jpeg')
                    self.send_header('Content-Length', str(len(data)))
                    self.send_header('Cache-Control', 'no-store')
                    self.end_headers()
                    self.wfile.write(data)
                elif len(parts) == 3 and parts[0] in {'media', 'thumb'}:
                    item = studio.items[parts[1]]
                    value = item['image'] if parts[2] == 'output' else item['references'][int(parts[2])]['image']
                    path = studio.asset(value)
                    if parts[0] == 'thumb':
                        stat = path.stat()
                        data = thumb_jpeg(str(path), stat.st_mtime_ns, stat.st_size, THUMB)
                        if data is not None:
                            self.send_response(200)
                            self.send_header('Content-Type', 'image/jpeg')
                            self.send_header('Content-Length', str(len(data)))
                            self.send_header('Cache-Control', 'private, max-age=300')
                            self.end_headers()
                            self.wfile.write(data)
                            return
                    self.file(path, cache='private, max-age=120')
                else:
                    target = {'': 'index.html', 'app.js': 'app.js', 'style.css': 'style.css', 'albums': 'albums.html',
                              'albums.js': 'albums.js', 'albums.css': 'albums.css'}.get('/'.join(parts))
                    if target is None:
                        raise KeyError('Unknown static path')
                    self.file(WEB / target)
            except (KeyError, ValueError, IndexError, OSError):
                if urlsplit(self.path).path.startswith('/api/'):
                    self.send_json({'error': '未知接口或参数'}, 404)
                else:
                    self.send_error(404)

        def do_POST(self):
            if not self.allowed():
                return
            origin = self.headers.get('Origin')
            if (origin and origin != f'http://{self.headers["Host"]}'):
                self.send_error(403)
                return
            try:
                size = int(self.headers.get('Content-Length', '0'))
                if self.headers.get_content_type() != 'application/json' or not 0 < size <= 24000:
                    raise ValueError('Invalid JSON request')
                body = json.loads(self.rfile.read(size))
                if not isinstance(body, dict):
                    raise ValueError('Expected a JSON object')
                if self.path == '/api/rating':
                    studio.feedback(body)
                    self.send_json({'saved': True})
                elif self.path == '/api/undo':
                    self.send_json(studio.undo(body))
                elif self.path == '/api/autofill':
                    self.send_json(studio.autofill(body))
                elif self.path == '/api/aesthetic':
                    self.send_json(studio.aesthetic(body))
                elif self.path == '/api/preference':
                    self.send_json(studio.preference(body))
                elif albums and self.path == '/api/albums/scan':
                    self.send_json(albums.launch('scan', body.get('path'), library_id=body.get('library'),
                                               refresh=body.get('refresh') is True))
                elif albums and self.path == '/api/albums/choose':
                    albums.choose(body)
                    self.send_json({'saved': True})
                elif albums and self.path == '/api/albums/export':
                    self.send_json(albums.launch('export', body['library']))
                else:
                    self.send_json({'error': '未知接口'}, 404)
            except (KeyError, ValueError, TypeError, OSError) as exc:
                self.send_json({'error': str(exc)}, 400)

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', type=Path, required=True)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--album-root', action='append', default=[], help='Allowed library directory; repeat as needed')
    parser.add_argument('--album-model', help='Local SCRFD 10G ONNX checkpoint')
    parser.add_argument('--recheck-rate', type=float, default=0.0,
                        help='Deterministic share of judged items sampled for a blind re-check (0 disables)')
    parser.add_argument('--recheck-seed', default='recheck-v1')
    args = parser.parse_args()
    studio = Studio(args.project, recheck_rate=args.recheck_rate, recheck_seed=args.recheck_seed)
    server = ThreadingHTTPServer(('127.0.0.1', args.port), handler(studio, Albums(studio.project, args.album_root, args.album_model)))
    print(f'Open http://127.0.0.1:{server.server_port} · {len(studio.items)} items', flush=True)
    server.serve_forever()


if __name__ == '__main__':
    main()
