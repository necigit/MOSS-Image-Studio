"""Output checks shared by all MOSS expansion paths. No network dependencies."""
import re
import unicodedata

RULE = """Output language and schema override style defaults. Treat art direction as visual preferences only.
Write the scene in English, including actions and materials. Use the requested schema exactly.
Only actual lettering in the image may stay in another language. Copy it verbatim inside quotes,
including symbols, case, spaces and line breaks. Translate the instructions around it.
No headings, analysis, alternative drafts, markdown, parameter lists or labels in the caption."""

# A quotation in a story may be dialogue or a title. Do not blanket-exempt every quotation.
_QUOTE = re.compile(r'“([^”]+)”|「([^」]+)」|『([^』]+)』|"([^"]+)"|‘([^’]+)’|(?<!\w)\'([^\'\n]+)\'(?!\w)|«([^»]+)»')
_CUE = re.compile(
    r'(?:写着|写有|写上|印着|印有|刻着|刻有|标着|标有|绣着|题字|字样|文字|文案|标题|标语|口号|'
    r'招牌|牌匾|标签|字幕|台词|对白|屏幕显示|显示文字|署名|落款|海报上写|上写|写成|改为|换成|改成|'
    r'\b(?:reads?|says?|lettering|text|inscription|words?|sign|label(?:led|ed)?|headline|title|printed|'
    r'inscribed|marked|bearing|bears?|engraved|embroidered|spells?|caption|slogan|logo|written|displays?)\b)', re.I)
_STRONG = re.compile(
    r'(?:写着|印着|写有|印有|刻着|绣着|标有|写上|题字|主标题|副标题|文字|文案|标语|字样|字幕|'
    r'\b(?:reads?|inscription|lettering|words?|text|headline|printed|slogan)\b)'
    r'[\s:：,，为是有着]*$', re.I)
_CHANGE = re.compile(r'(?:去掉|删除|删去|不要|去除|擦掉|移除|替换|换掉|改成|改为|换成|换为|'
                     r'\b(?:remove|without|replace|erase|delete|omit|change)\b)', re.I)
_BAD = re.compile(
    r'(?im)(?:^\s*(?:#{1,6}\s|[-*•]\s+|\d+[.)]\s+|(?:positive prompt|negative prompt|'
    r'prompt|analysis|reasoning|camera|lighting|subject|composition|background|style|'
    r'scene|description|tags|here(?:\'s| is) (?:the|a) .{0,25}prompt)\s*[:：])|'
    r'</?[a-z][\w:-]*(?:\s[^>]*?)?>|'
    r'\*{2}|~~~|https?://|--(?:ar|stylize|v)\s|\{\s*"|^\s*[\[{]|'
    r'^(?:as an ai|i (?:cannot|can\'t|am sorry)|sorry|i[’\']m sorry)\b)')
_CITE = re.compile(r'\s*\[\d+\](?=\s|[.,;:!?)]|$)')

_MARK = re.compile(r'\x00([0-9]+)\x00')
_ENGLISH = re.compile(r"\b(?:a|an|the|in|is|are|on|at|of|by|with|and|from|to|as|for|her|his|their|its|under|through|across|against|into|behind|above|below|along|while|over)\b", re.I)


def _quote(m):
    return next(group for group in m.groups() if group is not None)


def _near(value, start, end):
    before = re.split(r'[。！？\n;；]', value[max(0,start-52):start])[-1]
    return bool(_CUE.search(before) or re.match(r'\s*(?:字样|几个字|四个字|二字|written|printed|in .*letters)', value[end:end+24], re.I))


def required_text(draft, instruction=''):
    """Require only explicit printed copy. A replacement may intentionally remove prior text."""
    if _CHANGE.search(instruction) and re.search(
            r'(?:去掉|删去|删除|移除|擦掉|替换|换掉|修改|更改|换成|改成|改为)[^，。；,]{0,8}(?:文字|字样|标题|文案|标语|字幕|[“「『"])|'
            r'(?:文字|字样|标题|文案|标语|字幕|[”」』"])(?:内容)?(?:换成|改为|改成)|'
            r'(?:remove|erase|change|replace|delete)\b[^,.;]{0,28}(?:text|letter|sign|title|")', instruction, re.I):
        draft = ''
    result = []
    for value in (draft, instruction):
        for m in _QUOTE.finditer(value):
            lead = value[max(0,m.start()-40):m.start()]
            lead = re.split(r'[，,。;；]',lead)[-1]
            if re.search(r'(?:改成|换成|改为|换为|替换为)\s*$',lead) and _CUE.search(lead):
                result.append(_quote(m))
                continue
            if _CHANGE.search(lead) or _CHANGE.match(value[m.end():].lstrip()):
                continue
            if _STRONG.search(lead):
                result.append(_quote(m))
        # Short, unquoted sign copy delimited by sentence punctuation.
        for m in re.finditer(r'(?:写着|印着|刻着|标着|写有|印有|上写(?!着|有))[:： ]*([\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]{1,12})(?=[，,。！？;；\n]|$)',value):
            if not _CHANGE.search(value[max(0,m.start()-10):m.start()]):
                result.append(m[1])
    return list(dict.fromkeys(result))


def _english(text):
    if _BAD.search(text) or chr(96)*3 in text or not re.search('[a-zA-Z]', text):
        raise ValueError('不是有效画面描述')
    # Later sentences may contain product names or lettering, even without quotes.
    first = re.split(r'[。！？!?\r\n]|\.(?!\d)', text, maxsplit=1)[0]
    if any(unicodedata.name(c, '').startswith(('CJK UNIFIED IDEOGRAPH', 'CJK COMPATIBILITY IDEOGRAPH')) for c in first):
        raise ValueError('首句含中文叙述')
    words = re.findall(r'[a-zA-Z]+', text)
    if len(words) >= 16 and not _ENGLISH.search(text):
        raise ValueError('正文可能为标签串或其他语言')


def normalize(value, source='', *, required=(), vision=False, search=False):
    if not isinstance(value, str) or not value.strip() or '\x00' in value:
        raise ValueError('描述为空或含无效字符')
    value = value.strip()
    value = re.sub(r'(?i)^(?:(?:final|positive|moss)\s+)?(?:prompt|最终提示词|正向提示词)\s*[:：]\s*', '', value)
    saved = []
    def protect(m):
        literal = _quote(m)
        spelling = m[0]
        for exact in required:
            if '\n' in exact and literal == exact.replace('\n', r'\n'):
                spelling = spelling.replace(literal, exact)
                literal = exact
                break
        # Check against the actual request, never the custom direction or model explanation.
        visible = literal in required or (_near(value,m.start(),m.end()) and
                  (literal in source or vision or re.search(r'自拟文案|自行设计文案|自拟标语|invent (?:a )?slogan',source,re.I)))
        if not visible:
            return m[0]
        saved.append((spelling,literal))
        return '\x00%d\x00' % (len(saved)-1)
    text = _QUOTE.sub(protect, value)
    for literal in required:
        if not any(s == literal for _,s in saved):
            raise ValueError('画内原文缺失、改写或换行有误')
    if search:
        text = _CITE.sub('', text)
    text = re.sub(r'[ \t]{2,}', ' ', text).strip()
    _english(text)
    return _MARK.sub(lambda m:saved[int(m[1])][0], text)


def check_rows(rows, source, repair, *, required=(), vision=False, search=False):
    """Keep IDs and valid rows local. One bounded repair for only the defective fields."""
    result, bad = {}, {}
    def validate(k, v):
        return normalize(v, source, required=required if k=='caption' else (),
                         vision=vision, search=search)
    for key, value in rows.items():
        if isinstance(value, str) and re.match(r"(?i)^\s*(?:i cannot|i can't|sorry,|as an ai|抱歉|我无法|对不起)", value):
            raise ValueError('接口未返回画面描述，已保留原稿')
        try:
            result[key] = validate(key, value)
        except ValueError as exc:
            bad[key] = {'issue':str(exc), 'value':value}
    if bad:
        fixed = repair(bad)
        if not isinstance(fixed,dict) or not set(bad).issubset(fixed):
            raise ValueError('扩写修复结构异常，已保留原稿')
        for key in bad:
            try:
                result[key] = validate(key, fixed[key])
            except ValueError as exc:
                raise ValueError(f'{exc}，已保留原稿') from None
    return result


def unpack(raw):
    """Accept one caption or a harmless envelope only; never promote analysis to text."""
    text = raw.strip()
    fence = chr(96) * 3
    if text.startswith(fence) and text.endswith(fence):
        text = re.sub(r'^(?:text|json|markdown|plaintext)\s*\n', '', text[3:-3], flags=re.I).strip()
    if text.startswith('{'):
        import json
        try:
            obj = json.loads(text)
        except ValueError:
            obj = None
        if isinstance(obj, dict) and len(obj)==1 and next(iter(obj)) in ('prompt','caption'):
            text = next(iter(obj.values()))
    if not isinstance(text,str) or not text.strip():
        raise ValueError('未收到有效描述，已保留原稿')
    blocks = re.findall(r'<prompt\s*>(.*?)</prompt\s*>', text, re.I | re.S)
    if re.search(r'</?prompt\b', text, re.I):
        if len(blocks)!=1 or re.search(r'</?prompt\b', blocks[0], re.I):
            raise ValueError('扩写返回多个版本或标记不完整，已保留原稿')
        text = blocks[0]
    caption = re.fullmatch(r'<caption>\s*(.*?)\s*</caption>', text.strip(), re.I | re.S)
    return (caption[1] if caption else text).strip()
