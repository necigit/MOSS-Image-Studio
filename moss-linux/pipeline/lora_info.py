"""Offline LoRA metadata. Model storage stays read-only."""
import json
from pathlib import Path


def _fields(path, header=False):
    try:
        if path.is_symlink():
            return {}
        with path.open('rb') as stream:
            size = int.from_bytes(stream.read(8), 'little') if header else path.stat().st_size
            if not 1 <= size <= 4 * 1024 * 1024:
                return {}
            data = json.loads(stream.read(size).decode('utf-8-sig'))
        if header and isinstance(data, dict):
            data = data.get('__metadata__')
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def _text(value):
    if isinstance(value, list):
        value = ', '.join(v for v in value if isinstance(v, str))
    return value.strip()[:1024] if isinstance(value, str) else ''


def signature(path):
    def stat(file):
        try:
            info = file.lstat()
            return [info.st_size, info.st_mtime_ns]
        except OSError:
            return None
    return [stat(path), stat(path.with_suffix('.coral.json'))]


def inspect(path):
    sig = signature(path)
    coral = _fields(path.with_suffix('.coral.json'))
    meta = _fields(path, header=True)
    # Training tag frequencies and model names aren't activation words.
    words = next((value for value in (
        _text(coral.get('trainedWords')), _text(coral.get('trained_words')),
        _text(meta.get('trainedWords')), _text(meta.get('trigger_words')),
        _text(meta.get('modelspec.trigger_phrase'))) if value), '')
    return dict(signature=sig, title=_text(coral.get('title')) or _text(meta.get('modelspec.title')),
                base=_text(coral.get('base_model')) or _text(meta.get('ss_base_model_version'))
                or _text(meta.get('modelspec.architecture')), words=words)


def preview(path):
    for ext in ('.png', '.jpg', '.webp'):
        image = path.with_suffix(ext)
        if image.is_file() and not image.is_symlink():
            return image
    return None


def eligible(root, path, reserved):
    if not path.is_file() or path.is_symlink() or path.suffix != '.safetensors':
        return False
    if root.name == 'MOSS' and path.parent == root:
        return False
    return path.name != reserved and path.resolve().is_relative_to(root.resolve())


def files(root, reserved):
    if not root:
        return {}
    return {p.relative_to(root).as_posix(): p for p in sorted(root.rglob('*.safetensors'))
            if eligible(root, p, reserved)}


def match(root, name, removed, reserved):
    if not root or not name:
        return None
    if '..' in Path(name).parts:
        return None
    path = (root / name).resolve()
    if path.is_relative_to(root.resolve()) and path.suffix == '.safetensors':
        key = path.relative_to(root.resolve()).as_posix()
        if key in removed or not eligible(root, root / name, reserved):
            return None
        return path
    if Path(name).is_absolute() or '..' in Path(name).parts:
        return None
    # Keep shorthand for existing workspaces, never select a different duplicate.
    candidates = files(root, reserved)
    hits = [k for k, p in candidates.items() if p.stem == name]
    if len(hits) > 1:
        raise ValueError('LoRA 名称重复，请使用完整相对路径')
    if not hits:
        hits = [k for k in candidates if name.casefold() in k.casefold()]
    return candidates[hits[0]] if len(hits) == 1 and hits[0] not in removed else None

