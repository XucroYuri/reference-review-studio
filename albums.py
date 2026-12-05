"""Persistent album indexing, square crop previews, and reviewed dataset export."""
from contextlib import closing, contextmanager
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
import json
import math
import os
import re
from pathlib import Path
import shutil
import sqlite3
from threading import BoundedSemaphore, Lock, Thread
from uuid import uuid4

EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp', '.bmp', '.avif'}
REASONS = {'no_face': '未检出可用人脸', 'multiple': '多张人脸，需确认主体',
           'clipped': '头部或胸肩可能不完整', 'blur': '面部清晰度偏低',
           'geometry': '人脸关键点异常，需人工确认', 'unreadable': '图片无法解码'}


def square_crop(width, height, bbox):
    x1, y1, x2, y2 = bbox
    fw, fh = x2 - x1, y2 - y1
    if min(fw, fh) < 1:
        raise ValueError('Invalid face box')
    desired = math.ceil(max(fw * 2.15, fh * 2.35))
    side = min(desired, width, height)
    head_top = y1 - .42 * fh
    left = max(0, min(width - side, round((x1 + x2 - side) / 2)))
    top = max(0, min(height - side, round(y1 - .52 * fh)))
    box = (left, top, side)
    clipped = head_top < 0 or y2 + .7 * fh > top + side or desired > min(width, height)
    return box, clipped


def inspect(path, detector, blur_threshold):
    import cv2
    import numpy as np
    from PIL import Image, ImageOps

    with Image.open(path) as source:
        orientation = source.getexif().get(274, 1)
        width, height = source.size[::-1] if orientation in (5, 6, 7, 8) else source.size
        source.draft('RGB', (1024, 1024))
        image = ImageOps.exif_transpose(source)
        image.thumbnail((1024, 1024))
        bgr = cv2.cvtColor(np.asarray(image.convert('RGB')), cv2.COLOR_RGB2BGR)
    faces = sorted(detector.detect(bgr), key=lambda f: (f['bbox'][2]-f['bbox'][0])*(f['bbox'][3]-f['bbox'][1]), reverse=True)
    if not faces:
        return width, height, None, 'no_face', None
    face = faces[0]
    x1,y1,x2,y2 = face['bbox']
    box, clipped = square_crop(width, height, [x1*width/image.width, y1*height/image.height,
                                               x2*width/image.width, y2*height/image.height])
    patch = bgr[max(0,int(y1)):math.ceil(y2), max(0,int(x1)):math.ceil(x2)]
    sharpness = round(float(cv2.Laplacian(cv2.cvtColor(cv2.resize(patch, (112,112)), cv2.COLOR_BGR2GRAY), cv2.CV_64F).var()), 1)
    eye_a, eye_b, _, mouth_a, mouth_b = face['kps']
    eye_center = (eye_a[1] + eye_b[1]) / 2
    mouth_center = (mouth_a[1] + mouth_b[1]) / 2
    geometry = math.dist(eye_a, eye_b) < .08*(x2-x1) or mouth_center <= eye_center
    reason = ('multiple' if len(faces) > 1 else 'geometry' if geometry else 'clipped' if clipped
              else 'blur' if sharpness < blur_threshold else '')
    return width, height, box, reason, sharpness


class Albums:
    def __init__(self, project, roots=(), model=None):
        self.project = project
        self.project_key = sha256(str(project.resolve()).encode()).hexdigest()[:20]
        self.roots = tuple(Path(p).expanduser().resolve(strict=True) for p in roots)
        if any(not p.is_dir() for p in self.roots):
            raise ValueError('Album roots must be directories')
        self.model = Path(model).expanduser().resolve() if model else None
        self.detector = None
        self.lock = Lock()
        self.preview_limit = BoundedSemaphore(3)
        self.db = project/'albums.sqlite3'
        self.export_root = project/'training-exports'
        with self.connect() as conn:
            conn.execute('PRAGMA journal_mode=WAL')
            conn.executescript('''
                CREATE TABLE IF NOT EXISTS libraries(id TEXT PRIMARY KEY, path TEXT UNIQUE, name TEXT);
                CREATE TABLE IF NOT EXISTS photos(
                    id INTEGER PRIMARY KEY, library TEXT, relative TEXT, album TEXT, modified INTEGER, size INTEGER,
                    token TEXT, indexed INTEGER DEFAULT 0, width INTEGER, height INTEGER, box TEXT, reason TEXT,
                    sharpness REAL, override_box TEXT, visibility TEXT DEFAULT 'auto',
                    crop_pick INTEGER DEFAULT 0, full_pick INTEGER DEFAULT 0, note TEXT DEFAULT '',
                    UNIQUE(library,relative));
                CREATE INDEX IF NOT EXISTS photo_albums ON photos(library,album,indexed,relative);
                CREATE TABLE IF NOT EXISTS album_requests (
                    request_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, result TEXT NOT NULL);

                CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, library TEXT, kind TEXT, state TEXT,
                    done INTEGER DEFAULT 0, total INTEGER DEFAULT 0, detail TEXT DEFAULT '');
            ''')
            conn.execute("UPDATE jobs SET state='interrupted',detail='服务中断，可重新扫描或导出' WHERE state IN ('discovering','processing','exporting')")

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.db, timeout=15)) as conn, conn:
            conn.row_factory = sqlite3.Row
            yield conn

    def allowed(self, value):
        path = Path(value).expanduser().resolve()
        if not any(path.is_relative_to(root) for root in self.roots):
            raise ValueError('目录不在启动时授权的图库范围内')
        return path

    def browse(self, value=None):
        if not value:
            return {'directories': [{'name': p.name or str(p), 'path': str(p)} for p in self.roots], 'path': '', 'parent': None}
        root = self.allowed(value)
        entries = sorted(({'name': p.name, 'path': str(p)} for p in root.iterdir()
                          if not p.name.startswith('.') and not p.is_symlink() and p.is_dir()), key=lambda r:r['name'].casefold())
        return {'directories': entries[:500], 'truncated': len(entries)>500, 'path': str(root),
                'parent': str(root.parent) if any(root.parent.is_relative_to(r) for r in self.roots) else ''}

    def overview(self):
        with self.connect() as c:
            libraries = [dict(r) for r in c.execute('SELECT id,name FROM libraries ORDER BY name')]
            jobs = [dict(r) for r in c.execute('''SELECT id,library,kind,state,done,total,detail FROM jobs
                WHERE rowid IN (SELECT MAX(rowid) FROM jobs GROUP BY library,kind) ORDER BY rowid DESC''')]
        return dict(project_key=self.project_key, libraries=libraries, jobs=jobs, roots_count=len(self.roots),
                    model_ready=bool(self.model and self.model.is_file()))

    def launch(self, kind, library, library_id=None, **options):
        with self.lock, self.connect() as conn:
            if conn.execute("SELECT 1 FROM jobs WHERE state IN ('discovering','processing','exporting')").fetchone():
                raise ValueError('有预处理或导出正在进行')
            if kind == 'scan':
                if not (self.model and self.model.is_file()):
                    raise ValueError('请先用 --album-model 指定 SCRFD 10G ONNX 文件')
                if library_id is not None:
                    existing = conn.execute('SELECT path FROM libraries WHERE id=?',(library_id,)).fetchone()
                    if not existing:
                        raise ValueError('图库不存在')
                    library = existing['path']
                root = self.allowed(library)
                if not root.is_dir():
                    raise ValueError('请选择存在的图库目录')
                library = sha256(os.fsencode(root)).hexdigest()[:24]
                conn.execute('INSERT OR IGNORE INTO libraries VALUES(?,?,?)', (library, str(root), root.name))
            else:
                row = conn.execute('SELECT path FROM libraries WHERE id=?',(library,)).fetchone()
                if not row:
                    raise ValueError('图库不存在')
                root = self.allowed(row['path'])
            job = uuid4().hex[:12]
            conn.execute('INSERT INTO jobs(id,library,kind,state) VALUES(?,?,?,?)',
                         (job,library,kind,'discovering' if kind=='scan' else 'exporting'))
        Thread(target=self.run, args=(kind,job,library,root,options), daemon=True).start()
        return dict(job=job, library=library)

    def progress(self, job, state, done, total, detail=''):
        with self.connect() as conn:
            conn.execute('UPDATE jobs SET state=?,done=?,total=?,detail=? WHERE id=?',(state,done,total,detail,job))

    def run(self, kind, job, library, root, options):
        try:
            if kind == 'scan':
                self.scan(job,library,root,**options)
            else:
                self.export(job,library,root)
        except Exception as exc:
            with self.connect() as conn:
                conn.execute("UPDATE jobs SET state='failed',detail=? WHERE id=?", (str(exc)[:500],job))

    def scan(self, job, library, root, blur=55.0, refresh=False):
        from album_detector import SCRFD

        if self.detector is None:
            self.detector = SCRFD(self.model)
        total = 0
        pending = []
        def record(rows):
            with self.connect() as conn:
                conn.executemany('''INSERT INTO photos(library,relative,album,modified,size,token) VALUES(?,?,?,?,?,?)
                    ON CONFLICT(library,relative) DO UPDATE SET token=excluded.token,modified=excluded.modified,size=excluded.size,
                    indexed=CASE WHEN photos.modified=excluded.modified AND photos.size=excluded.size AND NOT ? THEN photos.indexed ELSE 0 END,
                    override_box=CASE WHEN photos.modified=excluded.modified AND photos.size=excluded.size THEN photos.override_box ELSE NULL END,
                    crop_pick=CASE WHEN photos.modified=excluded.modified AND photos.size=excluded.size THEN photos.crop_pick ELSE 0 END,
                    full_pick=CASE WHEN photos.modified=excluded.modified AND photos.size=excluded.size THEN photos.full_pick ELSE 0 END''',
                    [(*row, refresh) for row in rows])
        def fail_walk(exc):
            raise exc
        for directory, children, names in os.walk(root, onerror=fail_walk):
            children[:] = sorted(n for n in children if not n.startswith('.') and not (Path(directory)/n).is_symlink())
            for name in sorted(names):
                p = Path(directory)/name
                if name.startswith('.') or p.suffix.lower() not in EXTENSIONS or p.is_symlink():
                    continue
                st = p.stat()
                rel = p.relative_to(root)
                pending.append((library,str(rel),str(rel.parent),st.st_mtime_ns,st.st_size,job))
                total += 1
                if len(pending)>=256:
                    record(pending); pending.clear()
                    self.progress(job,'discovering',total,0)
        record(pending)
        with self.connect() as conn:
            conn.execute('UPDATE photos SET token=NULL WHERE library=? AND token<>?',(library,job))
            done = conn.execute('SELECT COUNT(*) FROM photos WHERE library=? AND token=? AND indexed=1',(library,job)).fetchone()[0]
        self.progress(job,'processing',done,total)
        while True:
            with self.connect() as conn:
                rows = conn.execute('SELECT id,relative FROM photos WHERE library=? AND token=? AND indexed=0 LIMIT 24',(library,job)).fetchall()
            if not rows:
                break
            results=[]
            for row in rows:
                path = self.file_in(root,row['relative'])
                try:
                    w,h,box,reason,sharp = inspect(path,self.detector,blur)
                except (OSError,ValueError):
                    w,h,box,reason,sharp = None,None,None,'unreadable',None
                results.append((w,h,json.dumps(box),reason,sharp,row['id']))
            with self.connect() as conn:
                conn.executemany('UPDATE photos SET width=?,height=?,box=?,reason=?,sharpness=?,indexed=1 WHERE id=?',results)
            done += len(rows)
            self.progress(job,'processing',done,total)
        self.progress(job,'ready',done,total)

    @staticmethod
    def file_in(root, relative):
        path = (root/relative).resolve()
        if not path.is_relative_to(root) or path.suffix.lower() not in EXTENSIONS:
            raise ValueError('图片不在所选图库内')
        return path

    def album_list(self, library):
        with self.connect() as conn:
            return [dict(r) for r in conn.execute('''SELECT album,COUNT(*) total,SUM(indexed) ready,
                 SUM((crop_pick OR full_pick) AND indexed) picked,
                 SUM(crop_pick AND indexed) crop_picked, SUM(full_pick AND indexed) full_picked,
                 SUM((crop_pick OR full_pick) AND indexed AND
                     (visibility='hide' OR (visibility='auto' AND reason<>''))) folded_picked FROM photos
                 WHERE library=? AND token IS NOT NULL GROUP BY album ORDER BY album COLLATE NOCASE''',(library,))]

    def page(self, library, album, page, hidden):
        clause = "(visibility='hide' OR (visibility='auto' AND reason<>''))"
        base = 'FROM photos WHERE library=? AND album=? AND token IS NOT NULL AND indexed=1 AND '
        args = (library,album)
        with self.connect() as conn:
            counts = [conn.execute('SELECT COUNT(*) '+base+c,args).fetchone()[0] for c in ('NOT '+clause,clause)]
            rows = conn.execute('SELECT id,relative,width,height,box,override_box,reason,sharpness,visibility,crop_pick,full_pick,note,modified,size '+base+
                                (clause if hidden else 'NOT '+clause)+' ORDER BY relative COLLATE NOCASE LIMIT 12 OFFSET ?',(*args,page*12))
            results = [dict(r) for r in rows]
        for row in results:
            row['auto_box'] = json.loads(row['box'] or 'null')
            override = row.pop('override_box')
            row['manual_crop'] = override is not None
            row['box'] = json.loads(override) if override else row['auto_box']
            row['media_version'] = f"{row.pop('modified'):x}-{row.pop('size'):x}"
            row['reason_label']=REASONS.get(row['reason'],'')
        return dict(items=results,visible=counts[0],hidden=counts[1],page_size=12)

    def row(self, key):
        with self.connect() as conn:
            row = conn.execute('''SELECT photos.*, libraries.path FROM photos JOIN libraries ON photos.library=libraries.id
                WHERE photos.id=? AND token IS NOT NULL AND indexed=1''',(key,)).fetchone()
        if not row:
            raise FileNotFoundError(key)
        return row

    def choose(self, data):
        if 'project_key' in data:
            if data['project_key'] != self.project_key:
                raise ValueError('当前地址已切换项目，请刷新页面。草稿仍保留在原项目')
            # Scope the write without changing fingerprints for existing receipts.
            data = {key: value for key, value in data.items() if key != 'project_key'}
        token = data.get('request_id')
        if token is not None and (not isinstance(token, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', token)):
            raise ValueError('无效的重试标识')
        fingerprint = sha256(json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
        with self.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT * FROM photos WHERE id=? AND token IS NOT NULL AND indexed=1',
                               (data['id'],)).fetchone()
            if not row:
                raise ValueError('图片尚未完成预处理')
            version = f"{row['modified']:x}-{row['size']:x}"
            moving = 'expected_visibility' in data
            move_conflict = '图片的折叠状态已在其他页面更新，请重新检查照片'
            if moving and (data.keys() - {'id', 'request_id', 'media_version', 'visibility', 'expected_visibility'}
                           or 'visibility' not in data or data['expected_visibility'] not in ('auto', 'show', 'hide')):
                raise ValueError('无效的移图请求')

            def receipt_state(current):
                if moving:
                    return dict(media_version=version, visibility=current['visibility'])
                return dict(media_version=version,
                            manual=bool(current['override_box']),
                            box=json.loads(current['override_box'] or current['box'] or 'null'),
                            crop_pick=bool(current['crop_pick']))
            if token is not None:
                receipt = conn.execute('SELECT fingerprint,result FROM album_requests WHERE request_id=?', (token,)).fetchone()
                if receipt:
                    if receipt['fingerprint'] != fingerprint:
                        raise ValueError('重试标识已用于不同操作')
                    if receipt_state(row) != json.loads(receipt['result']):
                        raise ValueError(move_conflict if moving else '方裁或选择已在其他页面更新，请重新打开照片')
                    return dict(saved=True, replayed=True)
            if 'media_version' in data and data['media_version'] != version:
                raise ValueError('原图已更新，请重新打开这张照片')
            if moving and data['expected_visibility'] != row['visibility']:
                raise ValueError(move_conflict)
            if 'expected_crop' in data:
                expected = data['expected_crop']
                if not isinstance(expected, dict) or type(expected.get('manual')) is not bool or 'box' not in expected:
                    raise ValueError('方裁状态无效，请重新打开照片')
                current = json.loads(row['override_box'] or row['box'] or 'null')
                if (expected['manual'] != bool(row['override_box']) or expected['box'] != current
                        or ('crop_pick' in expected and (type(expected['crop_pick']) is not bool
                                                         or expected['crop_pick'] != bool(row['crop_pick'])))):
                    raise ValueError('方裁或选择已在其他页面更新，请重新打开照片')
            note=data.get('note',row['note'])
            vis=data.get('visibility',row['visibility'])
            crop=data.get('crop_pick',bool(row['crop_pick']))
            full=data.get('full_pick',bool(row['full_pick']))
            box=data.get('box',json.loads(row['override_box'] or 'null'))
            if type(crop) is not bool or type(full) is not bool or not isinstance(note,str) or len(note)>4000 or vis not in ('auto','show','hide'):
                raise ValueError('无效标注')
            if not row['width'] and (crop or full or box is not None):
                raise ValueError('无法读取的图片不能纳入训练集')
            if box is not None:
                if not isinstance(box,list) or len(box)!=3 or any(type(v) is not int for v in box):
                    raise ValueError('方裁需要整数 x、y 和边长')
                x,y,side=box
                if min(x,y)<0 or side<16 or x+side>row['width'] or y+side>row['height']:
                    raise ValueError('方裁超出原图范围')
            if crop and box is None and json.loads(row['box'] or 'null') is None:
                raise ValueError('先设置方裁范围')
            conn.execute('UPDATE photos SET override_box=?,visibility=?,crop_pick=?,full_pick=?,note=? WHERE id=?',
                             (json.dumps(box) if box is not None else None,vis,crop,full,note,row['id']))
            if token is not None:
                saved = conn.execute('SELECT * FROM photos WHERE id=?', (row['id'],)).fetchone()
                conn.execute('INSERT INTO album_requests(request_id,fingerprint,result) VALUES(?,?,?)',
                             (token, fingerprint, json.dumps(receipt_state(saved), ensure_ascii=False)))
            return dict(saved=True, replayed=False)

    def preview(self, key, mode, requested_version=None, requested_box=None):
        row = self.row(key)
        path = self.file_in(self.allowed(row['path']),row['relative'])
        stat = path.stat()
        box = json.loads(row['override_box'] or row['box'] or 'null')
        if mode not in ('crop','full','detail') or (mode=='crop' and not box) or not row['width']:
            raise FileNotFoundError(mode)
        if stat.st_mtime_ns != row['modified'] or stat.st_size != row['size']:
            raise FileNotFoundError('源图已变化，请重新扫描')
        if requested_version is not None and requested_version != f"{row['modified']:x}-{row['size']:x}":
            raise FileNotFoundError('源图版本已变化，请刷新')
        if requested_box is not None and (mode != 'crop' or requested_box != box):
            raise FileNotFoundError('方裁已变化，请刷新')
        with self.preview_limit:
            return preview_jpeg(path,stat.st_mtime_ns,stat.st_size,tuple(box) if mode=='crop' else (),
                                row['width'],row['height'],1400 if mode=='detail' else 520)

    def export(self, job, library, root):
        from datetime import datetime, timezone
        from PIL import Image,ImageOps

        def digest(path):
            return sha256(path.read_bytes()).hexdigest()

        with self.connect() as conn:
            rows = conn.execute('''SELECT * FROM photos WHERE library=? AND token IS NOT NULL AND indexed=1
                                 AND (crop_pick OR full_pick) ORDER BY relative''',(library,)).fetchall()
        if not rows:
            raise ValueError('请先选择要导出的原图或方裁')
        self.export_root.mkdir(exist_ok=True)
        stage = self.export_root/f'.partial-{job}'
        stage.mkdir()
        for sub in ('crop','original'):
            (stage/sub).mkdir()
        self.progress(job,'exporting',0,len(rows))
        try:
            with (stage/'manifest.jsonl').open('w',encoding='utf-8') as stream:
                for index,row in enumerate(rows,1):
                    path = self.file_in(root,row['relative'])
                    stat = path.stat()
                    if stat.st_mtime_ns!=row['modified'] or stat.st_size!=row['size']:
                        raise ValueError(f'源图已变化，请重新扫描：{row["relative"]}')
                    original = path.read_bytes()
                    source_hash = sha256(original).hexdigest()
                    box=json.loads(row['override_box'] or row['box'] or 'null')
                    prefix=f'{index:05d}'
                    record=dict(schema=2, source=row['relative'], album=row['album'], crop=box, note=row['note'],
                        source_bytes=len(original), source_sha256=source_hash,
                        width=row['width'], height=row['height'], reason=row['reason'], sharpness=row['sharpness'],
                        override=bool(row['override_box']),
                        output_crop=None, output_crop_sha256=None,
                        output_original=None, output_original_sha256=None)
                    if row['crop_pick']:
                        x,y,side=box
                        crop_path=stage/'crop'/f'{prefix}.png'
                        with Image.open(BytesIO(original)) as source:
                            ImageOps.exif_transpose(source).crop((x,y,x+side,y+side)).convert('RGB').save(crop_path)
                        record['output_crop']=f'crop/{prefix}.png'
                        record['output_crop_sha256']=digest(crop_path)
                    if row['full_pick']:
                        original_path=stage/'original'/f'{prefix}{path.suffix.lower()}'
                        original_path.write_bytes(original)
                        shutil.copystat(path, original_path)
                        record['output_original']=f'original/{prefix}{path.suffix.lower()}'
                        record['output_original_sha256']=digest(original_path)
                        if record['output_original_sha256'] != record['source_sha256']:
                            raise ValueError(f'复制时原图发生变化，请重新扫描：{row["relative"]}')
                    after = path.stat()
                    if (after.st_mtime_ns, after.st_size) != (row['modified'], row['size']):
                        raise ValueError(f'导出时原图发生变化，请重新扫描：{row["relative"]}')
                    stream.write(json.dumps(record,ensure_ascii=False)+'\n')
                    if index%12==0:
                        self.progress(job,'exporting',index,len(rows))
            destination=self.export_root/f'dataset-{job}'
            written=[json.loads(line) for line in (stage/'manifest.jsonl').read_text(encoding='utf-8').splitlines() if line]
            if len(written)!=len(rows) or any(not (stage/p).is_file()
                    for record in written for p in (record['output_crop'],record['output_original']) if p):
                raise ValueError('导出清单校验失败，请重试')
            summary=dict(schema=2, job=job, library=library, root=str(root), created=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                selected=len(rows), crops=sum(1 for r in written if r['output_crop']),
                originals=sum(1 for r in written if r['output_original']))
            (stage/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
            # Hashing large originals should not hold the write lock while the user works.
            for row, record in zip(rows, written):
                source_path = self.file_in(root, row['relative'])
                if digest(source_path) != record['source_sha256']:
                    raise ValueError(f'导出期间原图发生变化，请重新扫描：{row["relative"]}')
            # Publish only the exact selection and annotations that the export used.
            with self.connect() as conn:
                conn.execute('BEGIN IMMEDIATE')
                current = conn.execute('''SELECT * FROM photos WHERE library=? AND token IS NOT NULL AND indexed=1
                                         AND (crop_pick OR full_pick) ORDER BY relative''', (library,)).fetchall()
                fields = ('id', 'relative', 'album', 'modified', 'size', 'width', 'height', 'box',
                          'override_box', 'crop_pick', 'full_pick', 'note', 'reason', 'sharpness')
                if ([tuple(row[key] for key in fields) for row in current]
                        != [tuple(row[key] for key in fields) for row in rows]):
                    raise ValueError('导出期间选择或方裁发生变化，请重新导出')
                for row in current:
                    stat = self.file_in(root, row['relative']).stat()
                    if (stat.st_mtime_ns, stat.st_size) != (row['modified'], row['size']):
                        raise ValueError(f'导出期间原图发生变化，请重新扫描：{row["relative"]}')
                stage.rename(destination)
        except Exception:
            shutil.rmtree(stage, ignore_errors=True)
            raise
        self.progress(job,'ready',len(rows),len(rows),str(destination))


@lru_cache(maxsize=64)
def preview_jpeg(path, modified, size, box, width, height, cap):
    from PIL import Image, ImageOps

    with Image.open(path) as source:
        source.draft('RGB',(cap,cap))
        image=ImageOps.exif_transpose(source)
        if box:
            x,y,side=box
            sx,sy=image.width/width,image.height/height
            image=image.crop((round(x*sx),round(y*sy),round((x+side)*sx),round((y+side)*sy)))
        image.thumbnail((cap,cap))
        out=BytesIO();image.convert('RGB').save(out,format='JPEG',quality=86)
    return out.getvalue()
