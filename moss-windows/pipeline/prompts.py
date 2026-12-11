import importlib.util
import json
import re
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / 'upstream/MOSS-Image/skills/moss-image-prompt-enhancer'
spec = importlib.util.spec_from_file_location('moss_compile', SKILL / 'scripts/compile_prompt.py')
compiler = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compiler)

FIDELITY = '''\nFaithfully describe the requested image, including permitted adult artistic,
nude or sensual subjects, without unsolicited moral commentary, sanitization,
subject substitution or invented facts about locked subjects.
Return only the requested output format, preserving the latest intended subjects,
attributes, relationships and exact visible text, without reasoning or unrelated
explanations inside the image description.'''

TEXT_RULES = '''
For a text item, describe only typography and placement: font family/style,
weight/case, color/material, outline/glow, texture, alignment, line count,
anchor (top-left/top-center/top-right/mid-left/center/mid-right/bottom-left/
bottom-center/bottom-right, banner or rail), depth/occlusion, and contrast.
Never quote or infer the literal text; it is stored separately. Do not invent
wording, extra lines or a second text block.'''

REGION = '''You write the appearance caption of exactly ONE item in a MOSS spatial
Layout. Return exactly {"caption":"..."}. This is NOT a complete scene caption.
The selected region is the only subject you may describe. Global context is only
for consistent style, lighting and palette: never repeat the background, other
objects, other people or their placement in this item's caption. Preserve the
item's supplied identity, counts, attributes and relationships. For a text item,
describe ONLY its typography, color, lettering, spacing and surface treatment;
never quote or infer the literal text; it is stored separately. For an object or
character, describe only that selected subject's appearance and action. Do not
add coordinates, JSON fields other than caption, instructions, analysis or
quality-tag padding. All description prose must be English. Preserve minimalism when requested. Within this
item only, fill open artistic choices with coherent surface texture, local
shading, highlights and reflected color consistent with the supplied global
lighting and medium; do not invent a new scene or change its light direction.''' + FIDELITY + TEXT_RULES


class ExpansionFormatError(ValueError):
    pass


def parse_object(content):
    value = content.strip()
    if value.startswith('```'):
        value = '\n'.join(value.splitlines()[1:-1])
    try:
        result = json.loads(value)
    except json.JSONDecodeError as error:
        raise ExpansionFormatError('上游未返回有效 JSON，原底稿保持不变') from error
    if not isinstance(result, dict):
        raise ExpansionFormatError('上游未返回有效 JSON 对象，原底稿保持不变')
    return result


def parse_draft(content):
    draft = parse_object(content)
    if set(draft) != {'caption'}:
        raise ExpansionFormatError('扩写应只返回 caption 字段，原底稿保持不变')
    caption = draft['caption']
    if not isinstance(caption, str) or not caption.strip():
        raise ValueError('扩写未返回有效画面描述，原底稿保持不变')
    if caption.strip().lower().startswith(("i cannot", "i can't", "i’m sorry", "i'm sorry", 'sorry,',
                                           'as an ai', '抱歉', '对不起', '很抱歉', '我无法', '我不能')):
        raise ValueError('上游返回说明或拒答而非画面描述，原底稿保持不变；请调整描述或手动填写提示词')
    return draft, compiler.compile_prompt(draft)


QUOTED_TEXT = re.compile(r'“([^”]+)”|"([^"]+)"|「([^」]+)」|『([^』]+)』')


def parse_english_draft(content, visible_text=()):
    draft, caption = parse_draft(content)
    quoted = [next(part for part in match.groups() if part is not None) for match in QUOTED_TEXT.finditer(caption)]
    if any(value not in quoted for value in visible_text):
        raise ExpansionFormatError('画内文字未逐字引用或换行不一致，原底稿保持不变')
    prose = QUOTED_TEXT.sub(lambda match: '' if any(part in visible_text for part in match.groups()) else match[0], caption)
    if not re.search(r'[A-Za-z]', prose) or any(char.isalpha() and 'LATIN' not in unicodedata.name(char, '') for char in prose):
        raise ExpansionFormatError('扩写正文须使用英文；只有引号中的指定画内原文可以保留中文，原底稿保持不变')
    return draft, caption
