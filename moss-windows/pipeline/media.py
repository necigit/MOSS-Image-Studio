from PIL import Image, ImageOps

PAGE_SIZE = 12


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
    folder = data / '_system' / 'thumbnails'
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
