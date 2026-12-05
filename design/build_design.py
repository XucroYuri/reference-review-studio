#!/usr/bin/env python3
"""Build editable Penpot v3 boards and SVG wireframes from the same layouts."""

import argparse
from dataclasses import dataclass, field
from html import escape
import json
from pathlib import Path
import re
from uuid import UUID, uuid5
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


HERE = Path(__file__).resolve().parent
ROOT_ID = str(UUID(int=0))
NAMESPACE = UUID('5b5efd79-085c-478b-bebf-073c276bebdd')
TITLE = '角色评审台 · 交互原型'
WIDTH, HEIGHT = 1280, 820
FONT = 'Noto Sans CJK SC'
FEATURES = ['components/v2', 'design-tokens/v1', 'fdata/path-data',
            'fdata/shape-data-type', 'layout/grid', 'variants/v1']
MATRIX = dict(a=1.0, b=0.0, c=0.0, d=1.0, e=0.0, f=0.0)
PHOTOS = {'portrait-0': (540, 810), 'portrait-1': (540, 810), 'portrait-2': (540, 810),
          'crop-0': (376, 376), 'crop-1': (376, 376), 'crop-2': (376, 376)}
PREFERENCES = [('很像', '喜欢'), ('有些像', '不喜欢'), ('有点儿像', '可选'),
               ('不够像', '不喜欢'), ('完全不像', '很不喜欢')]
REASONS = ['显老', '表情改变', '皱纹/肤质', '妆造/风格', '其他']
SAMPLES = [
    ('庭院 · 全身', 'portrait-0'),
    ('石阶 · 全身', 'portrait-1'),
    ('门廊 · 半身', 'portrait-2'),
]


def uid(name):
    return str(uuid5(NAMESPACE, name))


def read_themes():
    css = (HERE.parent / 'web/ui.css').read_text(encoding='utf-8')
    names = ['bg', 'ink', 'surface', 'surface-solid', 'surface-raised', 'accent',
             'accent-soft', 'contrast-action', 'stage', 'hairline', 'muted', 'yes']
    themes = {}
    for theme, selector in [('light', ':root'), ('dark', ":root[data-color='dark']")]:
        declarations = re.search(re.escape(selector) + r'\s*{([^}]+)}', css).group(1)
        tokens = dict(re.findall(r'--([\w-]+)\s*:\s*(#[0-9a-fA-F]{3,6})\s*;', declarations))
        themes[theme] = {name: tokens[name].upper() for name in names}
        for name, value in themes[theme].items():
            if len(value) == 4:
                themes[theme][name] = '#' + ''.join(char * 2 for char in value[1:])
    themes['wire'] = dict(themes['light'], bg='#FFFFFF', ink='#262626', stage='#E9E9E9',
                          hairline='#A7A7A7', accent='#343434', **{'accent-soft': '#E4E4E4'})
    return themes


@dataclass
class Board:
    key: str
    title: str
    colors: dict
    width: int = WIDTH
    height: int = HEIGHT
    wire: bool = False
    overlay: bool = False
    items: list = field(default_factory=list)

    def __getitem__(self, name):
        return self.colors[name]

    def add(self, kind, label, x, y, width, height, **style):
        self.items.append(dict(kind=kind, label=label, box=(x, y, width, height), **style))

    def rect(self, label, x, y, w, h, fill=None, line=None, radius=0, target=None, alpha=1):
        self.add('rect', label, x, y, w, h, fill=fill, line=line, radius=radius,
                 target=target, alpha=alpha)

    def text(self, text, x, y, w, size=14, color=None, weight=400, align='left'):
        self.add('text', text, x, y, w, round(size * 1.5), size=size,
                 color=color or self['ink'], weight=weight, align=align)

    def rule(self, x, y, w):
        self.rect('分隔线', x, y, w, 1, self['hairline'])

    def button(self, label, x, y, w, h=44, target=None, state='default', detail=None, key=None):
        fill = {'default': self['surface'], 'quiet': self['bg'], 'disabled': self['bg'],
                'selected': self['accent-soft'], 'primary': self['accent']}[state]
        text = {'primary': self['contrast-action'], 'disabled': self['muted'],
                'selected': self['accent'], 'quiet': self['muted']}.get(state, self['ink'])
        line = self['accent'] if state in ('selected', 'primary') else self['hairline']
        if state == 'quiet':
            line = None
        self.rect(label, x, y, w, h, fill, line, 10)
        if key:
            self.rect('键位', x + 12, y + (h - 23) / 2, 23, 23, self['surface-raised'], line, 5)
            self.text(key, x + 12, y + (h - 17) / 2, 23, 12, self['muted'], align='center')
        if detail:
            self.text(label, x + 43, y + 9, w - 50, 14, text, 600)
            self.text(detail, x + 43, y + 29, w - 50, 12, self['muted'])
        else:
            if key:
                self.text(label, x + 43, y + (h - 20) / 2, w - 48, 14, text, 550)
            else:
                self.text(label, x + 4, y + (h - 20) / 2, w - 8, 14, text, 550, 'center')
        if target:
            # Place the interactive shape above the text so the whole control activates.
            self.hit(label, x, y, w, h, target)

    def hit(self, label, x, y, w, h, target):
        self.rect('点击 · ' + label, x, y, w, h, '#FFFFFF', radius=8, target=target, alpha=0)

    def photo(self, name, x, y, w, h, asset):
        self.rect(name + ' · 底板', x, y, w, h, self['stage'], self['hairline'], 12)
        iw, ih = PHOTOS[asset]
        scale = min(w / iw, h / ih)
        iw, ih = round(iw * scale), round(ih * scale)
        left, top = x + (w - iw) / 2, y + (h - ih) / 2
        if self.wire:
            self.rect('图像边界', left, top, iw, ih, '#D8D8D8', '#ADADAD', 2)
            self.text(name, left + 4, top + (ih - 22) / 2, iw - 8, 14, align='center')
        else:
            self.add('image', name, left, top, iw, ih, asset=asset)


def desktop_header(board, section, prefix):
    board.rect('工作台导航', 0, 0, WIDTH, 58, board['surface'])
    for index, (label, view) in enumerate([('样片评审', 'review-0'), ('原图相册', 'album')]):
        state = 'selected' if section == index else 'quiet'
        board.button(label, 20 + 108 * index, 7, 104, target=f'{prefix}{view}' if section != index else None,
                     state=state)
    board.text('合成肖像演示', 300, 19, 680, 14, board['muted'], align='center')
    if section == 0:
        board.button('搜索', 1006, 7, 72, target=overlay(prefix, 'search', 'center'), state='quiet')
        board.button('队列', 1082, 7, 72, target=overlay(prefix, 'queue', 'top-left'), state='quiet')
        board.button('筛选与设置', 1158, 7, 102, target=overlay(prefix, 'settings', 'top-right'), state='quiet')
    board.rule(0, 57, WIDTH)


def overlay(prefix, target, position):
    return ('overlay', prefix + target, position)


def review(board, prefix, sample=0, status=None, judged=None):
    desktop_header(board, 0, prefix)
    title, asset = SAMPLES[sample]
    board.text('虚构角色 · 室外光线', 24, 68, 350, 12, board['muted'])
    board.text(title, 24, 89, 700, 26, weight=650)
    board.photo('样片 · 完整画幅', 24, 133, 610, 478, asset)
    board.photo('参考图 · 完整画幅', 646, 133, 610, 478, 'portrait-2')
    for label, left in [('样片', 36), ('参考图', 658)]:
        board.rect('图像标签', left, 566, 72, 31, board['surface-solid'], board['hairline'], 7)
        board.text(label, left + 9, 573, 54, 12, board['muted'])
    board.button('上一张', 24, 619, 82, target=f'{prefix}review-{sample - 1}' if sample else None, state='quiet' if sample else 'disabled')
    board.text(f'{sample + 1} / 3', 111, 631, 49, 14, board['muted'], align='center')
    board.button('下一张', 166, 619, 82, target=f'{prefix}review-{sample + 1}' if sample < 2 else None, state='quiet' if sample < 2 else 'disabled')
    board.button('维度', 1094, 619, 74, target=overlay(prefix, 'dimensions', 'bottom-center'), state='quiet')
    board.button('详情', 1176, 619, 80, target=overlay(prefix, 'details', 'top-right'), state='quiet')
    board.rule(0, 672, WIDTH)
    undo = f'{prefix}saved-{judged}' if status == 'reason' else f'{prefix}review-{judged}'
    if status:
        board.button('撤销', 914, 680, 76, target=undo)
        text = {'saved': f'已保存偏好 2 · {SAMPLES[judged][0]}', 'reason': '已补充原因',
                'dimension': '已保存维度评分'}[status]
        board.rect('保存反馈', 278, 678, 424, 45, board['surface-solid'], board['hairline'], 10)
        board.text(text, 290, 690, 250, 14, board['yes'], 600)
        if status == 'saved':
            board.button('补充原因', 586, 679, 113, target=overlay(prefix, f'reason-{judged}', 'bottom-center'),
                         state='selected')
    for index, (label, detail) in enumerate(PREFERENCES, 1):
        target = f'{prefix}saved-{sample}' if index == 2 else overlay(prefix, f'preferred-{index}', 'bottom-center')
        board.button(label, 278 + (index - 1) * 145, 730, 138, 54, target,
                     detail=detail, key=str(index))
    accounted = int(status is not None)
    board.rect('评审进度', 278, 803, 115, 4, board['hairline'], radius=2)
    if accounted:
        board.rect('已标进度', 278, 803, 38, 4, board['accent'], radius=2)
    board.text(f'已标 {accounted} / 3', 405, 794, 126, 12, board['muted'])


def panel(board, prefix, kind, sample=0):
    w = board.width
    titles = {'dimensions': '维度', 'details': '详情', 'queue': '队列',
              'settings': '筛选与设置', 'reason': '补充不喜欢的原因', 'search': '搜索样片或命令'}
    board.text(titles[kind], 24, 19, w - 104, 22, weight=650)
    board.button('关闭', w - 82, 13, 62, target=('close',), state='quiet')
    board.rule(0, 67, w)
    if kind == 'reason':
        board.text(SAMPLES[sample][0], 24, 82, w - 48, 13, board['muted'])
        x = 24
        for index, reason in enumerate(REASONS, 1):
            board.button(reason, x, 117, 122, target=f'{prefix}reason-saved-{sample}', key=str(index))
            x += 130
    elif kind == 'dimensions':
        names = ['面部特征', '胸肩与上身比例', '腰腹与胯部比例', '腿部比例', '姿势与动作', '表情与视线',
                 '服装与配饰', '视图与取景', '场景与光线', '技术瑕疵', '提示词整体一致性']
        for i, text in enumerate(names):
            board.button(text, 24 + (i % 4) * 182, 80 + (i // 4) * 50, 174, target=prefix + 'dimension-rated',
                         state='selected' if i == 0 else 'default')
        board.text('面部特征 · 未评', 24, 264, 170, 16, weight=600)
        for score in range(6):
            board.button(str(score), 196 + 50 * score, 250, 44, target=prefix + 'dimension-rated')
        board.button('不适用', 512, 250, 84, target=prefix + 'dimension-rated')
        board.button('采用 AI', 608, 250, 96, target=prefix + 'dimension-rated', state='selected')
    elif kind == 'search':
        board.text('全身', 24, 80, w - 48, 16)
        for index, (label, _) in enumerate(SAMPLES):
            if '全身' in label:
                board.button(label, 24, 114 + index * 50, w - 48, target=f'{prefix}review-{index}', state='quiet')
    elif kind == 'queue':
        for index, (label, asset) in enumerate(SAMPLES):
            y = 84 + index * 90
            board.rect(label, 20, y, w - 40, 78, board['surface'], board['hairline'], 10)
            board.photo('样片缩略图', 30, y + 6, 52, 66, asset)
            board.text(label, 98, y + 17, w - 120, 16, weight=550)
            board.text('室外光线 · 待评', 98, y + 41, w - 120, 13, board['muted'])
            board.hit(label, 20, y, w - 40, 78, prefix + f'review-{index}')
    elif kind == 'details':
        for index, (label, text) in enumerate([('样片', '庭院 · 全身'), ('批次', '室外光线'),
                                               ('角色', '虚构角色'), ('画幅', '540 × 810'),
                                               ('提示词', '在自然柔光下，角色以全身姿态站在庭院里。')]):
            y = 85 + index * 72
            board.text(label, 24, y, w - 48, 13, board['muted'])
            board.text(text, 24, y + 24, w - 48, 16)
            board.rule(24, y + 56, w - 48)
    elif kind == 'settings':
        for index, (label, value) in enumerate([('搜索', '标题、编号或提示词'), ('批次', '全部批次'),
                                                ('角色', '全部角色'), ('偏好', '全部')]):
            y = 84 + index * 74
            board.text(label, 24, y, w - 48, 13, board['muted'])
            board.rect(label, 24, y + 22, w - 48, 39, board['surface'], board['hairline'], 9)
            board.text(value, 36, y + 32, w - 72, 14, board['muted'])
        board.rule(24, 393, w - 48)
        for index, label in enumerate(['判断后自动下一张', '系统补齐 AI 维度']):
            y = 410 + index * 48
            board.text(label, 24, y + 8, w - 115, 14)
            board.rect('开关 · 开启', w - 70, y + 3, 46, 24, board['accent'], radius=12)
            board.rect('开关滑块', w - 48, y + 5, 20, 20, board['contrast-action'], radius=10)
        board.text('外观', 24, 513, w - 48, 13, board['muted'])
        for i, (label, dest) in enumerate([('跟随系统', 'review-0'), ('浅色', 'review-0'), ('深色', 'dark-review-0')]):
            board.button(label, 24 + i * 119, 542, 112, target=dest,
                         state='selected' if (i == 2) == prefix.startswith('dark') and i else 'default')


def album(board, prefix, crop=False, original=False, folded=False, saved=False):
    picks = album_state(crop, original)
    variant = picks.removeprefix('album')
    desktop_header(board, 1, prefix)
    board.rect('图库与相册', 24, 78, 247, 273, board['surface-solid'], board['hairline'], 14)
    board.text('图库与相册', 42, 97, 206, 18, weight=640)
    for index, (label, value) in enumerate([('图库', '合成肖像演示'), ('相册', '室外光线')]):
        y = 139 + index * 73
        board.text(label, 42, y, 196, 13, board['muted'])
        board.rect(label, 42, y + 22, 211, 39, board['surface'], board['hairline'], 9)
        board.text(value, 53, y + 32, 184, 14)
    board.rule(42, 286, 211)
    board.text('扫描原图文件夹', 42, 308, 204, 14, board['muted'])
    board.text('室外光线', 294, 80, 400, 25, weight=650)
    available = 1 if folded else 2
    selected_count = int(crop or original)
    board.text(f'{available} 张可用预览 · {3 - available} 张折叠 · 已选 {selected_count} 张', 294, 117, 460, 14, board['muted'])
    board.button('重新扫描', 1022, 84, 103, state='quiet')
    board.button('导出所选', 1136, 84, 120, state='primary' if selected_count else 'disabled',
                 target=overlay(prefix, 'album-export', 'center') if selected_count and not folded else None)
    y = 155
    board.rect('照片卡片', 292, y, 964, 561, board['surface-solid'], board['hairline'], 15)
    board.text('石阶.jpg' if folded else '庭院.jpg', 312, y + 17, 580, 17, weight=640)
    board.photo('方裁', 313, y + 54, 452, 363, 'crop-1' if folded else ('crop-2' if saved else 'crop-0'))
    board.photo('原图 · 完整画幅', 783, y + 54, 452, 363, 'portrait-1' if folded else 'portrait-0')
    for label, x, checked, dest in [
        ('选用方裁', 313, crop, 'album' if crop and not original else 'album-original' if crop else 'album-both' if original else 'album-selected'),
        ('选用原图', 783, original, 'album-selected' if original and crop else 'album' if original else 'album-both' if crop else 'album-original'),
    ]:
        checked = bool(checked) and not folded
        board.rect(label, x, y + 429, 452, 47, board['accent-soft'] if checked else board['surface'],
                   board['accent'] if checked else board['hairline'], 9)
        board.rect('选框', x + 14, y + 443, 19, 19, board['accent'] if checked else board['surface-solid'],
                   board['accent'] if checked else board['muted'], 4)
        if checked:
            board.text('✓', x + 14, y + 444, 19, 11, board['contrast-action'], 700, 'center')
        board.text(label, x + 44, y + 441, 280, 15, board['accent'] if checked else board['ink'], 600)
        if not folded:
            board.hit(label, x, y + 429, 452, 47, prefix + dest)
    board.button('调整方裁', 313, y + 492, 106, target=f'{prefix}crop{variant}' if not folded else None)
    board.button('折叠此图', 429, y + 492, 106, target=f'{prefix}album-folded{variant}' if not folded else None, state='quiet')
    board.text('标注', 1169, y + 506, 66, 14, board['muted'], align='right')
    board.text(f'折叠图片 · {3 - available} 张', 294, 741, 600, 16, weight=600)
    if folded or saved:
        board.rect('保存反馈', 292, 767, 522, 43, board['surface-solid'], board['hairline'], 10)
        board.text('已折叠 · 庭院.jpg' if folded else '已保存方裁', 308, 778, 290, 14, board['yes'], 600)
        board.button('撤销', 728, 767, 85, target=prefix + picks, state='selected')


def album_state(crop, original):
    return {(False, False): 'album', (True, False): 'album-selected',
            (False, True): 'album-original', (True, True): 'album-both'}[(crop, original)]


def crop_editor(board, prefix, adjusted=False, crop=False, original=False):
    picks = album_state(crop, original)
    variant = picks.removeprefix('album')
    album(board, prefix, crop, original)
    board.items = [item for item in board.items if not item.get('target')]
    board.rect('编辑遮罩', 0, 0, WIDTH, HEIGHT, '#101215', alpha=0.64)
    board.rect('手动方裁', 131, 44, 1018, 732, board['surface-solid'], board['hairline'], 16)
    board.text('手动方裁', 154, 65, 360, 23, weight=650)
    board.text('庭院.jpg', 154, 101, 350, 13, board['muted'])
    board.button('关闭', 1057, 62, 68, target=prefix + picks, state='quiet')
    board.photo('可编辑原图', 154, 138, 602, 600, 'portrait-0')
    x, y, side = (345, 212, 238) if adjusted else (321, 191, 276)
    # The crop outlines the source image, which remains at its full aspect ratio.
    for label, sx, sy, sw, sh in [
        ('上边', x, y, side, 2), ('下边', x, y + side - 2, side, 2),
        ('左边', x, y, 2, side), ('右边', x + side - 2, y, 2, side),
        ('水平参考线', x, y + side / 2, side, 1), ('垂直参考线', x + side / 2, y, 1, side),
    ]:
        board.rect(label, sx, sy, sw, sh, '#FFFFFF', alpha=0.45 if '参考线' in label else 1)
    board.rect('缩放手柄', x + side - 8, y + side - 8, 16, 16, board['accent'], '#FFFFFF', 4)
    board.hit('移动裁剪框', x, y, side, side, f'{prefix}crop-adjusted{variant}')
    board.hit('调整裁剪框大小', x + side - 22, y + side - 22, 44, 44, f'{prefix}crop-adjusted{variant}')
    for index, (label, value, position) in enumerate([
        ('水平', '120' if adjusted else '90', 0.56 if adjusted else 0.41),
        ('垂直', '100' if adjusted else '72', 0.32 if adjusted else 0.23),
        ('边长', '320' if adjusted else '376', 0.57 if adjusted else 0.73),
    ]):
        sy = 200 + index * 99
        board.text(label, 787, sy, 160, 16, weight=550)
        board.text(value, 1043, sy, 75, 14, board['muted'], align='right')
        board.rect('滑轨 · ' + label, 787, sy + 41, 330, 5, board['hairline'], radius=2)
        board.rect('范围 · ' + label, 787, sy + 41, round(330 * position), 5, board['accent'], radius=2)
        board.rect('滑块 · ' + label, 778 + round(330 * position), sy + 35, 18, 18, board['accent'], radius=9)
        board.hit(label, 787, sy + 24, 330, 44, f'{prefix}crop-adjusted{variant}')
    board.text('拖动方框移动，拖动右下角调整边长。', 786, 515, 338, 14, board['muted'])
    board.button('恢复自动方裁', 787, 650, 158, target=f'{prefix}crop{variant}')
    board.button('保存方裁', 954, 650, 164, target=f'{prefix}album-crop-saved{variant}' if adjusted else prefix + picks, state='primary')


def mobile(board):
    w = board.width
    board.button('样片评审', 12, 8, 84, state='selected')
    board.button('原图相册', 100, 8, 84, state='quiet')
    for i, label in enumerate(('搜索', '队列', '设置')):
        board.button(label, 220 + i * 54, 8, 50, state='quiet')
    board.rule(0, 60, w)
    board.text('虚构角色 · 室外光线', 13, 72, 120, 12, board['muted'])
    board.text('庭院 · 全身', 13, 92, w - 26, 23, weight=650)
    board.photo('样片 · 完整画幅', 12, 130, w - 24, 458, 'portrait-0')
    board.button('上一张', 12, 598, 69, state='quiet')
    board.text('1 / 3', 85, 610, 29, 12, board['muted'], align='center')
    board.button('下一张', 118, 598, 69, state='quiet')
    board.button('看参考图', 191, 598, 76, state='quiet')
    board.button('维度', 271, 598, 49, state='quiet')
    board.button('详情', 323, 598, 55, state='quiet')
    board.rule(0, 649, w)
    for index, (label, detail) in enumerate(PREFERENCES):
        x = 11 + 74 * index
        board.rect(label, x, 709, 70, 83, board['surface'], board['hairline'], 10)
        board.text(str(index + 1), x + 1, 717, 68, 12, board['muted'], align='center')
        board.text(label, x + 1, 739, 68, 12, weight=600, align='center')
        board.text(detail, x + 1, 760, 68, 11, board['muted'], align='center')
    board.text('已标 0 / 3', 12, 806, 125, 12, board['muted'])


def confirmation(board, heading, button='返回', message=None):
    board.text(heading, 24, 24, board.width - 48, 21, weight=650)
    if message:
        board.text(message, 24, 67, board.width - 48, 14, board['muted'])
    board.button(button, board.width - 110, board.height - 62, 86, target=('close',), state='selected')


def prototype_boards(colors, prefix=''):
    boards = []

    def add(key, title, width=WIDTH, height=HEIGHT, overlay=False):
        board = Board(prefix + key, title, colors, width, height, overlay=overlay)
        boards.append(board)
        return board

    for sample, (title, _) in enumerate(SAMPLES):
        review(add(f'review-{sample}', '样片 · ' + title), prefix, sample)
        review(add(f'saved-{sample}', '偏好 2 · 已保存 · ' + title), prefix, min(sample + 1, 2), 'saved', sample)
        review(add(f'reason-saved-{sample}', '已补充原因 · ' + title), prefix, min(sample + 1, 2), 'reason', sample)
        panel(add(f'reason-{sample}', '补充原因 · ' + title, 796, 185, overlay=True), prefix, 'reason', sample)
    review(add('dimension-rated', '已保存维度评分'), prefix, 0, 'dimension', 0)
    for key, title, width, height in [
        ('dimensions', '维度评分', 772, 316), ('details', '样片详情', 414, HEIGHT),
        ('search', '搜索样片或命令', 540, 225), ('queue', '样片队列', 420, HEIGHT), ('settings', '筛选与设置', 399, HEIGHT),
    ]:
        panel(add(key, title, width, height, overlay=True), prefix, key)
    for level in (1, 3, 4, 5):
        words = ' / '.join(PREFERENCES[level - 1])
        confirmation(add(f'preferred-{level}', '保存偏好 · ' + words, 422, 172, overlay=True),
                     f'已保存偏好 {level}', '撤销', words)
    for crop, original in [(False, False), (True, False), (False, True), (True, True)]:
        title = {(False, False): '未选', (True, False): '已选方裁',
                 (False, True): '已选原图', (True, True): '已选方裁和原图'}[(crop, original)]
        state = album_state(crop, original)
        variant = state.removeprefix('album')
        album(add(state, '原图相册 · ' + title), prefix, crop, original)
        album(add(f'album-folded{variant}', '已折叠照片 · ' + title), prefix, crop, original, folded=True)
        crop_editor(add(f'crop{variant}', '手动方裁 · ' + title), prefix, crop=crop, original=original)
        crop_editor(add(f'crop-adjusted{variant}', '调整方裁 · ' + title), prefix, True, crop, original)
        album(add(f'album-crop-saved{variant}', '已保存方裁 · ' + title), prefix, crop, original, saved=True)
    confirmation(add('album-export', '导出所选', 444, 184, overlay=True), '导出所选',
                 message='已选 1 张。导出内容由方裁与原图的勾选决定。')
    return boards


def wireframe_boards(colors):
    boards = [
        Board('wire-review', '样片评审', colors, wire=True),
        Board('wire-preference', '偏好 2 · 已保存，已前进', colors, wire=True),
        Board('wire-album', '原图相册 · 独立勾选', colors, wire=True),
        Board('wire-crop', '手动方裁 · 调整与保存', colors, wire=True),
        Board('wire-phone', '移动端 · 样片与参考切换', colors, 390, 844, wire=True),
    ]
    review(boards[0], '')
    review(boards[1], '', 1, 'saved', 0)
    album(boards[2], '', True)
    crop_editor(boards[3], '')
    mobile(boards[4])
    return boards


def solid(color, opacity=1):
    return dict(fillColor=color, fillOpacity=opacity)


def shape(kind, name, shape_id, page_id, parent_id, x, y, w, h):
    return dict(id=shape_id, type=kind, name=name, x=x, y=y, width=w, height=h, rotation=0,
                selrect=dict(x=x, y=y, width=w, height=h, x1=x, y1=y, x2=x + w, y2=y + h),
                points=[dict(x=px, y=py) for px, py in [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]],
                transform=MATRIX, transformInverse=MATRIX, parentId=parent_id, frameId=parent_id,
                pageId=page_id, proportion=w / h, proportionLock=False)


def frame(board, page_id, frame_id, x, y):
    return dict(shape('frame', board.title, frame_id, page_id, ROOT_ID, x, y, board.width, board.height),
                fills=[solid(board['surface-solid'] if board.overlay else board['bg'])],
                strokes=[], showContent=False, hideFillOnExport=False, hideInViewer=board.overlay,
                shapes=[])


def interaction(target, frame_ids):
    if isinstance(target, str):
        return dict(eventType='click', actionType='navigate', destination=frame_ids[target], preserveScroll=False)
    if target[0] == 'close':
        return dict(eventType='click', actionType='close-overlay')
    _, key, position = target
    return dict(eventType='click', actionType='open-overlay', destination=frame_ids[key],
                overlayPosType=position, overlayPosition=dict(x=0, y=0), closeClickOutside=True,
                backgroundOverlay=True)


def element(item, page_id, frame_id, index, offset, frame_ids):
    x, y, w, h = item['box']
    x, y = x + offset[0], y + offset[1]
    label = item['label']
    kind = 'text' if item['kind'] == 'text' else 'rect'
    node = shape(kind, label, uid(f'{frame_id}/{index}'), page_id, frame_id, x, y, w, h)
    if item['kind'] == 'image':
        iw, ih = PHOTOS[item['asset']]
        node['fills'] = [dict(fillOpacity=1, fillImage=dict(id=uid('media/' + item['asset']),
                            name=item['asset'] + '.jpg', width=iw, height=ih, mtype='image/jpeg',
                            keepAspectRatio=True))]
    elif kind == 'text':
        size = item['size']
        fill = [solid(item['color'])]
        weight = '700' if item['weight'] >= 600 else '400'
        font = dict(fontId='sourcesanspro', fontFamily=FONT, fontVariantId='bold' if weight == '700' else 'regular',
                    fontSize=str(size), fontWeight=weight, fontStyle='normal', fills=fill,
                    letterSpacing='0', lineHeight='1.5', textTransform='none', textDecoration='none')
        paragraph = dict(font, type='paragraph', textAlign=item['align'], direction='ltr',
                         children=[dict(font, text=label)])
        # Position data preserves the first render. The content tree remains editable.
        width = min(w, round(size * sum(1 if ord(char) > 127 else 0.56 for char in label), 2))
        left = x + {'left': 0, 'center': (w - width) / 2, 'right': w - width}[item['align']]
        node.update(growType='fixed', content=dict(type='root', verticalAlign='top',
                    children=[dict(type='paragraph-set', children=[paragraph])]),
                    positionData=[dict(font, text=label, x=left, y=y + size,
                                       width=width, height=h, rtl=False)])
    else:
        radius = item['radius']
        node.update(r1=radius, r2=radius, r3=radius, r4=radius)
        node['fills'] = [solid(item['fill'], item['alpha'])] if item['fill'] else []
        if item['line']:
            node['strokes'] = [dict(strokeColor=item['line'], strokeOpacity=1, strokeWidth=1,
                                   strokeStyle='solid', strokeAlignment='inner')]
        if item['target'] and frame_ids:
            node['interactions'] = [interaction(item['target'], frame_ids)]
    return node


def write_archive(path, pages):
    def write(name, data):
        payload = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode()
        info = ZipInfo(name)
        info.compress_type = ZIP_DEFLATED
        archive.writestr(info, payload, compresslevel=6)

    file_id = uid('file')
    base = f'files/{file_id}'
    with ZipFile(path, 'w') as archive:
        write('manifest.json', dict(type='penpot/export-files', version=1,
                                    files=[dict(id=file_id, name=TITLE, features=FEATURES)], relations=[]))
        write(base + '.json', dict(id=file_id, name=TITLE, revn=0, vern=0, version=67, features=FEATURES,
                                  options=dict(componentsV2=True, baseFontSize='16px')))
        for index, (page_key, name, boards, start) in enumerate(pages):
            page_id = uid(page_key)
            root = shape('frame', 'Root Frame', ROOT_ID, page_id, ROOT_ID, 0, 0, 0.01, 0.01)
            ids = {board.key: uid(f'{page_id}/{board.key}') for board in boards}
            root.update(shapes=list(reversed(ids.values())), fills=[solid('#FFFFFF')], strokes=[], hideFillOnExport=False)
            page = dict(id=page_id, name=name, index=index)
            if start:
                flow_id = uid(f'{page_id}/flow')
                page['flows'] = {flow_id: dict(id=flow_id, name='从样片评审开始', startingFrame=ids[start])}
            page_file = f'{base}/pages/{page_id}'
            write(page_file + '.json', page)
            write(f'{page_file}/{ROOT_ID}.json', root)
            for number, board in enumerate(boards):
                frame_id = ids[board.key]
                offset = (number % 4 * (WIDTH + 80), number // 4 * (HEIGHT + 80))
                artboard = frame(board, page_id, frame_id, *offset)
                for item_number, item in enumerate(board.items):
                    node = element(item, page_id, frame_id, item_number, offset, ids if start else None)
                    artboard['shapes'].append(node['id'])
                    write(f'{page_file}/{node["id"]}.json', node)
                write(f'{page_file}/{frame_id}.json', artboard)
        for asset, (width, height) in PHOTOS.items():
            name = asset + '.jpg'
            media_id, object_id = uid('media/' + asset), uid('object/' + asset)
            data = (HERE / 'assets' / name).read_bytes()
            write(f'{base}/media/{media_id}.json', dict(id=media_id, mediaId=object_id, name=name,
                                                        width=width, height=height, mtype='image/jpeg', isLocal=True))
            write(f'objects/{object_id}.json', dict(id=object_id, bucket='file-media-object',
                                                   contentType='image/jpeg', size=len(data)))
            write(f'objects/{object_id}.jpg', data)


def wire_svg(path, boards):
    height = (HEIGHT + 86) * 3 + 32
    art = [f'<svg xmlns="http://www.w3.org/2000/svg" width="2672" height="{height}" viewBox="0 0 2672 {height}" role="img" aria-label="角色评审台线框图">',
           '<rect width="100%" height="100%" fill="#F1F1F1"/>',
           '<g font-family="Noto Sans CJK SC, PingFang SC, Microsoft YaHei, sans-serif">']
    for index, board in enumerate(boards):
        x, y = 32 + index % 2 * 1328, 72 + index // 2 * (HEIGHT + 86)
        art.append(f'<g transform="translate({x} {y})">')
        art.append(f'<text y="-16" font-size="26" font-weight="650" fill="#262626">{board.title}</text>')
        art.append(f'<rect width="{board.width}" height="{board.height}" fill="#FFFFFF" stroke="#A7A7A7"/>')
        for item in board.items:
            x, y, w, h = item['box']
            if item['kind'] == 'text':
                align, add = {'left': ('start', 0), 'center': ('middle', w / 2), 'right': ('end', w)}[item['align']]
                art.append(f'<text x="{x + add}" y="{y + item["size"]}" text-anchor="{align}" '
                           f'fill="{item["color"]}" font-size="{item["size"]}" '
                           f'font-weight="{item["weight"]}">{escape(item["label"])}</text>')
            elif item['alpha'] > 0:
                fill, line = item['fill'] or 'none', item['line'] or 'none'
                art.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{item["radius"]}" '
                           f'fill="{fill}" stroke="{line}" fill-opacity="{item["alpha"]}"/>')
        art.append('</g>')
    art.extend(['</g>', '</svg>'])
    path.write_text('\n'.join(art) + '\n', encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=HERE)
    out = parser.parse_args().output
    out.mkdir(parents=True, exist_ok=True)
    themes = read_themes()
    boards = prototype_boards(themes['light']) + prototype_boards(themes['dark'], 'dark-')
    wires = wireframe_boards(themes['wire'])
    phone = Board('phone', '移动端 · 样片评审', themes['light'], 390, 844)
    mobile(phone)
    write_archive(out / 'review-desk.penpot', [
        ('prototype', '交互原型', boards, 'review-0'),
        ('wireframes', '线框图', wires, None),
        ('phone', '移动端', [phone], None),
    ])
    wire_svg(out / 'wireframes.svg', wires)
    print(f'{len(boards)} prototype boards, {len(wires)} wireframes, 1 mobile board')


if __name__ == '__main__':
    main()
