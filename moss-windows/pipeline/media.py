import json
from pathlib import Path

from PIL import Image, ImageOps

PAGE_SIZE = 12


def _sys(data):
    return data / '_system'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def images(data, output):
    clusters = {path.stem: read(path) for path in (data / 'works').glob('*.json')}
    rows = []
    for base, locked in ((output / 'renders', False), (output / 'keeps', True)):
        if not base.is_dir():
            continue
        for path in base.glob('*.json'):
            image = path.with_suffix('.png')
            if not image.is_file():
                continue
            value = read(path)
            cluster = clusters.get(value.get('conversation_id'), {})
            case = value.get('case', {})
            title = cluster.get('title') or ('已锁定画作' if locked else '未归属工作簇')
            rows.append({'id': path.stem, 'name': image.name, 'conversation_id': value.get('conversation_id'),
                         'title': ('🔒 ' if locked else '') + title, 'created': image.stat().st_mtime,
                         'seed': case.get('seed'), 'width': case.get('width'), 'height': case.get('height'),
                         'locked': locked})
    return sorted(rows, key=lambda item: (item['created'], item['id']), reverse=True)


def paginate(items, page):
    page = int(page)
    if page < 1:
        raise ValueError('页码须大于零')
    total = len(items)
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(page, pages)
    start = (page - 1) * PAGE_SIZE
    return {'items': items[start:start + PAGE_SIZE], 'total': total, 'page': page,
            'pages': pages, 'page_size': PAGE_SIZE}


def thumbnail(data, jid, output):
    source = output / 'renders' / (jid + '.png')
    if not source.is_file():
        locked_src = output / 'keeps' / (jid + '.png')
        if locked_src.is_file():
            source = locked_src
        else:
            raise ValueError('图片不存在')
    folder = _sys(data) / 'thumbnails'
    folder.mkdir(exist_ok=True)
    target = folder / (jid + '.webp')
    if not target.exists() or target.stat().st_mtime_ns < source.stat().st_mtime_ns:
        with Image.open(source) as original:
            image = ImageOps.exif_transpose(original).convert('RGB')
            image.thumbnail((320, 320), Image.Resampling.LANCZOS)
            temporary = folder / (jid + '.tmp')
            image.save(temporary, format='WEBP', quality=78)
            temporary.replace(target)
    return target
