import copy

from prompts import compiler


def validate_editor(editor):
    if not isinstance(editor, dict) or set(editor) - {'enabled', 'draft', 'cards', 'selected'}:
        raise ValueError('无效的画布编辑状态')
    if type(editor.get('enabled', False)) is not bool:
        raise ValueError('画布开关须为布尔值')
    draft = editor.get('draft')
    if not isinstance(draft, dict):
        raise ValueError('缺少 Layout 草稿')
    if len(draft.get('items', [])) > 16:
        raise ValueError('测试版最多 16 个区域')
    probe = copy.deepcopy(draft)
    summary = probe.get('summary')
    if not isinstance(summary, dict) or not isinstance(summary.get('caption'), str):
        raise ValueError('全局描述须为文本')
    if not summary['caption'].strip():
        summary['caption'] = 'unfinished draft'
    if not isinstance(probe.get('items'), list):
        raise ValueError('区域须为列表')
    for item in probe['items']:
        if not isinstance(item, dict) or not isinstance(item.get('caption'), str):
            raise ValueError('区域描述须为文本')
        if not item['caption'].strip():
            item['caption'] = 'unfinished draft'
        if not isinstance(item.get('bbox'), list) or len(item['bbox']) != 4 or any(type(value) is not int for value in item['bbox']):
            raise ValueError('区域坐标必须是四个整数，不支持小数')
        if item.get('label') == 'text':
            if not isinstance(item.get('text'), str):
                raise ValueError('文字原文须为文本')
            if not item['text'].strip():
                item['text'] = 'unfinished text'
    if not probe['items']:
        probe['items'] = [{'label': 'object', 'caption': 'validation placeholder', 'bbox': [0, 0, 1, 1]}]
    compiler.compile_prompt(probe)
    cards = editor.get('cards', [])
    if not isinstance(cards, list) or len(cards) != len(draft['items']):
        raise ValueError('卡片信息与区域数量不一致')
    for card in cards:
        if not isinstance(card, dict) or set(card) - {'name', 'enabled', 'locked'}:
            raise ValueError('无效的区域卡片信息')
        if type(card.get('enabled', True)) is not bool or type(card.get('locked', False)) is not bool:
            raise ValueError('区域开关和位置锁定须为布尔值')
        if not isinstance(card.get('name', ''), str) or len(card.get('name', '')) > 80:
            raise ValueError('区域名称过长')
    selected = editor.get('selected', 0)
    if type(selected) is not int or not 0 <= selected <= max(0, len(cards) - 1):
        raise ValueError('选中区域无效')
    return copy.deepcopy(editor)


def compile_editor(editor, width=None, height=None):
    editor = validate_editor(editor)
    draft = copy.deepcopy(editor['draft'])
    if width is not None and (draft['width'] != width or draft['height'] != height):
        raise ValueError('画布尺寸与生成尺寸不一致，请先缩放画布区域')
    draft['items'] = [item for item, card in zip(draft['items'], editor['cards']) if card.get('enabled', True)]
    return draft, compiler.compile_prompt(draft)
