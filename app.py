"""Local-first review server. Run with Python 3.10 or newer."""
import argparse
from contextlib import closing, contextmanager
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
import json
import mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
import re
import shutil
import sqlite3
from stat import S_ISREG
from urllib.parse import parse_qs, unquote, urlsplit
from uuid import uuid4

from albums import Albums
from tools.calibrate import rating_source
from tools.review_history import ABSENT, annotate_legacy_undo, rating_values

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
DECISIONS = (PREFERENCE, LIKENESS, AESTHETIC)
SYSTEM_NOTE = '系统默认 · AI 建议'


class ReviewConflict(ValueError):
    pass


class ReasonConflict(ReviewConflict):
    def __init__(self, result):
        super().__init__('偏好已在其他窗口更新，这次原因未保存。')
        self.result = result


def file_version(stat):
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


@lru_cache(maxsize=1)
def read_automatic(path, _version):
    # A replaced or rewritten evidence file invalidates the single decoded snapshot.
    return json.loads(path.read_text(encoding='utf-8'))


def rating(score, note, reviewer, state=None, source='human'):
    return dict(score=score, note=note, reviewer=reviewer, source=source,
                state=state or ('rated' if score is not None else 'pending'))


def public_rating(row):
    return dict(row, source=rating_source(row)) if row is not None else None


class ReviewEdit:
    """One item's current rows and history within a single write transaction."""

    def __init__(self, conn, item, reviewer, evidence, blind, request=None, receipt=None):
        self.conn = conn
        self.item = item
        self.reviewer = reviewer
        self.evidence = evidence
        self.blind = blind
        self.request = request
        self.receipt = receipt
        self.undo_id = uuid4().hex
        self.rows = {row['dimension']: dict(row) for row in
                     conn.execute('SELECT * FROM ratings WHERE item=?', (item,))}
        self.changed = {}

    def remember(self, result):
        if self.request:
            self.conn.execute('INSERT INTO review_requests(request_id,fingerprint,undo_id,dimensions,written) VALUES(?,?,?,?,?)',
                              (*self.request, result['undo_id'], json.dumps(list(result['rows'])),
                               json.dumps(result.get('written'))))
        return result

    def action_changes(self, token):
        return self.conn.execute('SELECT * FROM changes WHERE item=? AND action_id=? ORDER BY id DESC',
                                 (self.item, token)).fetchall()

    def write(self, dimension, value, evidence=None, *, recheck=False, undo_of=None):
        before = self.rows.get(dimension)
        if value is None:
            self.conn.execute('DELETE FROM ratings WHERE item=? AND dimension=?', (self.item, dimension))
            self.rows.pop(dimension, None)
        else:
            self.conn.execute('''INSERT INTO ratings(item,dimension,score,note,state,reviewer,source,updated)
                VALUES(?,?,?,?,?,?,?,CASE WHEN ? THEN ? ELSE CURRENT_TIMESTAMP END)
                ON CONFLICT(item,dimension) DO UPDATE SET score=excluded.score,note=excluded.note,
                state=excluded.state,reviewer=excluded.reviewer,source=excluded.source,updated=excluded.updated''',
                (self.item, dimension, value['score'], value['note'], value['state'], value['reviewer'],
                 value.get('source'), 'updated' in value, value.get('updated')))
            self.rows[dimension] = dict(self.conn.execute('SELECT * FROM ratings WHERE item=? AND dimension=?',
                                                          (self.item, dimension)).fetchone())
        self.changed[dimension] = self.rows.get(dimension)
        after = value or {}
        prior = before or {}
        actor = self.reviewer if undo_of or value is None else value['reviewer']
        change = self.conn.execute('''INSERT INTO changes(item,dimension,score,note,state,previous_score,
            previous_note,previous_state,automatic,reviewer,recheck,source,action_id,previous_row,undo_of,updated)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,CASE WHEN ? THEN ? ELSE CURRENT_TIMESTAMP END)''',
            (self.item, dimension, after.get('score'), after.get('note'), after.get('state'), prior.get('score'),
             prior.get('note'), prior.get('state'), json.dumps(evidence, ensure_ascii=False), actor, int(recheck),
             after.get('source'), None if undo_of else self.undo_id, json.dumps(before, ensure_ascii=False), undo_of,
             value is not None and not undo_of, (self.changed[dimension] or {}).get('updated')))
        if undo_of:
            self.conn.execute('UPDATE changes SET undone_by=? WHERE id=?', (change.lastrowid, undo_of))

    def likeness(self, score):
        current = self.rows.get(LIKENESS, {})
        value = rating(score, '', self.reviewer)
        if self.blind or current.get('score') != score or current.get('state') != value['state']:
            self.write(LIKENESS, value, self.evidence, recheck=self.blind)

    def autofill(self, applicability):
        filled = {}
        for dimension in DIMENSIONS:
            if dimension == 'artifacts' or applicability.get(dimension) is False:
                continue
            evidence = self.evidence.get(dimension)
            score = evidence.get('score') if isinstance(evidence, dict) else None
            if type(score) is not int or not 0 <= score <= 5:
                continue
            current = self.rows.get(dimension)
            if current and (rating_source(current) != 'system'
                            or (current['state'] == 'rated' and current['score'] == score)):
                continue
            self.write(dimension, rating(score, SYSTEM_NOTE, '系统', source='system'), evidence)
            filled[dimension] = self.rows[dimension]
        return filled

    def last_change(self, dimension, before=None):
        sql = '''SELECT * FROM changes WHERE item=? AND dimension=? AND undone_by IS NULL AND undo_of IS NULL'''
        args = [self.item, dimension]
        if before is not None:
            sql += ' AND id < ?'
            args.append(before)
        return self.conn.execute(sql + ' ORDER BY id DESC LIMIT 1', args).fetchone()

    def can_revert(self, change):
        dimension = change['dimension']
        head = self.last_change(dimension)
        if not head or head['id'] != change['id']:
            return False
        if not change['action_id']:
            current = self.rows.get(dimension)
            if (change['legacy_ambiguous'] or not current or rating_values(current) != rating_values(dict(head))
                    or current['reviewer'] != head['reviewer']):
                return False
            prior = rating_values(dict(head), previous=True)
            if prior == ABSENT:
                return True
            previous = self.last_change(dimension, before=change['id'])
            return (previous is not None and not previous['legacy_ambiguous']
                    and rating_values(dict(previous)) == prior)
        # Also detect row changes from importers that write ratings without a history entry.
        current = self.rows.get(dimension)
        if current is None:
            return change['state'] is None
        keys = ('score', 'note', 'state', 'reviewer', 'source', 'updated')
        return all(current[key] == change[key] for key in keys)

    def revert(self, change):
        if not self.can_revert(change):
            if not change['action_id']:
                raise ReviewConflict('旧记录缺少足够的历史信息，无法安全撤销')
            raise ReviewConflict('这条记录已有后续更改，无法撤销')
        dimension = change['dimension']
        previous_change = self.last_change(dimension, before=change['id'])
        if change['previous_row'] is not None:
            previous = json.loads(change['previous_row'])
        elif change['previous_state'] is not None:
            # Before action IDs, only the preceding audit entry identified its author.
            previous = rating(change['previous_score'], change['previous_note'] or '',
                              previous_change['reviewer'] if previous_change else '',
                              state=change['previous_state'], source=None)
        else:
            previous = None
        snapshot = (saved_evidence(previous_change['automatic'])
                    if previous_change and not previous_change['legacy_ambiguous'] else None)
        self.write(dimension, previous, snapshot, undo_of=change['id'])


class Studio:
    def __init__(self, project, recheck_rate=0.0, recheck_seed='recheck-v1'):
        self.project = project.resolve()
        self.project_key = sha256(str(self.project).encode()).hexdigest()[:20]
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
                CREATE TABLE IF NOT EXISTS review_requests (
                    request_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, undo_id TEXT,
                    dimensions TEXT NOT NULL, written TEXT NOT NULL);
            ''')
            additions = {
                'ratings': {'reviewer': "TEXT NOT NULL DEFAULT ''", 'source': 'TEXT'},
                'changes': {'reviewer': "TEXT NOT NULL DEFAULT ''", 'recheck': 'INTEGER NOT NULL DEFAULT 0',
                            'source': 'TEXT', 'action_id': 'TEXT', 'previous_row': 'TEXT',
                            'undo_of': 'INTEGER', 'undone_by': 'INTEGER',
                            'legacy_ambiguous': 'INTEGER NOT NULL DEFAULT 0'},
            }
            with conn:
                conn.execute('BEGIN IMMEDIATE')
                existing_changes = {row[1] for row in conn.execute('PRAGMA table_info(changes)')}
                for table, fields in additions.items():
                    columns = {row[1] for row in conn.execute(f'PRAGMA table_info({table})')}
                    for name, definition in fields.items():
                        if name not in columns:
                            conn.execute(f'ALTER TABLE {table} ADD COLUMN {name} {definition}')
                conn.execute('CREATE INDEX IF NOT EXISTS changes_item_dim ON changes(item, dimension, id)')
                conn.execute('CREATE INDEX IF NOT EXISTS changes_action ON changes(action_id) WHERE action_id IS NOT NULL')
                if 'legacy_ambiguous' not in existing_changes:
                    history = [dict(row) for row in conn.execute('SELECT * FROM changes ORDER BY id')]
                    for row in history:
                        row.pop('legacy_ambiguous')
                    ratings = self.rating_rows(known=False, conn=conn)
                    repairs = annotate_legacy_undo(history, ratings)
                    conn.executemany('UPDATE changes SET undo_of=?,undone_by=?,legacy_ambiguous=? WHERE id=?',
                                     ((row.get('undo_of'), row.get('undone_by'), int(row.get('legacy_ambiguous', 0)), row['id'])
                                      for row in repairs))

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

    def item_evidence(self, item):
        path = self.project / 'auto.json'
        try:
            stat = path.stat()
            return read_automatic(path, file_version(stat)).get(item) if S_ISREG(stat.st_mode) else None
        except FileNotFoundError:
            return {}

    def rating_rows(self, known=True, *, conn=None):
        if conn is None:
            with closing(self.connect()) as read:
                return self.rating_rows(known, conn=read)
        result = {}
        for row in conn.execute('SELECT * FROM ratings ORDER BY item, dimension'):
            if not known or row['item'] in self.items:
                result.setdefault(row['item'], {})[row['dimension']] = public_rating(dict(row))
        return result

    def ratings(self):
        return self.rating_rows()

    def validate_review(self, payload):
        if 'project_key' in payload and payload['project_key'] != self.project_key:
            raise ReviewConflict('当前服务已切换项目。请切回原项目后重试，或刷新以打开新项目。')
        item = payload.get('item')
        if item not in self.items:
            raise ValueError('Unknown item')
        reviewer = payload.get('reviewer', '')
        if not isinstance(reviewer, str) or len(reviewer) > 40:
            raise ValueError('Reviewer must be at most 40 characters')
        for flag in ('recheck', 'autofill'):
            if flag in payload and type(payload[flag]) is not bool:
                raise ValueError(f'{flag} must be a boolean')
        return item, reviewer

    def eligible_rechecks(self, conn, item=None):
        # A dimension-only recheck is still recorded for agreement analysis. Only an overall vote completes it.
        sql = '''SELECT DISTINCT r.item FROM ratings r WHERE r.state='rated'
                 AND ((r.dimension='likeness' AND r.score IN (0,1))
                    OR (r.dimension='preference' AND r.score BETWEEN 1 AND 5))
                 AND NOT EXISTS (
                    SELECT 1 FROM changes c WHERE c.item=r.item AND c.recheck=1 AND c.state='rated'
                    AND c.dimension IN ('likeness','preference') AND c.undone_by IS NULL AND c.undo_of IS NULL)'''
        if item is not None:
            sql += ' AND r.item=?'
        return {row[0] for row in conn.execute(sql, (item,) if item is not None else ())}

    @contextmanager
    def edit(self, payload, evidence=None, *, action=None):
        item, reviewer = self.validate_review(payload)
        request = None
        if action and 'request_id' in payload:
            token = payload['request_id']
            if not isinstance(token, str) or not token or len(token) > 128:
                raise ValueError('Invalid request_id')
            fingerprint = sha256(json.dumps([action, payload], sort_keys=True, allow_nan=False).encode()).hexdigest()
            request = (token, fingerprint)
        # Read the evidence file before acquiring the SQLite write lock.
        load_error = None
        if evidence is None:
            try:
                loaded = self.item_evidence(item)
                evidence = loaded if isinstance(loaded, dict) else {}
            except (OSError, ValueError) as exc:
                if request is None:
                    raise
                load_error = exc
        with closing(self.connect()) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            receipt = None
            if request:
                receipt = conn.execute('SELECT * FROM review_requests WHERE request_id=?', (request[0],)).fetchone()
            if receipt and receipt['fingerprint'] != request[1]:
                raise ReviewConflict('重试标识已用于不同的操作')
            if load_error and receipt is None:
                raise load_error
            blind = payload.get('recheck', False) and item in self.eligible_rechecks(conn, item)
            yield ReviewEdit(conn, item, reviewer, evidence, blind, request, receipt)

    @staticmethod
    def reason_revision(conn, item):
        return conn.execute('SELECT coalesce(max(id), 0) FROM changes WHERE item=? AND dimension IN (?,?)',
                            (item, PREFERENCE, AESTHETIC)).fetchone()[0]

    def current_result(self, edit, dimensions, undo_id):
        pending = self.sampled_for_recheck(edit.item) and edit.item in self.eligible_rechecks(edit.conn, edit.item)
        rows = {dim: public_rating(edit.rows.get(dim)) for dim in dimensions}
        result = dict(item=edit.item, rows=rows, undo_id=undo_id, recheck=pending)
        if rows.get(PREFERENCE) and rows[PREFERENCE]['score'] == 2:
            result['reason_revision'] = self.reason_revision(edit.conn, edit.item)
        return result

    def edit_result(self, edit):
        return self.current_result(edit, edit.changed, edit.undo_id if edit.changed else None)

    def replay_result(self, edit):
        receipt = edit.receipt
        undo_id = receipt['undo_id']
        if undo_id:
            changes = edit.action_changes(undo_id)
            if not changes or not all(edit.can_revert(change) for change in changes):
                undo_id = None
        return dict(self.current_result(edit, json.loads(receipt['dimensions']), undo_id), replayed=True)

    def feedback(self, payload, pending_only=False, require_approval=False):
        dim = payload['dimension']
        score, note = payload.get('score'), payload.get('note', '')
        if dim not in DIMENSIONS and dim not in DECISIONS:
            raise ValueError('Unknown dimension')
        if dim in (LIKENESS, AESTHETIC):
            if score is not None and (type(score) is not int or score not in (0, 1)):
                raise ValueError('Decision must be 0, 1 or pending')
        elif dim == PREFERENCE:
            if type(score) is not int or score not in PREFERENCE_LEVELS:
                raise ValueError('Preference must be an integer from 1 to 5')
        elif score is not None and (type(score) is not int or not 0 <= score <= 5):
            raise ValueError('Rating must be null or an integer from 0 to 5')
        if not isinstance(note, str) or len(note) > 4000:
            raise ValueError('Note must be at most 4000 characters')
        state = payload.get('state', 'rated' if score is not None else 'pending')
        if state not in ('rated', 'pending', 'not_applicable') or (state == 'rated') != (score is not None):
            raise ValueError('Inconsistent rating state')
        if dim in DECISIONS and state == 'not_applicable':
            raise ValueError('Overall decisions cannot be not applicable')
        if 'source' in payload and payload['source'] not in ('human', 'adopted_ai'):
            raise ValueError('Unknown rating source')
        source = rating_source(payload)
        with self.edit(payload, action='rating') as edit:
            if edit.receipt:
                return dict(self.replay_result(edit), saved=True)
            evidence = edit.evidence.get(dim)
            if dim == LIKENESS:
                evidence = payload.get('seen_automatic', edit.evidence)
                if not isinstance(evidence, dict):
                    raise ValueError('Expected an automatic evidence snapshot')
            elif dim in (PREFERENCE, AESTHETIC):
                evidence = None
            elif 'seen_automatic' in payload and payload['seen_automatic'] != evidence:
                raise ValueError('自动评分已更新，请刷新页面后复核')
            if dim == 'artifacts' and source != 'human':
                raise ValueError('技术瑕疵须人工评分')
            if source == 'adopted_ai' and 'source' in payload:
                if (dim not in DIMENSIONS or payload.get('recheck') or state != 'rated'
                        or not isinstance(evidence, dict) or type(evidence.get('score')) is not int
                        or evidence['score'] != score):
                    raise ValueError('此项不能采用 AI 建议')
            likeness = edit.rows.get(LIKENESS, {})
            if require_approval and (likeness.get('state') != 'rated' or likeness.get('score') != 1):
                return False
            if pending_only and dim in edit.rows and edit.rows[dim]['state'] != 'pending':
                return False
            edit.write(dim, rating(score, note, edit.reviewer, state, source), evidence, recheck=edit.blind)
            return edit.remember(dict(self.edit_result(edit), saved=True))

    def undo(self, payload):
        composite = 'undo_id' in payload
        with self.edit(payload, evidence={}, action='undo' if composite else None) as edit:
            if composite:
                if edit.receipt:
                    return self.replay_result(edit)
                token = payload['undo_id']
                if not isinstance(token, str) or not token or len(token) > 128:
                    raise ValueError('Invalid undo_id')
                changes = edit.action_changes(token)
                if not changes:
                    raise ValueError('没有可撤销的记录')
                for change in changes:
                    edit.revert(change)
                return edit.remember(self.current_result(edit, edit.changed, None))
            dim = payload['dimension']
            if dim not in DIMENSIONS and dim not in DECISIONS:
                raise ValueError('Unknown dimension')
            if dim == LIKENESS and 'seen_automatic' in payload and not isinstance(payload['seen_automatic'], dict):
                raise ValueError('Expected an automatic evidence snapshot')
            change = edit.last_change(dim)
            if not change:
                raise ValueError('没有可撤销的记录')
            edit.revert(change)
            restored = public_rating(edit.rows.get(dim)) or dict(score=None, note='', state='pending')
            return {**self.edit_result(edit), **restored, 'undo_id': None, 'dimension': dim}

    def autofill(self, payload):
        with self.edit(payload) as edit:
            likeness = edit.rows.get(LIKENESS, {})
            if likeness.get('state') != 'rated' or likeness.get('score') != 1:
                raise ValueError('只有已批准的样片才能补齐系统分')
            filled = {} if payload.get('recheck') else edit.autofill(self.items[edit.item].get('applicability') or {})
            return dict(self.edit_result(edit), filled=filled, count=len(filled))

    def aesthetic(self, payload):
        reason = payload.get('reason', '')
        if reason not in AESTHETIC_REASONS:
            raise ValueError('Unknown aesthetic reason')
        with self.edit(payload) as edit:
            edit.likeness(1)
            edit.write(AESTHETIC, rating(0, reason, edit.reviewer))
            return dict(self.edit_result(edit), likeness_written=LIKENESS in edit.changed,
                        likeness=public_rating(edit.rows[LIKENESS]), aesthetic=public_rating(edit.rows[AESTHETIC]))

    def preference(self, payload):
        if 'level' not in payload:
            raise ValueError('An explicit preference level or null is required')
        level = payload['level']
        if level is not None and (type(level) is not int or level not in PREFERENCE_LEVELS):
            raise ValueError('Preference must be an integer from 1 to 5 or null')
        reason = payload.get('reason', '') if level == 2 else ''
        if reason not in AESTHETIC_REASONS:
            raise ValueError('Unknown aesthetic reason')
        reason_only = 'reason_for' in payload
        if reason_only and (level != 2 or not isinstance(payload['reason_for'], str)
                            or type(payload.get('reason_revision')) is not int):
            raise ValueError('Invalid previous aesthetic reason')
        evidence = {} if level is None or reason_only else None
        with self.edit(payload, evidence=evidence, action='preference') as edit:
            if edit.receipt:
                result = self.replay_result(edit)
                return dict(result, **{dim: result['rows'][dim] for dim in DECISIONS},
                            level=level, written=json.loads(edit.receipt['written']))
            if reason_only:
                prior = edit.rows.get(PREFERENCE, {})
                if (prior.get('score') != 2 or prior.get('note') != payload['reason_for']
                        or self.reason_revision(edit.conn, edit.item) != payload['reason_revision']):
                    raise ReasonConflict(self.current_result(edit, DECISIONS, None))
            if level is None:
                for dim in DECISIONS:
                    if dim in edit.rows:
                        edit.write(dim, None)
            else:
                edit.write(PREFERENCE, rating(level, reason, edit.reviewer), recheck=edit.blind and not reason_only)
                likeness_score = 1 if level <= 2 else 0 if level >= 4 else None
                if not reason_only:
                    edit.likeness(likeness_score)
                aesthetic_score = 0 if level == 2 else 1
                aesthetic = edit.rows.get(AESTHETIC, {})
                if reason_only:
                    if (aesthetic.get('score') == 0 and aesthetic['state'] == 'rated'
                            and aesthetic.get('note') == payload['reason_for'] and aesthetic['note'] != reason):
                        edit.write(AESTHETIC, rating(0, reason, edit.reviewer))
                elif (aesthetic.get('score') != aesthetic_score or aesthetic.get('state') != 'rated'
                      or aesthetic.get('note') != reason):
                    edit.write(AESTHETIC, rating(aesthetic_score, reason, edit.reviewer))
                if not reason_only and likeness_score == 1 and payload.get('autofill') and not payload.get('recheck'):
                    edit.autofill(self.items[edit.item].get('applicability') or {})
            decision_rows = {dim: public_rating(edit.rows.get(dim)) for dim in DECISIONS}
            result = self.edit_result(edit)
            result['rows'] = {**decision_rows, **result['rows']}
            return edit.remember(dict(result, **decision_rows, level=level, written=list(edit.changed)))

    def sampled_for_recheck(self, item_id):
        if self.recheck_rate <= 0:
            return False
        slot = int(sha256(f'{self.recheck_seed}|{item_id}'.encode()).hexdigest()[:8], 16) % 10000
        return slot < round(self.recheck_rate * 10000)

    def recheck_pending(self, *, conn=None):
        if self.recheck_rate <= 0:
            return set()
        if conn is None:
            with closing(self.connect()) as read:
                return self.recheck_pending(conn=read)
        return {item for item in self.eligible_rechecks(conn) if item in self.items and self.sampled_for_recheck(item)}

    def items_payload(self, *, conn=None):
        pending = self.recheck_pending(conn=conn)
        return [dict(item, recheck=item['id'] in pending) for item in self.public_items()]

    def project_payload(self, *, batches=False):
        with closing(self.connect()) as conn:
            conn.execute('BEGIN')
            if batches:
                pending = self.recheck_pending(conn=conn)
                items = [{key: item[key] for key in ('id', 'title', 'batch', 'role') if key in item}
                         for item in self.items.values()]
                for item in items:
                    item['recheck'] = item['id'] in pending
                ratings = {}
                for row in conn.execute('''SELECT item,dimension,score,state FROM ratings
                        WHERE dimension IN (?,?,?)''', DECISIONS):
                    if row['item'] in self.items and row['item'] not in pending:
                        ratings.setdefault(row['item'], {})[row['dimension']] = dict(score=row['score'], state=row['state'])
                return dict(title=self.title, items=items, ratings=ratings)
            items = self.items_payload(conn=conn)
            ratings = self.rating_rows(conn=conn)
            revisions = {item: self.reason_revision(conn, item) for item, rows in ratings.items()
                         if rows.get(PREFERENCE, {}).get('score') == 2}
        auto = self.automatic()
        return dict(title=self.title, items=items, dimensions=DIMENSIONS, body=sorted(BODY), scale=SCALE,
                    ratings=ratings, reason_revisions=revisions, auto=auto, coverage=self.coverage(auto), progress=self.progress(ratings))

    def progress(self, ratings=None):
        if ratings is None:
            ratings = self.ratings()
        batches = {}
        for item in self.items.values():
            row = batches.setdefault(item.get('batch', ''), dict(total=0, judged=0))
            row['total'] += 1
            likeness = ratings.get(item['id'], {}).get(LIKENESS, {})
            if likeness.get('state') == 'rated' and likeness.get('score') in (0, 1):
                row['judged'] += 1
        return batches

    def coverage(self, auto=None):
        if auto is None:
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
        with closing(self.connect()) as conn:
            conn.execute('BEGIN')
            all_human = self.rating_rows(known=False, conn=conn)
            history = [dict(row) for row in conn.execute('SELECT * FROM changes ORDER BY id')]
        human = {item: rows for item, rows in all_human.items() if item in self.items}
        progress = self.progress(human)
        automatic = {item: evidence for item, evidence in self.automatic().items() if item in self.items}
        orphans = {item: len(rows) for item, rows in all_human.items() if item not in self.items}
        orphan_ratings = sum(orphans.values())
        orphan_changes = sum(1 for row in history if row['item'] not in self.items)
        history = [row for row in history if row['item'] in self.items]
        likeness = {}
        for item, ratings in human.items():
            if LIKENESS in ratings:
                row = ratings.pop(LIKENESS)
                likeness[item] = dict(decision=likeness_label(row['score']), note=row['note'], updated=row['updated'],
                                      reviewer=row['reviewer'], source=rating_source(row))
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
            row.pop('previous_row', None)
            row['automatic'] = saved_evidence(row['automatic'])
            if row['dimension'] == LIKENESS:
                row['decision'] = likeness_label(row.pop('score'))
                row['previous_decision'] = likeness_label(row.pop('previous_score'))
                likeness_changes.append(row)
            else:
                changes.append(row)
        return dict(schema=3, scale=SCALE, dimensions=DIMENSIONS, items=list(self.public_items()),
                    automatic=automatic, human=human, changes=changes,
                    likeness=likeness, likeness_changes=likeness_changes, aesthetic=aesthetic, preference=preference,
                    coverage=self.coverage(automatic), progress=progress,
                    orphan_ratings=orphan_ratings, orphan_changes=orphan_changes,
                    orphan_items=sorted(orphans))


def saved_evidence(value):
    try:
        return json.loads(value) if value else None
    except (ValueError, TypeError):
        return None


def likeness_label(score):
    return {1: 'yes', 0: 'no'}.get(score, 'pending')


THUMB = 480


def checked_image(path, expected):
    data = Path(path).read_bytes()
    if not isinstance(expected, str) or sha256(data).hexdigest() != expected.lower():
        raise ReviewConflict('样片文件已更换，请恢复导入时的图片，或将新图单独导入')
    return data


@lru_cache(maxsize=512)
def thumb_jpeg(path, modified, size, cap, expected=None):
    """Decode once into a bounded JPEG preview. Returns None when Pillow is unavailable."""
    if Image is None:
        return None
    with Image.open(BytesIO(checked_image(path, expected)) if expected else path) as source:
        source.draft('RGB', (cap, cap))
        image = source.convert('RGB')
        image.thumbnail((cap, cap))
        out = BytesIO()
        image.save(out, format='JPEG', quality=84)
    return out.getvalue()


def handler(studio, albums=None):
    writes = {'/api/rating': studio.feedback, '/api/undo': studio.undo, '/api/autofill': studio.autofill,
              '/api/aesthetic': studio.aesthetic, '/api/preference': studio.preference}
    if albums:
        writes.update({
            '/api/albums/choose': albums.choose,
            '/api/albums/scan': lambda data: albums.launch('scan', data.get('path'), library_id=data.get('library'),
                                                          refresh=data.get('refresh') is True),
            '/api/albums/export': lambda data: albums.launch('export', data['library']),
        })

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

        def send_image(self, data, content_type, cache):
            self.send_response(200)
            self.send_header('Content-Type', content_type)
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', cache)
            self.end_headers()
            self.wfile.write(data)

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
                    batch_view = parse_qs(urlsplit(self.path).query).get('view') == ['batches']
                    self.send_json(dict(studio.project_payload(batches=batch_view),
                                        project_key=studio.project_key,
                                        albums_available=bool(albums and albums.roots)))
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
                    query = parse_qs(urlsplit(self.path).query)
                    crop = [int(value) for value in query['box'][0].split(',')] if 'box' in query else None
                    data = albums.preview(int(parts[1]), parts[2],
                                          requested_version=query.get('v', [None])[0], requested_box=crop)
                    self.send_image(data, 'image/jpeg', 'no-store')
                elif parts == ['batches']:
                    self.file(WEB / 'batches' / 'index.html')
                elif parts == ['batches', 'THIRD-PARTY.txt']:
                    self.file(WEB / 'batches' / 'THIRD-PARTY.txt')
                elif len(parts) == 3 and parts[:2] == ['batches', 'assets']:
                    if not re.fullmatch(r'[\w.-]+\.(?:js|css|svg)', parts[2]):
                        raise KeyError('Unknown batch asset')
                    self.file(WEB / 'batches' / 'assets' / parts[2])
                elif len(parts) == 3 and parts[0] in {'media', 'thumb'}:
                    item = studio.items[parts[1]]
                    value = item['image'] if parts[2] == 'output' else item['references'][int(parts[2])]['image']
                    path = studio.asset(value)
                    expected = item.get('image_sha256') if parts[2] == 'output' else None
                    if expected is not None and not isinstance(expected, str):
                        raise ReviewConflict('样片图像指纹无效，请核对导入记录')
                    if parts[0] == 'thumb':
                        stat = path.stat()
                        data = thumb_jpeg(str(path), file_version(stat), stat.st_size, THUMB, expected)
                        if data is not None:
                            self.send_image(data, 'image/jpeg', 'private, max-age=300')
                            return
                    if expected:
                        self.send_image(checked_image(path, expected), mimetypes.guess_type(path)[0], 'private, max-age=120')
                    else:
                        self.file(path, cache='private, max-age=120')
                else:
                    target = {'': 'index.html', 'app.js': 'app.js', 'style.css': 'style.css', 'albums': 'albums.html',
                              'albums.js': 'albums.js', 'albums.css': 'albums.css', 'ui.js': 'ui.js', 'ui.css': 'ui.css',
                              'icons.svg': 'icons.svg'}.get('/'.join(parts))
                    if target is None:
                        raise KeyError('Unknown static path')
                    self.file(WEB / target)
            except (BrokenPipeError, ConnectionResetError):
                # Moving to another sample can cancel an in-flight browser request.
                pass
            except ReviewConflict as exc:
                self.send_json({'error': str(exc)}, 409)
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
                action = writes.get(self.path)
                if action is None:
                    self.send_json({'error': '未知接口'}, 404)
                    return
                # The header also binds immutable, previously saved request bodies to their project.
                scopes = []
                if 'project_key' in body:
                    scopes.append(body['project_key'])
                if 'X-Review-Project' in self.headers:
                    scopes.extend(self.headers.get_all('X-Review-Project'))
                if not scopes or any(key != studio.project_key for key in scopes):
                    self.send_json({'error': '页面与当前项目不一致。请切回原项目后重试，或打开当前项目。',
                                    'code': 'project_changed'}, 409)
                    return
                self.send_json(action(body))
            except ReasonConflict as exc:
                self.send_json({'error': str(exc), 'current': exc.result}, 409)
            except ReviewConflict as exc:
                self.send_json({'error': str(exc)}, 409)
            except sqlite3.Error:
                if self.path not in {'/api/rating', '/api/undo', '/api/autofill', '/api/aesthetic', '/api/preference'}:
                    raise
                self.send_json({'error': '数据库未能保存本次操作，请重试'}, 503)
            except (KeyError, ValueError, TypeError, OSError) as exc:
                self.send_json({'error': str(exc)}, 400)

    return Handler


def default_project(directory):
    for candidate in (directory, directory / '.local' / 'review'):
        if (candidate / 'project.json').is_file():
            return candidate
    demo = directory / '.local' / 'demo'
    if (demo / 'project.json').is_file():
        return demo
    if demo.exists():
        raise ValueError(f'{demo} 中没有 project.json。请用 --project 指定评审项目。')
    from examples.make_demo import make_demo
    demo.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=demo.parent) as tmp:
        prepared = Path(tmp) / 'demo'
        make_demo(prepared)
        try:
            prepared.rename(demo)
        except OSError:
            if not (demo / 'project.json').is_file():
                raise
    return demo


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', type=Path, help='Project directory (defaults to this directory, .local/review or the built-in demo)')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--album-root', action='append', default=[], help='Allowed library directory; repeat as needed')
    parser.add_argument('--album-model', help='Local SCRFD 10G ONNX checkpoint')
    parser.add_argument('--recheck-rate', type=float, default=0.0,
                        help='Deterministic share of judged items sampled for a blind re-check (0 disables)')
    parser.add_argument('--recheck-seed', default='recheck-v1')
    args = parser.parse_args()
    try:
        project = args.project or default_project(Path.cwd())
        studio = Studio(project, recheck_rate=args.recheck_rate, recheck_seed=args.recheck_seed)
        server = ThreadingHTTPServer(('127.0.0.1', args.port), handler(studio, Albums(studio.project, args.album_root, args.album_model)))
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(1, f'无法打开评审台。{error}\n')
    with server:
        print(f'http://127.0.0.1:{server.server_port} · {studio.title} · {len(studio.items)} 张 · {studio.project}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
