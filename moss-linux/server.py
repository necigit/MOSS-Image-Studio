import base64
import hashlib
import shutil
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import quote, urlsplit

import requests
from flask import Flask, Response, jsonify, request, send_file, send_from_directory, stream_with_context
from werkzeug.exceptions import HTTPException

ROOT = Path(__file__).resolve().parent
os.umask(0o022)
sys.path.insert(0, str(ROOT / 'pipeline'))
import prompts
import layout
import media
import knowledge

sys.path.insert(0, str(ROOT / 'runtime'))
from resident import ResidentEncoder, ResidentRenderer

DATA = Path(os.getenv('MOSS_DATA', ROOT / 'data'))
MODELS = Path(os.getenv('MOSS_MODELS', ROOT / 'models'))
OUTPUT = Path(os.getenv('MOSS_OUTPUT', ROOT / 'output')).resolve()
INPUT = Path(os.getenv('MOSS_INPUT', ROOT / 'input')).resolve()
SYS = DATA / '_system'
for folder in ('jobs', 'prefill', 'thumbnails', 'config-backups', 'resident_benchmark'):
    (SYS / folder).mkdir(parents=True, exist_ok=True)
(DATA / 'works').mkdir(parents=True, exist_ok=True)
for folder in ('renders', 'keeps'):
    (OUTPUT / folder).mkdir(parents=True, exist_ok=True)
INPUT.mkdir(parents=True, exist_ok=True)
CONFIG = Path(os.getenv('MOSS_CONFIG', ROOT / 'config.json'))
CONFIG_EXAMPLE = ROOT / 'config.example.json'
_DEFAULT_MODELS_MAP = {'dit': 'dit', 'te': 'te', 'vae': 'vae', 'accel_lora': 'accel_lora'}
_DEFAULT_CONFIG = {
    'base_url': 'https://api.deepseek.com/v1',
    'model': 'deepseek-flash',
    'api_key': '',
    'port': 8804,
    'models': dict(_DEFAULT_MODELS_MAP),
    'models_default': {'dit': 'dit'},
    'accel': False,
    'dit_resident': True,
    'te_cpu_resident': True,
    'te_gpu_encode': True,
    'anime_terms': False,
    'anime_quality': 'masterpiece, best quality, very aesthetic, ultra-detailed, high contrast,',
    'anime_negative': 'worst quality, low quality, bad anatomy, bad hands, extra fingers, watermark, jpeg artifacts',
    'break_prompt': '',
    'custom_thinking_prompt': '',
}
LOCK = threading.RLock()
GPU = threading.Lock()
CANCEL = threading.Event()
PROCESS = None
ACTIVE = None
TE = ResidentEncoder(ROOT)
RENDER = ResidentRenderer(ROOT)
app = Flask(__name__, static_folder=str(ROOT / 'web'), static_url_path='/static')
app.config['MAX_CONTENT_LENGTH'] = 24 * 1024 * 1024


def read(path, default=None):
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else default


def write(path, value):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    temporary.replace(path)


def valid_id(value):
    if not re.fullmatch(r'[a-f0-9]{32}', value or ''):
        raise ValueError('Invalid identifier')
    return value


def conversation(cid):
    path = DATA / 'works' / (valid_id(cid) + '.json')
    value = read(path)
    if value is None:
        raise ValueError('Conversation not found')
    return path, value


def _save_config_file(cfg):
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    with CONFIG.open('w', encoding='utf-8') as stream:
        json.dump(cfg, stream, ensure_ascii=False, indent=2)
        stream.flush()
        os.fsync(stream.fileno())


def config():
    with LOCK:
        for candidate in (CONFIG, CONFIG_EXAMPLE):
            if candidate.is_file():
                raw = read(candidate, {})
                if isinstance(raw, dict):
                    merged = {**_DEFAULT_CONFIG, **raw}
                    merged['models'] = {**_DEFAULT_MODELS_MAP, **(raw.get('models') or {})}
                    return merged
        return json.loads(json.dumps(_DEFAULT_CONFIG))


def _pick_weight_in_dir(subdir: Path) -> Path | None:
    if not subdir.is_dir():
        return None
    files = sorted((f for f in subdir.rglob('*.safetensors') if f.is_file()), key=lambda p: p.as_posix().lower())
    return files[0] if files else None


def resolve():
    cfg = config()
    result = {}
    for kind, raw_name in (cfg.get('models') or _DEFAULT_MODELS_MAP).items():
        name = str(raw_name or kind).strip()
        cand = (MODELS / name) if name else (MODELS / kind)
        if cand.is_file():
            path = cand
        elif cand.is_dir():
            path = _pick_weight_in_dir(cand) or cand
        elif name and (MODELS / Path(name).name).is_file():
            path = MODELS / Path(name).name
        else:
            path = _pick_weight_in_dir(MODELS / kind) or (MODELS / name)
        result[kind] = {'path': str(path), 'exists': path.is_file()}
    return result


def asset(name, folder='renders'):
    if not re.fullmatch(r'[a-f0-9]{32}\.png', name or ''):
        raise ValueError('Invalid image identifier')
    base = OUTPUT / folder
    path = base / name
    if not path.is_file():
        raise ValueError('Image not found')
    return path


def loras_root() -> Path | None:
    """LoRA 根目录：/models/lora（管线内模型库，只读挂载）。"""
    root = MODELS / 'lora'
    return root if root.is_dir() else None


def resolve_lora(name: str, strength: float):
    """LoRA 名 → (绝对路径, strength)。精确 stem / 相对路径优先，其次子串匹配。"""
    p = Path(name)
    if p.is_file():
        return (str(p), strength)
    root = loras_root()
    if root is not None:
        cands = [f for f in root.rglob('*.safetensors') if f.is_file()]
        rel = lambda f: str(f.relative_to(root)).replace('\\', '/')
        for f in cands:
            if f.stem == name or rel(f) == name:
                return (str(f), strength)
        for f in cands:
            if name.lower() in rel(f).lower():
                return (str(f), strength)
    return None


def lora_trigger_text(lora_path: str) -> str:
    """扳机词 = 权重同名 .txt（英文逗号拼接），渲染时提到 prompt 最前。"""
    txt = Path(lora_path).with_suffix('.txt')
    if txt.is_file():
        try:
            return ', '.join(x.strip() for x in
                             txt.read_text(encoding='utf-8', errors='replace').splitlines() if x.strip())
        except OSError:
            return ''
    return ''


def upstream_prompt_scope(terms):
    state = knowledge.validate(terms)
    hidden = set()
    for item in state['items']:
        if item['kind'] == 'artist':
            record = knowledge.index('artist').get(item['key'], {})
            hidden.add(item['key'])
            for field in ('trigger', 'name', 'name_zh'):
                hidden.update(str(record.get(field) or '').split(','))
        elif item['kind'] == 'lora':
            hidden.add(item['key'])
            hidden.add(Path(item['key']).stem)
            try:
                match = resolve_lora(item['key'], 1)
            except ValueError:
                match = None
            if match:
                hidden.update(re.split(r'[,，;；]', lora_trigger_text(match[0])))
    aliases = {value.strip().lstrip('@') for value in hidden if value.strip().lstrip('@')}
    aliases.update(value.replace('_', ' ') for value in tuple(aliases))
    exact = re.compile(r'(?<!\w)(?:' + '|'.join(map(re.escape, sorted(aliases, key=len, reverse=True))) + r')(?!\w)', re.I) if aliases else None
    marker = re.compile(r'(?<!\w)@[^,，;；\r\n。!?！？"“”]+')

    def scrub(value):
        if isinstance(value, dict):
            return {key: scrub(entry) for key, entry in value.items()}
        if isinstance(value, list):
            return [scrub(entry) for entry in value]
        if isinstance(value, str):
            value = marker.sub('', value)
            if exact is not None:
                value = exact.sub('', value)
        return value

    return {**state, 'items': [item for item in state['items'] if item['kind'] == 'character'
                               or (item['kind'] == 'style' and item['key'] in knowledge.index('style'))]}, scrub


def local_artist_prompt(prompt, terms):
    tags = [row['text'] for row in knowledge.describe({**terms, 'items': [
        item for item in terms['items'] if item['kind'] == 'artist']})]
    return ', '.join(tags) + '\n\n' + prompt if tags else prompt


def lora_previews(root):
    """扫描同目录同名预览图（.png/.jpg/.webp），返回 {相对名: 预览 URL}。"""
    previews = {}
    if root is None:
        return previews
    for f in root.rglob('*.safetensors'):
        if not f.is_file():
            continue
        rel = str(f.relative_to(root)).replace('\\', '/')
        for ext in ('.png', '.jpg', '.webp'):
            img = f.with_suffix(ext)
            if img.is_file():
                previews[rel] = '/api/lora/preview?p=' + quote(str(img.relative_to(root)).replace(chr(92), '/'))
                break
    return previews


@app.get('/api/lora')
def api_lora_get():
    """权重区 LoRA 输入框候选（相对名，datalist 自动补全用）+ 预览图映射。"""
    root = loras_root()
    items = []
    if root is not None:
        items = [str(f.relative_to(root)).replace('\\', '/')
                 for f in sorted(root.rglob('*.safetensors')) if f.is_file()]
    return jsonify(items=items, previews=lora_previews(root))


@app.get('/api/lora/preview')
def api_lora_preview():
    """LoRA 同名预览图：限定 models/lora 根目录内，拒绝路径穿越。"""
    root = loras_root()
    rel = str(request.args.get('p', '') or '')
    if root is None or not rel or '..' in rel or rel.startswith('/') or '\\' in rel:
        return 'not found', 404
    target = (root / rel).resolve()
    try:
        target.relative_to(root.resolve())
    except ValueError:
        return 'not found', 404
    if not target.is_file():
        return 'not found', 404
    return send_file(target, max_age=86400)


@app.get('/api/scan/dit')
def api_scan_dit():
    """底座扫描：models/dit 内全部权重（跨架构 checkpoint 不列出，防误选）+ 当前指向。"""
    base = MODELS / 'dit'
    items = []
    if base.is_dir():
        for f in sorted(base.rglob('*.safetensors')):
            if f.is_file():
                items.append({'name': f.stem,
                              'path': str(f.relative_to(MODELS)).replace('\\', '/'),
                              'size_mb': round(f.stat().st_size / 1048576)})
    cfg = config()
    resolved_dit = resolve().get('dit', {})
    pick = ''
    if resolved_dit.get('exists'):
        try:
            pick = str(Path(resolved_dit['path']).relative_to(MODELS)).replace('\\', '/')
        except ValueError:
            pick = resolved_dit['path']
    default_pick = cfg.get('models_default', {}).get('dit', cfg['models'].get('dit', 'dit'))
    return jsonify(items=items, pick=pick or cfg['models'].get('dit', ''), default=default_pick)


@app.post('/api/model_pick')
def api_model_pick():
    """切换底座 DiT：写 config.models.dit（空串=回默认）；驱离驻留 DiT，下次渲染按新底座加载。"""
    with LOCK:
        if ACTIVE:
            return jsonify(error='请等待当前生图结束后切换底座'), 409
        cfg = config()
        cfg.setdefault('models_default', dict(cfg['models']))
        pick = str((request.get_json() or {}).get('dit', '')).strip()
        if pick:
            target = (MODELS / pick).resolve()
            if not str(target).startswith(str((MODELS / 'dit').resolve())) or not target.is_file():
                raise ValueError('底座须在 models/dit 目录内且文件存在')
            cfg['models']['dit'] = pick
        else:
            cfg['models']['dit'] = cfg['models_default']['dit']
        _save_config_file(cfg)
        RENDER.stop()      # 驱离驻留，签名变化本就触发重载，双保险
    return jsonify(ok=True, dit=cfg['models']['dit'])


def allowed_model(model):
    return bool(model) and not re.search(r'(^|[^a-z0-9])pro([^a-z0-9]|$)', model, re.I)


def api_credentials(cfg):
    base = str(cfg.get('base_url', '')).strip().rstrip('/')
    if urlsplit(base).scheme not in ('http', 'https') or not urlsplit(base).netloc:
        raise ValueError('API 地址须使用有效的 http 或 https 地址')
    key = cfg.get('api_key') or os.getenv('MOSS_API_KEY')
    if not key:
        raise ValueError('请在 API 扩写设置中填写 DeepSeek API key；也可直接输入提示词生图')
    return base, key


def llm(messages, json_output=False):
    cfg = config()
    base, key = api_credentials(cfg)
    if not allowed_model(cfg['model']):
        raise ValueError('已排除 Pro 系列，请在 API 扩写设置中选择非 Pro 模型')
    system = '\n\n'.join(item['content'] for item in messages if item['role'] == 'system')
    normalized = ([{'role': 'system', 'content': system}] if system else []) + [item for item in messages if item['role'] != 'system']
    body = {'model': cfg['model'], 'messages': normalized, 'stream': False, 'max_tokens': 4096,
            'temperature': 0.7, 'top_p': 0.8}
    if urlsplit(base).hostname == 'api.deepseek.com':
        body['thinking'] = {'type': 'disabled'}
    if json_output:
        body['response_format'] = {'type': 'json_object'}
    response = requests.post(base + '/chat/completions', json=body,
                             headers={'Authorization': 'Bearer ' + key}, timeout=(15, 180))
    response.encoding = 'utf-8'
    if not response.ok:
        raise ValueError(f'对话接口返回 HTTP {response.status_code}')
    choice = response.json()['choices'][0]
    if choice.get('finish_reason') == 'length':
        raise ValueError('扩写结果被上游截断，未保存；请缩短要求后重试')
    if choice.get('message', {}).get('refusal') or choice.get('finish_reason') == 'content_filter':
        raise ValueError('上游未提供可用扩写，未保存；请调整描述或手动填写提示词')
    value = choice['message']['content']
    if not value or not value.strip():
        raise ValueError('对话接口返回空内容')
    return value


@app.post('/api/models')
def api_models():
    cfg = config()
    data = request.get_json() or {}
    base = str(data.get('base_url', cfg.get('base_url', ''))).strip().rstrip('/')
    key = str(data.get('api_key') or '').strip()
    if not key and base != cfg.get('base_url', '').rstrip('/'):
        raise ValueError('切换 API 地址后须重新填写 key，不向新地址发送已保存的 key')
    base, key = api_credentials({'base_url': base, 'api_key': key or cfg.get('api_key')})
    response = requests.get(base + '/models', headers={'Authorization': 'Bearer ' + key}, timeout=(10, 30))
    response.encoding = 'utf-8'
    if not response.ok:
        raise ValueError(f'获取模型失败：HTTP {response.status_code}，请检查 API 地址和 key')
    items = sorted({item['id'] for item in response.json()['data'] if allowed_model(item.get('id', ''))})
    if not items:
        raise ValueError('此接口没有返回可用的非 Pro 模型')
    return jsonify(items=items)


@app.errorhandler(Exception)
def failure(error):
    status = error.code if isinstance(error, HTTPException) else 400 if isinstance(error, (ValueError, KeyError, TypeError)) else 500
    if status == 500:
        app.logger.exception('Request failed')
    return jsonify(error=str(error) if status != 500 else '服务内部错误，请查看日志'), status


@app.get('/')
def index():
    # 前端日日新：HTML 禁缓存（JS/CSS 走 ?v= 版本号 bump），杜绝浏览器拿着旧壳引旧脚本的「瘫痪」
    response = send_from_directory(app.static_folder, 'index.html')
    response.headers['Cache-Control'] = 'no-cache, must-revalidate'
    return response


@app.get('/api/health')
def health():
    models = resolve()
    return jsonify(ok=all(item['exists'] for item in models.values()), models=models, active=ACTIVE,
                   sampling_profile=sampling_profile(models['dit']['path']),
                   te={'enabled': config().get('te_cpu_resident', False), **TE.status()},
                   render={'enabled': config().get('dit_resident', False), **RENDER.status()})


# -- 可选外置显存协调服务（通过 HOUSEKEEPER_URL 配置；独立部署默认直管本机 TE/DiT） --
import urllib.request as _u


def _detect_hk_url():
    return os.environ.get("HOUSEKEEPER_URL", "").strip().rstrip("/")


_HK = _detect_hk_url()


def _hk_get(path, timeout=2):
    if not _HK:
        return None
    try:
        with _u.urlopen(_HK + path, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:
        return None


def _hk_post(path, timeout=30):
    if not _HK:
        return None
    try:
        req = _u.Request(_HK + path, data=b"{}", headers={"Content-Type": "application/json"})
        with _u.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:
        return None


def _sysres():
    """显存/内存：优先 housekeeper 宿主统一口径（各管线同一数字）；
    不在时退回 /proc/meminfo + CUDA 整卡显存口径。"""
    out = {"busy": bool(ACTIVE)}
    hk = _hk_get("/status")
    if hk:
        out.update(ram_total_gb=round(hk.get("ram_total_gb", 0), 1),
                   ram_used_gb=round(hk.get("container_used_gb", 0), 1),
                   vram_total_gb=round(hk.get("total_gb", 0), 1),
                   vram_alloc_gb=round(hk.get("allocated_gb", 0), 2),
                   vram_reserved_gb=round(hk.get("used_gb", 0), 2),
                   source="housekeeper")
        return out
    try:
        meminfo = Path("/proc/meminfo")
        if meminfo.is_file():
            info = {}
            for ln in meminfo.read_text(encoding="utf-8", errors="replace").splitlines():
                k, _, v = ln.partition(":")
                if v.strip():
                    info[k] = int(v.strip().split()[0]) / 1048576      # GB
            total = info.get("MemTotal", 0.0)
            out.update(ram_total_gb=round(total, 1),
                       ram_used_gb=round(total - info.get("MemAvailable", total), 1))
        else:
            try:
                import psutil
                vm = psutil.virtual_memory()
                out.update(ram_total_gb=round(vm.total / 2**30, 1),
                           ram_used_gb=round(vm.used / 2**30, 1))
            except Exception:
                import ctypes

                class _MemStatus(ctypes.Structure):
                    _fields_ = [
                        ("dwLength", ctypes.c_ulong),
                        ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong),
                        ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong),
                        ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong),
                        ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                    ]

                st = _MemStatus()
                st.dwLength = ctypes.sizeof(_MemStatus)
                if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
                    total_gb = st.ullTotalPhys / 2**30
                    used_gb = max(0.0, (st.ullTotalPhys - st.ullAvailPhys) / 2**30)
                    out.update(ram_total_gb=round(total_gb, 1),
                               ram_used_gb=round(used_gb, 1))
    except Exception:
        pass
    try:
        import torch
        if torch.cuda.is_available():
            free_b, total_b = torch.cuda.mem_get_info()
            used_gb = round(max(0, total_b - free_b) / 2**30, 2)
            out.update(
                vram_total_gb=round(total_b / 2**30, 1),
                vram_alloc_gb=used_gb,
                vram_reserved_gb=used_gb)
    except Exception:
        pass
    return out


@app.get("/api/sysres")
def api_sysres():
    return jsonify(_sysres())


@app.post("/api/free_memory")
def api_free_memory():
    """本地释放（供 housekeeper / 兄弟管线驱离调用，不反向调 housekeeper 避免递归）。"""
    with LOCK:
        if ACTIVE:
            return jsonify(error='任务运行中，暂不释放'), 409
        TE.stop()
        RENDER.stop()
    return jsonify(ok=True, te=TE.status(), render=RENDER.status())


@app.post("/api/free_all")
def api_free_all():
    """前端「清空」总入口：先停本容器常驻 TE/DiT 子进程，再通知 housekeeper 统一驱离各管线 + 丢缓存。"""
    with LOCK:
        if not ACTIVE:
            TE.stop()
            RENDER.stop()
    hk = _hk_post("/free") if _HK else {"ok": True, "detail": "standalone local memory release"}
    if hk is None:
        hk = {"ok": False, "detail": "housekeeper 不可达"}
    return jsonify({"freed": True, "housekeeper": hk, **_sysres()})



@app.get('/api/kb/browse')
def browse_knowledge():
    return jsonify(knowledge.browse(request.args.get('kind', 'character'), request.args.get('q', ''),
                                   request.args.get('gender', ''), request.args.get('page', 1),
                                   age=request.args.get('age', ''), series=request.args.get('series', ''),
                                   series_exact=request.args.get('series_exact', ''),
                                   page_size=request.args.get('page_size', 12)))


@app.get('/api/kb/families')
def kb_families():
    return jsonify(knowledge.families())


@app.get('/api/kb/series')
def kb_series():
    return jsonify(items=knowledge.series_suggest(request.args.get('q', '')))


@app.get('/api/kb/thumb')
def knowledge_thumbnail():
    return send_file(knowledge.thumbnail(request.args.get('p', '')), max_age=86400)


@app.post('/api/kb/preview')
def preview_terms():
    body = request.get_json()
    terms = knowledge.validate(body.get('terms', {}))
    prompt = str(body.get('prompt', ''))
    with LOCK:
        work = conversation(body['conversation_id'])[1] if body.get('conversation_id') else None
    return jsonify(prompt=local_artist_prompt(prompt, terms) if is_final_caption(prompt, work) else knowledge.compose(prompt, terms),
                   counts=knowledge.counts(terms), labels=knowledge.labels(terms))


@app.route('/api/config', methods=['GET', 'POST'])
def settings():
    with LOCK:
        cfg = config()
        if request.method == 'POST':
            data = request.get_json()
            if 'te_cpu_resident' in data:
                if type(data['te_cpu_resident']) is not bool:
                    raise ValueError('TE 驻留开关须为布尔值')
                if ACTIVE and data['te_cpu_resident'] != cfg.get('te_cpu_resident', False):
                    return jsonify(error='请等待当前生图结束后切换 TE 模式'), 409
                cfg['te_cpu_resident'] = data['te_cpu_resident']
                if not cfg['te_cpu_resident']:
                    TE.stop()
            if 'accel' in data:
                if type(data['accel']) is not bool:
                    raise ValueError('加速 LoRA 开关须为布尔值')
                if ACTIVE and data['accel'] != cfg.get('accel', False):
                    return jsonify(error='请等待当前生图结束后切换加速模式'), 409
                cfg['accel'] = data['accel']
            if 'dit_resident' in data:
                if type(data['dit_resident']) is not bool:
                    raise ValueError('DiT 常驻显存开关须为布尔值')
                if ACTIVE and data['dit_resident'] != cfg.get('dit_resident', False):
                    return jsonify(error='请等待当前生图结束后切换 DiT 常驻模式'), 409
                cfg['dit_resident'] = data['dit_resident']
                if not cfg['dit_resident']:
                    RENDER.stop()
            for key in ('base_url', 'model', 'api_key'):
                if key in data:
                    cfg[key] = str(data[key]).strip()
            if 'break_prompt' in data:
                cfg['break_prompt'] = str(data['break_prompt'] or '').strip()
            if 'custom_thinking_prompt' in data:
                cfg['custom_thinking_prompt'] = str(data['custom_thinking_prompt'] or '').strip()
            if 'anime_terms' in data:
                if type(data['anime_terms']) is not bool:
                    raise ValueError('二次元质量词开关须为布尔值')
                cfg['anime_terms'] = data['anime_terms']
            for key in ('anime_quality', 'anime_negative'):
                if key in data:
                    cfg[key] = str(data[key] or '').strip()
            if 'model' in data and not allowed_model(cfg['model']):
                raise ValueError('已排除 Pro 系列，请选择其他模型')
            if ('base_url' in data and cfg['base_url'].rstrip('/') != config().get('base_url', '').rstrip('/')
                    and not str(data.get('api_key') or '').strip()):
                raise ValueError('切换 API 地址后须重新填写 key')
            if not re.match(r'^https?://', cfg['base_url']):
                raise ValueError('API 地址须使用 http 或 https')
            _save_config_file(cfg)
        public = {key: value for key, value in cfg.items() if key != 'api_key'}
        public['has_api_key'] = bool(cfg.get('api_key'))
        public['custom_thinking_prompt'] = cfg.get('custom_thinking_prompt', '')
        public['default_custom_thinking'] = DEFAULT_CUSTOM_THINKING
        return jsonify(public)


@app.route('/api/conversations', methods=['GET', 'POST'])
def conversations():
    with LOCK:
        if request.method == 'POST':
            cid = uuid.uuid4().hex
            data = {'id': cid, 'title': str((request.json or {}).get('title') or '新画作')[:80], 'prompt': '', 'revision': 0, 'updated': time.time()}
            write(DATA / 'works' / (cid + '.json'), data)
            return jsonify(data)
        items = [read(path) for path in (DATA / 'works').glob('*.json')]
        return jsonify(items=[{key: value[key] for key in ('id', 'title', 'updated')} for value in sorted(items, key=lambda item: item['updated'], reverse=True)])


@app.route('/api/conversations/<cid>', methods=['GET', 'PATCH'])
def detail(cid):
    with LOCK:
        path, data = conversation(cid)
        if request.method == 'PATCH':
            if 'terms' in request.json:
                data['terms'] = knowledge.validate(request.json['terms'])
            if 'layout' in request.json:
                data['layout'] = layout.validate_editor(request.json['layout'])
            for key in ('prompt', 'title'):
                if key in request.json:
                    data[key] = str(request.json[key])
            data['revision'] += 1
            data['updated'] = time.time()
            write(path, data)
        return jsonify(data)


@app.post('/api/layout/compile')
def compile_layout():
    body = request.get_json()
    draft, prompt = layout.compile_editor(body['layout'], body.get('width'), body.get('height'))
    return jsonify(draft=draft, prompt=prompt)


@app.post('/api/layout/expand')
def expand_region():
    body = request.get_json()
    editor = layout.validate_editor(body['layout'])
    index = body.get('index')
    if type(index) is not int or not 0 <= index < len(editor['draft']['items']):
        raise ValueError('请选择一个区域')
    item = editor['draft']['items'][index]
    with LOCK:
        work = conversation(body['conversation_id'])[1] if body.get('conversation_id') else {}
    _, scrub = upstream_prompt_scope(work.get('terms', {}))
    context = {'global': editor['draft']['summary'], 'region': {key: value for key, value in item.items() if key != 'text'},
               'request': str(body.get('content', '忠实扩写当前区域，保持人物和物体属性归属。'))}
    reply = llm([{'role': 'system', 'content': prompts.REGION},
                 {'role': 'user', 'content': json.dumps(scrub(context), ensure_ascii=False)}], True)
    _, caption = prompts.parse_english_draft(reply)
    return jsonify(caption=caption)


MOSS_SAMPLERS = [
    {'id': 'auto', 'label': '自动推荐 (按底座/加速档)'},
    {'id': 'er_sde', 'label': 'ER-SDE (Flow 高质推荐)'},
    {'id': 'euler', 'label': 'Euler (官方标准 / 加速档)'},
    {'id': 'euler_ancestral', 'label': 'Euler a (柔和随机微变)'},
    {'id': 'res_multistep', 'label': 'RES Multistep (锐利细节)'},
    {'id': 'dpmpp_2m', 'label': 'DPM++ 2M (稳定高质)'},
    {'id': 'dpmpp_2m_sde', 'label': 'DPM++ 2M SDE (质感随机)'},
]
MOSS_SCHEDULERS = [
    {'id': 'auto', 'label': '自动推荐 (按底座/加速档)'},
    {'id': 'sgm_uniform', 'label': 'SGM Uniform (标准推荐)'},
    {'id': 'simple', 'label': 'Simple (加速档)'},
    {'id': 'beta', 'label': 'Beta (丰富材质纹理)'},
    {'id': 'normal', 'label': 'Normal (标准线性)'},
]
_VALID_MOSS_SAMPLERS = {s['id'] for s in MOSS_SAMPLERS if s['id'] != 'auto'}
_VALID_MOSS_SCHEDULERS = {s['id'] for s in MOSS_SCHEDULERS if s['id'] != 'auto'}


@app.get('/api/samplers')
def api_samplers():
    return jsonify(samplers=MOSS_SAMPLERS, schedulers=MOSS_SCHEDULERS)


DEFAULT_CUSTOM_THINKING = (
    '1. 关键词拆解：逐项拆解并锁定用户的核心主体、人数、角色特征、服装材质、媒介画风与不可违背的硬约束，不遗漏也不偷换。\n'
    '2. 构图与景别：明确镜头距离、机位视角（平视/仰视/俯视/过肩）、三分法或黄金比例、前景/中景/背景纵深层次与视线引导。\n'
    '3. 动作与交互：将静态或抽象动作具象为自然重心、躯干与肩颈朝向、贴合角色原生造型的手部形态（如圆球手直接正向描述圆球形态，禁止写“没有手指/无解剖结构”等否定词）以及与物体或他人的明确接触点。\n'
    '4. 表情与神态：细化视线方向、眉眼张力与嘴角微表情，避免空泛情绪词，全部转化为可绘制的面部视觉细节。\n'
    '5. 光影与色彩：明确主光/轮廓光/环境反射光方向、阴影软硬反差、色温基调、空气透视与材质高光质感。\n'
    '6. 文字内容与排版（仅当用户要求画面出现文字时）：严格保留原文逐字不翻译不改写；明确文字位置、字体风格、颜色、大小层级，并用引号与换行精确标出排版；无文字需求则跳过。'
)

_PROMPT_OPEN_RE = re.compile(r'<prompt\b[^>]*>', re.I)
_PROMPT_CLOSE_RE = re.compile(r'</prompt\s*>', re.I)
_THOUGHT_BLOCK_RE = re.compile(r'<(?:thought|think|analysis)\b[^>]*>([\s\S]*?)</(?:thought|think|analysis)\s*>', re.I)
_THOUGHT_CLOSE_RE = re.compile(r'</(?:thought|think|analysis)\s*>', re.I)
_STRAY_TAG_RE = re.compile(r'</?(?:prompt|thought|think|analysis)\b[^>]*>', re.I)
_LEADING_PROMPT_LABEL_RE = re.compile(r'^(?:Final\s+Prompt|MOSS\s+Prompt|Prompt|最终提示词)\s*[:：]\s*', re.I)
_CITATION_RE = re.compile(r'\s*\[\d+\](?=\s|[.,;:!?)]|$)')

_WEB_SEARCH_GUIDANCE = (
    'WEB SEARCH ENABLED: You have `deepseek_web_search` and `deepseek_read_url` tools available. '
    'Use web search when the draft or direction mentions real-world people, characters, franchises, uniforms, costumes, '
    'architecture, products, or visual details needing verification. '
    'Synthesize verified details directly into concrete English visual prose inside your prompt without URLs or bracketed numbers like [1].'
)

_AFFIRMATIVE_ONLY_RULE = (
    'AFFIRMATIVE POSITIVE-ONLY DESCRIPTION (STRICT): This prompt is a POSITIVE diffusion prompt—describe ONLY what IS visually present in concrete, affirmative English. '
    'NEVER include negative or exclusion phrasing about absent anatomy, traits, objects, or backgrounds (strictly forbid phrases such as "no fingers", "without fingers", '
    '"no human hand anatomy", "no hand structure", "without joints", "no clutter", "no extra limbs", "no logos", "not X", "without X", "lack of X", or "avoid X"). '
    'Always describe the actual visible shape or clean replacement state directly (e.g., write "smooth round white spherical hands" instead of "hands with no fingers and no anatomy"; '
    'write "empty open hands" or "clean open sky" instead of listing removed items).'
)

_VISION_GUIDANCE = (
    'VISUAL REFERENCE CHANNEL (1–2 IMAGES ATTACHED FOR YOUR EYES ONLY):\n'
    '- The attached image(s) are provided ONLY for you (the prompt writer) to inspect visually. '
    'MOSS-Image is a pure text-to-image model and CANNOT see these attached images.\n'
    '- NEVER write reference placeholders or meta-references such as "<image1>", "<image2>", "in image 1", '
    '"the reference image", "from the attached photo", or "as shown in the picture" inside the final prompt.\n'
    '- Instead, faithfully extract the relevant drawable visual details from the image(s) (subject appearance, '
    'silhouette, facial/body design, outfit, fabrics, pose, camera framing, composition, color palette, lighting, '
    'and art style/medium—following the user\'s draft, instruction, and per-image note on what to borrow vs ignore) '
    'and translate them directly into self-contained, affirmative English visual prose.'
)


_VISION_ASSET_RE = re.compile(r'^[A-Za-z0-9_.-]+\.(?:jpg|jpeg|png|webp)$', re.I)


def _safe_input_asset(name: str) -> Path:
    """校验并返回 input 目录内安全文件路径，阻止路径穿越。"""
    clean = str(name or '').strip()
    if not clean or not _VISION_ASSET_RE.fullmatch(clean):
        raise ValueError('非法参考图文件名')
    root_dir = INPUT.resolve()
    target = (root_dir / clean).resolve()
    try:
        target.relative_to(root_dir)
    except ValueError as exc:
        raise ValueError('非法参考图路径') from exc
    return target


def _persist_ref_image_bytes(blob: bytes, max_side: int = 1024) -> tuple[str, bytes]:
    """标准化参考图（EXIF 摆正 / 透明底白底压平 / <=1024px JPEG）并按内容去重写入 input 目录。"""
    if len(blob) > 12 * 1024 * 1024:
        raise ValueError('单张参考图体积超过 12MB 上限')
    from PIL import Image, ImageOps
    try:
        with Image.open(io.BytesIO(blob)) as src_im:
            im = ImageOps.exif_transpose(src_im)
            if im.mode in ('RGBA', 'LA') or (im.mode == 'P' and 'transparency' in im.info):
                rgba = im.convert('RGBA')
                bg = Image.new('RGB', rgba.size, (255, 255, 255))
                bg.paste(rgba, mask=rgba.split()[-1])
                im = bg
            elif im.mode != 'RGB':
                im = im.convert('RGB')
            w, h = im.size
            if max(w, h) > max_side:
                scale = max_side / float(max(w, h))
                im = im.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            im.save(buf, format='JPEG', quality=85, optimize=True)
            jpg_bytes = buf.getvalue()
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f'参考图解析失败：{exc}') from exc

    digest = hashlib.sha256(jpg_bytes).hexdigest()[:16]
    fname = f'ref_{digest}.jpg'
    dest = INPUT / fname
    if not dest.exists():
        INPUT.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix('.tmp')
        tmp.write_bytes(jpg_bytes)
        tmp.replace(dest)
    return fname, jpg_bytes


def _list_input_assets() -> list[dict]:
    """列出 input 目录内的参考资产（按修改时间倒序）。"""
    if not INPUT.is_dir():
        return []
    rows = []
    for f in INPUT.iterdir():
        if not f.is_file() or not _VISION_ASSET_RE.fullmatch(f.name):
            continue
        try:
            st = f.stat()
        except OSError:
            continue
        rows.append({
            'name': f.name,
            'url': '/api/vision/assets/' + quote(f.name),
            'size': st.st_size,
            'mtime': st.st_mtime,
        })
    rows.sort(key=lambda item: item['mtime'], reverse=True)
    return rows


def _decode_data_url_bytes(raw_data: str) -> bytes:
    s = str(raw_data or '').strip()
    if s.startswith('data:'):
        if ';base64,' not in s:
            raise ValueError('参考图格式无效，仅支持 base64 图片数据')
        s = s.split(';base64,', 1)[1]
    try:
        return base64.b64decode(s, validate=False)
    except Exception as exc:
        raise ValueError(f'参考图解码失败：{exc}') from exc


def _normalize_ref_images(raw_items, max_count: int = 2, max_side: int = 1024) -> list[dict]:
    """校验并加载最多 2 张参考图（支持 asset_name 引用与 data_url 上传去重落盘）。"""
    if not isinstance(raw_items, list) or not raw_items:
        return []
    out = []
    for item in raw_items[:max_count]:
        if isinstance(item, dict):
            asset_name = str(item.get('asset_name') or item.get('file') or '').strip()
            raw_data = str(item.get('data_url') or item.get('data') or '').strip()
            note = str(item.get('note') or item.get('label') or '').strip()[:120]
        elif isinstance(item, str):
            asset_name = ''
            raw_data = item.strip()
            note = ''
        else:
            continue

        if asset_name:
            dest = _safe_input_asset(asset_name)
            if not dest.is_file():
                raise ValueError(f'参考资产不存在或已删除：{asset_name}')
            raw_bytes = dest.read_bytes()
            if dest.suffix.lower() in ('.jpg', '.jpeg') and len(raw_bytes) <= 2 * 1024 * 1024:
                jpg_bytes = raw_bytes
            else:
                _, jpg_bytes = _persist_ref_image_bytes(raw_bytes, max_side=max_side)
            out.append({'b64': base64.b64encode(jpg_bytes).decode('ascii'), 'note': note, 'file': dest.name})
        elif raw_data:
            blob = _decode_data_url_bytes(raw_data)
            fname, jpg_bytes = _persist_ref_image_bytes(blob, max_side=max_side)
            out.append({'b64': base64.b64encode(jpg_bytes).decode('ascii'), 'note': note, 'file': fname})
    return out


def _strip_message_images(messages: list[dict]) -> list[dict]:
    """当上游接口不支持多模态识图时，剥离图片块并保留纯文本上下文降级重试。"""
    stripped = []
    for msg in messages:
        role = msg.get('role')
        content = msg.get('content')
        if role == 'system' and isinstance(content, str):
            content = content.replace('\n\n' + _VISION_GUIDANCE, '').replace(_VISION_GUIDANCE, '').strip()
            stripped.append({**msg, 'content': content})
        elif isinstance(content, list):
            text_parts = [str(part.get('text', '')) for part in content if isinstance(part, dict) and part.get('type') == 'text']
            stripped.append({**msg, 'content': '\n'.join(text_parts).strip()})
        else:
            stripped.append(msg)
    return stripped


class _CustomPromptStreamFilter:
    """流式剥离 <thought>...</thought>，仅在进入 <prompt>...</prompt> 后向前吐出纯净提示词片段。"""

    def __init__(self):
        self.state = 'thinking'  # 'thinking' -> 'writing' -> 'done'
        self._buf = ''
        self.thought_chars = 0

    def feed(self, delta: str) -> tuple[str, str | None, int]:
        """返回 (emit_chunk, stage_event, thought_chars)。"""
        if not delta or self.state == 'done':
            return '', None, self.thought_chars

        self._buf += delta
        stage_event = None

        if self.state == 'thinking':
            m_open = _PROMPT_OPEN_RE.search(self._buf)
            if not m_open:
                self.thought_chars = len(_STRAY_TAG_RE.sub('', self._buf).strip())
                return '', 'thinking', self.thought_chars
            before = _STRAY_TAG_RE.sub('', self._buf[:m_open.start()]).strip()
            self.thought_chars = len(before)
            self._buf = self._buf[m_open.end():].lstrip('\r\n')
            self.state = 'writing'
            stage_event = 'writing'

        if self.state == 'writing':
            m_close = _PROMPT_CLOSE_RE.search(self._buf)
            if m_close:
                emit = self._buf[:m_close.start()]
                self._buf = ''
                self.state = 'done'
                return _CITATION_RE.sub('', emit), stage_event, self.thought_chars
            hold = 12
            if len(self._buf) > hold:
                emit = self._buf[:-hold]
                self._buf = self._buf[-hold:]
                return _CITATION_RE.sub('', emit), stage_event, self.thought_chars
            return '', stage_event, self.thought_chars

        return '', None, self.thought_chars

    def flush(self) -> str:
        if self.state == 'writing' and self._buf:
            rem = _PROMPT_CLOSE_RE.sub('', self._buf)
            rem = _STRAY_TAG_RE.sub('', rem)
            self._buf = ''
            self.state = 'done'
            return _CITATION_RE.sub('', rem)
        return ''


def _extract_custom_prompt(raw: str) -> tuple[str, str]:
    """从自定义思考模式输出中确定性分离 (prompt, thought)，绝不让思考内容进入 prompt。"""
    src = str(raw or '').strip()
    thoughts = [m.group(1).strip() for m in _THOUGHT_BLOCK_RE.finditer(src) if m.group(1).strip()]
    thought_text = '\n\n'.join(thoughts)

    prompt_text = ''
    m_closed = re.search(r'<prompt\b[^>]*>([\s\S]*?)</prompt\s*>', src, re.I)
    if m_closed:
        prompt_text = m_closed.group(1)
    else:
        m_open = re.search(r'<prompt\b[^>]*>([\s\S]*)$', src, re.I)
        if m_open:
            prompt_text = m_open.group(1)
        else:
            cleaned = _THOUGHT_BLOCK_RE.sub('', src)
            closes = list(_THOUGHT_CLOSE_RE.finditer(cleaned))
            if closes:
                cleaned = cleaned[closes[-1].end():]
            prompt_text = cleaned

    prompt_text = _STRAY_TAG_RE.sub('', prompt_text).strip()
    prompt_text = re.sub(r'^```(?:\w+)?\s*|\s*```$', '', prompt_text).strip()
    prompt_text = _LEADING_PROMPT_LABEL_RE.sub('', prompt_text).strip()
    return prompt_text, thought_text


def _stream_expand_messages(mode: str, draft: str, instruction: str, refs, break_prompt: str, custom_thinking: str = '', web_search: bool = False, ref_images=None):
    ref_images = list(ref_images or [])
    if mode == 'edit':
        sys_prompt = (
            'You are a precision image-prompt editor for MOSS-Image.\n'
            'Priority rule: edit_instruction has the HIGHEST priority and strictly overrides any conflicting detail in current_prompt or knowledge_references.\n'
            'Editing discipline:\n'
            '1. Actively locate, modify, replace, or remove every phrase in current_prompt that contradicts edit_instruction—never leave old conflicting attributes alongside the new ones.\n'
            '2. Keep all unaffected subjects, identities, poses, framing, camera angle, lighting, style, visible text, and details intact.\n'
            '3. Always output clean, cohesive English prompt prose ready for MOSS-Image (translate if current_prompt or edit_instruction is in Chinese; preserve explicitly quoted visible text verbatim).\n'
            '4. Strictly affirmative positive-only language: when edit_instruction asks to remove or replace something, delete the removed element completely and describe the new visible state affirmatively—NEVER write "no X", "without X", "no fingers", or "no anatomy" in the final prompt.\n'
            'Output ONLY the final revised English prompt text with no markdown fences, JSON, labels, or explanations.'
        )
        payload = {'current_prompt': draft, 'edit_instruction': instruction}
        if refs:
            payload['knowledge_references'] = refs
    else:
        directions = (custom_thinking or '').strip() or DEFAULT_CUSTOM_THINKING
        sys_prompt = (
            'You are an art-director and visual prompt writer for MOSS-Image (a Flux-like single-stream DiT image model).\n'
            'The caller has disabled native reasoning and requires you to first perform structured thinking strictly along CUSTOM THINKING DIRECTIONS inside <thought>...</thought>, '
            'and THEN write the final MOSS-Image English prompt inside <prompt>...</prompt>.\n\n'
            'CUSTOM THINKING DIRECTIONS:\n'
            f'{directions}\n\n'
            'STRICT OUTPUT CONTRACT (must follow verbatim):\n'
            '1. First output `<thought>...</thought>` and work concisely through EVERY applicable dimension above based on draft, user_instruction, and knowledge_references. '
            'Never invent extra characters, change gender, or override locked facts/medium/clothes. Keep the reasoning compact (under ~350 words).\n'
            '2. Immediately after `</thought>`, output `<prompt>...</prompt>` containing ONLY one clean, cohesive English MOSS-Image prompt prose block synthesized from your thinking.\n'
            '3. Inside `<prompt>...</prompt>`: never output XML tags, bullet lists, markdown fences, labels (like "Prompt:"), Chinese explanations, or SFW/safety disclaimers. '
            'If visible text in the image is requested, keep the exact requested text verbatim in quotes (with exact line breaks) inside natural English description.\n'
            '4. Every detail planned inside `<thought>` must serve drawable visual clarity inside `<prompt>`—no unrenderable abstract praise.\n'
            '5. Inside `<prompt>...</prompt>`, use strictly affirmative visual descriptions of what IS visible—NEVER write negative/exclusion phrasing such as "no fingers", "without fingers", "no human anatomy", "no hand structure", "without X", "not X", or "lack of X" (e.g., describe Doraemon\'s hands directly as "smooth round white spherical hands").'
        )
        payload = {'draft': draft, 'knowledge_references': refs}
        if instruction:
            payload['user_instruction'] = instruction
    parts = [sys_prompt, prompts.FIDELITY.strip(), _AFFIRMATIVE_ONLY_RULE]
    if ref_images:
        payload['attached_reference_images'] = [
            {'slot': f'Image {idx + 1}', 'note': img.get('note') or 'visual reference'}
            for idx, img in enumerate(ref_images)
        ]
        parts.append(_VISION_GUIDANCE)
    if web_search:
        parts.append(_WEB_SEARCH_GUIDANCE)
    if break_prompt:
        parts.append(break_prompt)
    payload_text = json.dumps(payload, ensure_ascii=False)
    if ref_images:
        user_content = [{'type': 'text', 'text': payload_text}]
        for img in ref_images:
            user_content.append({'type': 'image_url', 'image_url': {'url': f"data:image/jpeg;base64,{img['b64']}"}})
    else:
        user_content = payload_text
    return [
        {'role': 'system', 'content': '\n\n'.join(p for p in parts if p)},
        {'role': 'user', 'content': user_content},
    ]


@app.get('/api/vision/assets')
def vision_assets_list():
    return jsonify(items=_list_input_assets())


@app.post('/api/vision/assets')
def vision_assets_upload():
    blobs = []
    if request.files:
        for f in (request.files.getlist('file') + request.files.getlist('files'))[:10]:
            data = f.read()
            if data:
                blobs.append(data)
    else:
        payload = request.get_json(silent=True) or {}
        entries = payload.get('images')
        if isinstance(entries, list):
            for entry in entries[:10]:
                raw = entry.get('data_url') or entry.get('data') if isinstance(entry, dict) else entry
                if str(raw or '').strip():
                    blobs.append(_decode_data_url_bytes(str(raw)))
        else:
            raw = payload.get('data_url') or payload.get('data') or ''
            if str(raw).strip():
                blobs.append(_decode_data_url_bytes(str(raw)))
    if not blobs:
        raise ValueError('未收到可保存的参考图')
    saved = []
    for blob in blobs:
        fname, _ = _persist_ref_image_bytes(blob)
        saved.append({'name': fname, 'url': '/api/vision/assets/' + quote(fname)})
    return jsonify(items=saved, assets=_list_input_assets())


@app.get('/api/vision/assets/<name>')
def vision_asset_file(name):
    target = _safe_input_asset(name)
    if not target.is_file():
        return 'not found', 404
    return send_file(target, max_age=86400)


@app.delete('/api/vision/assets/<name>')
def vision_asset_delete(name):
    target = _safe_input_asset(name)
    if not target.is_file():
        return jsonify(error='参考图不存在或已删除'), 404
    target.unlink()
    return jsonify(ok=True, deleted=name, assets=_list_input_assets())


@app.post('/api/expand_stream')
def expand_stream():
    body = request.get_json() or {}
    cid = body.get('conversation_id')
    mode = str(body.get('mode') or 'custom').strip().lower()
    if mode not in ('custom', 'edit'):
        mode = 'custom'
    draft = str(body.get('draft', '') or '').strip()
    instruction = str(body.get('instruction', '') or '').strip()
    vision_enabled = bool(body.get('vision_enabled', True))
    ref_images = _normalize_ref_images(body.get('ref_images')) if vision_enabled else []
    if mode == 'edit':
        if not draft:
            raise ValueError('指令微调需要先在上方输入待修改的提示词')
        if not instruction:
            raise ValueError('请先填写微调指令（例如：更换服装、调整光影、修改背景）')
    elif not draft and not instruction and not ref_images:
        raise ValueError('请先输入底稿描述、微调指令或启用并上传参考图')
    if mode == 'custom' and ref_images and not draft and not instruction:
        draft = '根据附带的参考图生成高还原度的英文画面提示词'

    cfg = config()
    base, key = api_credentials(cfg)
    if not allowed_model(cfg['model']):
        raise ValueError('已排除 Pro 系列，请在 API 扩写设置中选择非 Pro 模型')

    with LOCK:
        work = conversation(cid)[1] if cid else {}
        revision = work.get('revision')
    terms = knowledge.validate(body.get('terms') if 'terms' in body else work.get('terms', {}))
    safe_terms, scrub = upstream_prompt_scope(terms)
    refs = scrub(knowledge.describe(safe_terms))
    bp = str(cfg.get('break_prompt', '') or '').strip()
    custom_thinking = str(cfg.get('custom_thinking_prompt', '') or '').strip()
    web_search = bool(body.get('web_search', False))
    messages = _stream_expand_messages(
        mode,
        str(scrub(draft)),
        str(scrub(instruction)),
        refs,
        bp,
        custom_thinking,
        web_search=web_search,
        ref_images=ref_images,
    )

    req_body = {
        'model': cfg['model'],
        'messages': messages,
        'stream': True,
        'max_tokens': 3584 if mode == 'custom' else 2048,
        'temperature': 0.4 if mode == 'edit' else 0.62,
        'top_p': 0.85,
    }
    if urlsplit(base).hostname == 'api.deepseek.com':
        req_body['thinking'] = {'type': 'disabled'}
        if web_search:
            req_body['tools'] = [
                {'type': 'deepseek_web_search'},
                {'type': 'deepseek_read_url'},
            ]

    def _post_expand(req_payload):
        return requests.post(
            base + '/chat/completions',
            json=req_payload,
            headers={'Authorization': 'Bearer ' + key},
            stream=True,
            timeout=(15, 180),
        )

    def generate_sse():
        chunks = []
        stream_filter = _CustomPromptStreamFilter() if mode == 'custom' else None
        last_thought_emit = -100
        finish_reason = None
        seen_queries = []
        seen_sources = {}
        vision_used = bool(ref_images)
        vision_fallback = False
        try:
            resp = _post_expand(req_body)
            if not resp.ok:
                status_code = resp.status_code
                err_detail = (resp.text or '').strip()[:240]
                resp.close()
                if vision_used and status_code in (400, 415, 422):
                    vision_used = False
                    vision_fallback = True
                    yield f"data: {json.dumps({'stage': 'fallback', 'message': f'上游接口暂不支持识图（HTTP {status_code}），已自动降级纯文本扩写'}, ensure_ascii=False)}\n\n"
                    req_body['messages'] = _strip_message_images(messages)
                    resp = _post_expand(req_body)
                else:
                    msg = f'上游接口返回 HTTP {status_code}' + (f'：{err_detail}' if err_detail else '')
                    yield f"data: {json.dumps({'error': msg}, ensure_ascii=False)}\n\n"
                    return
            with resp:
                if not resp.ok:
                    err_detail = (resp.text or '').strip()[:240]
                    msg = f'上游接口返回 HTTP {resp.status_code}' + (f'：{err_detail}' if err_detail else '')
                    yield f"data: {json.dumps({'error': msg}, ensure_ascii=False)}\n\n"
                    return
                resp.encoding = 'utf-8'
                for raw_line in resp.iter_lines(decode_unicode=False):
                    if not raw_line:
                        continue
                    line = raw_line.decode('utf-8', 'replace').strip()
                    if not line.startswith('data:'):
                        continue
                    data_str = line[5:].strip()
                    if data_str == '[DONE]':
                        break
                    try:
                        obj = json.loads(data_str)
                        ch0 = (obj.get('choices') or [{}])[0]
                        if ch0.get('finish_reason'):
                            finish_reason = ch0.get('finish_reason')
                        delta_obj = ch0.get('delta') or {}
                    except Exception:
                        delta_obj = {}

                    tool_calls = delta_obj.get('server_tool_calls') or [] if isinstance(delta_obj, dict) else []
                    if isinstance(tool_calls, list) and tool_calls:
                        has_tool = False
                        for tc in tool_calls:
                            if not isinstance(tc, dict):
                                continue
                            for call in tc.get('calls') or []:
                                if not isinstance(call, dict):
                                    continue
                                has_tool = True
                                act = call.get('action') or {}
                                if isinstance(act, dict):
                                    for q in act.get('queries') or []:
                                        qs = str(q or '').strip()
                                        if qs and qs not in seen_queries:
                                            seen_queries.append(qs)
                                    u = str(act.get('url') or '').strip()
                                    if u and u not in seen_sources:
                                        seen_sources[u] = {'title': u, 'url': u}
                                for src in call.get('sources') or []:
                                    if isinstance(src, dict):
                                        u = str(src.get('url') or '').strip()
                                        t = str(src.get('title') or u).strip()
                                        if u:
                                            seen_sources[u] = {'title': t, 'url': u}
                        if has_tool:
                            yield f"data: {json.dumps({'stage': 'searching', 'queries': seen_queries[-4:], 'source_count': len(seen_sources)}, ensure_ascii=False)}\n\n"

                    delta = delta_obj.get('content') if isinstance(delta_obj, dict) else None
                    if delta:
                        chunks.append(delta)
                        if stream_filter is not None:
                            emit_chunk, stage_evt, tchars = stream_filter.feed(delta)
                            if stage_evt == 'thinking' and tchars - last_thought_emit >= 40:
                                last_thought_emit = tchars
                                yield f"data: {json.dumps({'stage': 'thinking', 'thought_chars': tchars}, ensure_ascii=False)}\n\n"
                            elif stage_evt == 'writing':
                                yield f"data: {json.dumps({'stage': 'writing'}, ensure_ascii=False)}\n\n"
                            if emit_chunk:
                                yield f"data: {json.dumps({'chunk': emit_chunk}, ensure_ascii=False)}\n\n"
                        else:
                            yield f"data: {json.dumps({'chunk': _CITATION_RE.sub('', delta)}, ensure_ascii=False)}\n\n"
            if stream_filter is not None:
                tail_chunk = stream_filter.flush()
                if tail_chunk:
                    yield f"data: {json.dumps({'chunk': tail_chunk}, ensure_ascii=False)}\n\n"
            raw_text = ''.join(chunks).strip()
            thought_text = ''
            if mode == 'custom':
                text, thought_text = _extract_custom_prompt(raw_text)
                if finish_reason == 'length' and not text:
                    yield f"data: {json.dumps({'error': '思考输出过长导致最终提示词被截断，请精简设置中的思考维度后重试'}, ensure_ascii=False)}\n\n"
                    return
            else:
                text = raw_text
                text = re.sub(r'<think>.*?</think>', '', text, flags=re.S)
            text = re.sub(r'^```(?:\w+)?\s*|\s*```$', '', text.strip()).strip()
            text = _CITATION_RE.sub('', text)
            text = re.sub(r'(?i)\bSFW\b', '', text)
            text = re.sub(r'(?i)\bsafe[- ]for[- ]work\b', '', text)
            text = re.sub(r' {2,}', ' ', text).strip()
            _CLOTHING = [
                ('裸体', r'\b(nude|naked|unclothed|bare)\b', 'The subject is fully nude.'),
                ('赤裸', r'\b(bare|naked|nude|unclothed)\b', 'The subject is bare and unclothed.'),
                ('裸露', r'\b(bare|exposed|nude|naked|revealing)\b', 'Bare skin is exposed as described.'),
                ('露背', r'\b(bare back|backless|exposed back)\b', 'Her back is fully bare.'),
                ('露肩', r'\b(bare shoulders?|off[- ]shoulder|exposed shoulders?)\b', 'Her shoulders are bare.'),
                ('浴巾', r'\b(bath towel|towel)\b', 'She is wrapped in a bath towel.'),
                ('相拥', r'\b(embracing|embrace|hugging)\b', 'Two figures are embracing closely.'),
                ('泳装', r'\b(swimsuit|swimwear|bikini|one-piece)\b', 'The subject wears a swimsuit.'),
                ('泳衣', r'\b(swimsuit|swimwear|bikini|one-piece)\b', 'The subject wears a swimsuit.'),
                ('比基尼', r'\bbikini\b', 'The subject wears a bikini.'),
                ('连衣裙', r'\b(dress|sundress|gown)\b', 'The subject wears a dress.'),
                ('制服', r'\buniform\b', 'The subject wears a uniform.'),
                ('毛衣', r'\bsweater\b', 'The subject wears a sweater.'),
                ('外套', r'\b(coat|jacket|outerwear)\b', 'The subject wears a coat.'),
                ('大衣', r'\b(coat|overcoat|trench)\b', 'The subject wears a coat.'),
                ('旗袍', r'\b(cheongsam|qipao)\b', 'The subject wears a cheongsam.'),
                ('和服', r'\b(kimono|yukata)\b', 'The subject wears a kimono.'),
                ('盔甲', r'\b(armor|armour)\b', 'The subject wears armor.'),
                ('衬衫', r'\b(shirt|blouse)\b', 'The subject wears a shirt.'),
                ('卫衣', r'\b(hoodie|sweatshirt)\b', 'The subject wears a hoodie.'),
                ('短裙', r'\b(mini[- ]?skirt|short skirt|skirt)\b', 'The subject wears a skirt.'),
                ('长裙', r'\b(long skirt|maxi skirt|skirt)\b', 'The subject wears a long skirt.'),
            ]
            def _wants_clothing(src: str, zh: str) -> bool:
                esc = re.escape(zh)
                for m in re.finditer(esc, src):
                    before = src[max(0, m.start() - 10):m.start()]
                    after = src[m.end():m.end() + 8]
                    if re.search(r'(?:去掉|脱掉|脱下|移除|删除|别画|不要|换掉|替换掉|取消)\s*(?:她的|他的|身上的|原来的|原本的|那件|这套|这件|那套)?$', before):
                        continue
                    if re.match(r'^\s*(?:换成|改为|改成|替换为|变成|去掉|移除|删除)', after):
                        continue
                    return True
                return False

            check_src = instruction if mode == 'edit' else f'{draft}\n{instruction}'
            for _zh, _pat, _fallback in _CLOTHING:
                if _wants_clothing(check_src, _zh) and not re.search(_pat, text, re.I):
                    text = (_fallback + ' ' + text).strip()
                    break
            if not text:
                yield f"data: {json.dumps({'error': '扩写返回为空，请重试或改用手动提示词'}, ensure_ascii=False)}\n\n"
                return
            if cid:
                with LOCK:
                    try:
                        path, latest = conversation(cid)
                        if revision is None or latest.get('revision') == revision:
                            latest['prompt'] = text
                            latest['draft'] = {'caption': text}
                            latest['terms'] = terms
                            latest['revision'] = int(latest.get('revision', 0)) + 1
                            latest['updated'] = time.time()
                            write(path, latest)
                    except Exception:
                        pass
            done_ev = {
                'done': True,
                'prompt': text,
                'thought': thought_text,
                'vision_used': vision_used,
                'vision_count': len(ref_images) if vision_used else 0,
                'vision_fallback': vision_fallback,
                'vision_files': [img['file'] for img in ref_images if img.get('file')],
            }
            if seen_sources:
                done_ev['web_sources'] = list(seen_sources.values())[:8]
            yield f"data: {json.dumps(done_ev, ensure_ascii=False)}\n\n"
        except Exception as exc:
            yield f"data: {json.dumps({'error': str(exc)}, ensure_ascii=False)}\n\n"

    return Response(stream_with_context(generate_sse()), mimetype='text/event-stream; charset=utf-8',
                    headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})


@app.post('/api/te/release')
def release_te():
    with LOCK:
        if ACTIVE:
            return jsonify(error='请等待当前生图结束后释放 TE'), 409
        TE.stop()
    return jsonify(ok=True, **TE.status())


def sampling_profile(dit_path):
    family = Path(dit_path).stem.casefold().split('_', 1)[0]
    return 'mossquid' if family == 'mossquid' else 'default'


def is_final_caption(prompt, work):
    caption = ((work or {}).get('draft') or {}).get('caption')
    return bool(prompt.strip() and isinstance(caption, str) and prompt.strip() == caption.strip())


def parameters(body, work=None):
    prompt = str(body.get('prompt', '')).strip()
    final_caption = is_final_caption(prompt, work)
    width, height = int(body.get('width', 1024)), int(body.get('height', 1024))
    if min(width, height) < 256 or width % 16 or height % 16 or max(width, height) > 4096 or width * height > 4_194_304:
        raise ValueError('尺寸须为 16 的倍数，每边 256–4096，最多 4M 像素（2048x2048）')
    steps, cfg, shift = int(body.get('steps', 50)), float(body.get('cfg', 3)), float(body.get('shift', 5))
    if not 1 <= steps <= 100 or not 1 <= cfg <= 10 or not 0.1 <= shift <= 20:
        raise ValueError('采样参数超出范围')
    editor = body.get('layout')
    compiled_draft = None
    if editor is not None:
        if not editor.get('enabled'):
            raise ValueError('生成请求的画布模式未启用')
        compiled_draft, prompt = layout.compile_editor(editor, width, height)
    if not prompt:
        raise ValueError('提示词不能为空')
    # 提示词本体（图库展示位专用）：布局编译后、任何包装（质量词/LoRA 扳机词/词条合成/附加词）
    # 之前的原始文本。case['prompt'] 仍是发给模型的完整包装版，两者分工见 sidecar。
    prompt_pure = prompt
    accel = bool(config().get('accel', False))
    paths = resolve()
    required = ('accel_lora',) if accel else ()
    missing = [key for key, value in paths.items()
               if not value['exists'] and (key in ('dit', 'te', 'vae') or key in required)]
    if missing:
        raise ValueError('模型不完整（缺少 ' + ', '.join(missing) + '），请检查 /api/health')
    terms = knowledge.validate(body.get('terms', {}))
    # 二次元向预设（社区二次元底座配套开关）：正面质量词前置 + 负面词整串替换
    anime = bool(config().get('anime_terms', False))
    anime_neg = str(config().get('anime_negative', '') or '').strip()
    if anime:
        anime_q = str(config().get('anime_quality', '') or '').strip()
        if anime_q:
            prompt = anime_q + ', ' + prompt
    # 权重区 LoRA（kind='lora'，cart 预留项启用）：解析挂载路径 + 同名 .txt 扳机词提到 prompt 最前
    lora_paths, lora_triggers, missing_lora = [], [], []
    for it in terms['items']:
        if it['kind'] != 'lora' or it['weight'] <= 0:
            continue
        hit = resolve_lora(it['key'], it['weight'])
        if hit:
            lora_paths.append(hit)
            tw = lora_trigger_text(hit[0])
            if tw:
                lora_triggers.append(tw)
        else:
            missing_lora.append(it['key'])
    if missing_lora:
        raise ValueError('LoRA 未找到（models/lora 下须有同名 .safetensors）: ' + ', '.join(missing_lora))
    if lora_triggers:
        prompt = ', '.join(lora_triggers) + ', ' + prompt
    case = {'prompt': prompt,
            'prompt_pure': prompt_pure,
            'negative': anime_neg if anime and anime_neg else str(body.get('negative', 'worst quality, bad anatomy, watermark, jpeg artifact')),
            'width': width, 'height': height, 'steps': steps, 'cfg': cfg, 'shift': shift,
            'slg': bool(body.get('slg', True)), 'seed': int(body.get('seed', -1)), 'denoise': 1.0,
            'loras': lora_paths,
            'models': {key: value['path'] for key, value in paths.items()}}
    # 加速 LoRA 开关（内化）：开启 = bf16 DiT + SFT 4 步蒸馏 LoRA（eDMD+LADD 定制 sigmas）+ CFG 1；
    # 关闭 = 沿用请求值（默认 50/3）。服务端强制，前端不可绕。
    _ACCEL_4STEP_SIGMAS = [1.0, 0.91, 0.717, 0.024, 0.0]
    case['sampler'], case['scheduler'] = 'euler', 'sgm_uniform'
    if accel:
        case['accel'] = True
        case['scheduler'] = 'simple'
        case['steps'] = 4
        case['cfg'], case['slg'] = 1.0, False
    elif sampling_profile(paths['dit']['path']) == 'mossquid':
        case['sampler'], case['scheduler'] = 'er_sde', 'sgm_uniform'
        case['steps'], case['cfg'] = max(25, case['steps']), 2.5
    _req_sampler = str(body.get('sampler', 'auto') or 'auto').strip()
    _req_scheduler = str(body.get('scheduler', 'auto') or 'auto').strip()
    if _req_sampler in _VALID_MOSS_SAMPLERS:
        case['sampler'] = _req_sampler
    if _req_scheduler in _VALID_MOSS_SCHEDULERS:
        case['scheduler'] = _req_scheduler
    elif accel:
        case['accel_sigmas'] = list(_ACCEL_4STEP_SIGMAS)
    case['te_cpu_resident'] = bool(config().get('te_cpu_resident', False))
    case['dit_resident'] = bool(config().get('dit_resident', False))
    case['te_gpu_encode'] = bool(config().get('te_gpu_encode', True))
    if compiled_draft:
        case['layout'] = editor
    case['terms'] = terms
    if terms['enabled'] and any(it['kind'] != 'lora' for it in terms['items']):
        if compiled_draft:
            raise ValueError('区域画布请在各区域中填写词条；请先关闭全局词条应用，避免改变官方 Layout 格式')
        case['base_prompt'] = prompt
        case['prompt'] = local_artist_prompt(prompt, terms) if final_caption else knowledge.compose(prompt, terms)
    # 通用附加词（各管线统一口径）：渲染 prompt 末尾追加，留空=不追加。
    # 放词条合成之后，保证无论直出/词条/区域画布最终 prompt 都带上了
    break_prompt = str(config().get('break_prompt', '') or '').strip()
    if break_prompt:
        case['prompt'] = f"{case['prompt']}, {break_prompt}" if case['prompt'] else break_prompt
    if case['seed'] < 0:
        case['seed'] = int.from_bytes(os.urandom(4), 'little')
    if case['seed'] >= 2 ** 64:
        raise ValueError('种子须小于 2^64')
    # 参考图重绘（edit）已随官方放弃该方向而移除：moss 只保留文生图与布局画布
    return case


def save_job(job):
    with LOCK:
        write(SYS / 'jobs' / (job['id'] + '.json'), job)


def run_worker(job, action, case_path, cond, output):
    global PROCESS
    command = [sys.executable, str(ROOT / 'runtime/worker.py'), action, str(case_path), str(cond)]
    if output:
        command.extend(['--output', str(output)])
    with LOCK:
        if CANCEL.is_set():
            raise ValueError('任务已取消')
        resident = action == 'encode' and read(case_path).get('te_cpu_resident', False)
        if action == 'render' and read(case_path).get('dit_resident', False):
            resident = True
        if resident:
            manager = TE if action == 'encode' else RENDER
            PROCESS = manager.start()
            if action == 'encode':
                manager.submit(case_path, cond)
            else:
                manager.submit(case_path, cond, output)
        else:
            worker_env = {**os.environ, 'PYTHONUTF8': '1', 'PYTHONIOENCODING': 'utf-8'}
            PROCESS = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace', env=worker_env, start_new_session=os.name != 'nt')
        process = PROCESS
    with (SYS / 'jobs' / (job['id'] + '.log')).open('a', encoding='utf-8') as log:
        for line in process.stdout:
            log.write(line)
            log.flush()
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(event, dict) and 'stage' in event:
                job.update(event)
                save_job(job)
                if resident and event['stage'] in ('request_complete', 'request_error'):
                    if event['stage'] == 'request_error':
                        raise RuntimeError(event['error'])
                    break
    code = process.poll() if resident else process.wait()
    with LOCK:
        PROCESS = None
    if CANCEL.is_set():
        raise ValueError('任务已取消')
    if code is not None and (resident or code):
        raise RuntimeError(f'{action} 失败（exit {code}），查看任务日志')


def execute(job, case):
    global ACTIVE, PROCESS
    try:
        job_path = SYS / 'jobs' / (job['id'] + '.case.json')
        write(job_path, case)
        te = Path(case['models']['te'])
        identity = [case['prompt'], case['negative'], str(te), te.stat().st_size, te.stat().st_mtime_ns,
                    case.get('te_cpu_resident', False),
                    hashlib.sha256((ROOT / 'runtime/weights.py').read_bytes()).hexdigest(),
                    hashlib.sha256((ROOT / 'upstream/MOSS-Image/comfyui/moss-image/text_encoder.py').read_bytes()).hexdigest()]
        key = hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()
        cond = SYS / 'prefill' / (key + '.pt')
        job['cache_hit'] = cond.exists()
        if not cond.exists():
            temporary = cond.with_suffix('.tmp')
            run_worker(job, 'encode', job_path, temporary, None)
            temporary.replace(cond)
        job['te'] = TE.status()
        output = OUTPUT / 'renders' / (job['id'] + '.png')
        run_worker(job, 'render', job_path, cond, output)
        job.update(status='complete', stage='complete', image=output.name, finished=time.time())
        write(output.with_suffix('.json'), {'job': job['id'], 'conversation_id': job.get('conversation_id'), 'parent': job.get('parent'), 'case': case, 'conditioning': key})
    except Exception as error:
        job.update(status='cancelled' if CANCEL.is_set() else 'failed', error=str(error), finished=time.time())
    finally:
        if PROCESS is not None and PROCESS.poll() is None:
            PROCESS.terminate()
            try:
                PROCESS.wait(timeout=10)
            except subprocess.TimeoutExpired:
                PROCESS.kill()
                PROCESS.wait()
        try:
            save_job(job)
        finally:
            with LOCK:
                PROCESS = None
                ACTIVE = None
            GPU.release()


@app.post('/api/generate')
def generate():
    global ACTIVE
    body = request.get_json()
    with LOCK:
        work = conversation(body['conversation_id'])[1] if body.get('conversation_id') else None
        case = parameters(body, work)
        if not GPU.acquire(blocking=False):
            return jsonify(error='已有生图任务运行中', active=ACTIVE), 409
        CANCEL.clear()
        job = {'id': uuid.uuid4().hex, 'status': 'running', 'stage': 'queued', 'created': time.time(), 'seed': case['seed'], 'conversation_id': body.get('conversation_id'), 'parent': body.get('source')}
        try:
            save_job(job)
            ACTIVE = job['id']
            threading.Thread(target=execute, args=(job, case), daemon=True).start()
        except Exception:
            ACTIVE = None
            GPU.release()
            raise
    return jsonify(job), 202


@app.get('/api/jobs/<jid>')
def job_detail(jid):
    value = read(SYS / 'jobs' / (valid_id(jid) + '.json'))
    if value is None:
        raise ValueError('任务不存在')
    return jsonify(value)


@app.get('/api/jobs/<jid>/log')
def job_log(jid):
    return send_file(SYS / 'jobs' / (valid_id(jid) + '.log'), mimetype='text/plain')


@app.post('/api/jobs/<jid>/cancel')
def cancel(jid):
    valid_id(jid)
    with LOCK:
        if ACTIVE != jid:
            raise ValueError('任务不在运行')
        CANCEL.set()
        if PROCESS:
            PROCESS.terminate()
    return jsonify(ok=True)


@app.get('/api/gallery')
def gallery():
    with LOCK:
        cid = request.args.get('conversation_id')
        if cid:
            valid_id(cid)
        items = [item for item in media.images(DATA, OUTPUT) if not cid or item['conversation_id'] == cid]
        return jsonify(media.paginate(items, request.args.get('page', 1)))


def _jid_file(jid, suffix):
    """画作文件双目录定位：renders 优先，keeps（锁定）兜底。返回 Path 或 None。"""
    for folder in ('renders', 'keeps'):
        p = OUTPUT / folder / (jid + suffix)
        if p.is_file():
            return p
    return None


@app.get('/api/gallery/<jid>')
def image_details(jid):
    jid = valid_id(jid)
    path = _jid_file(jid, '.json')
    if path is None or path.with_suffix('.png') is None or not path.with_suffix('.png').is_file():
        raise ValueError('图片不存在')
    value = read(path)
    return jsonify(name=path.with_suffix('.png').name, locked=(path.parent.name == 'keeps'), **value)


@app.post('/api/gallery/<jid>/lock')
def lock_image(jid):
    """画廊锁定：true=迁入 keeps/（删除免疫），false=迁回 renders/。"""
    with LOCK:
        jid = valid_id(jid)
        active = read(SYS / 'jobs' / (ACTIVE + '.json'), {}) if ACTIVE else {}
        if active.get('conversation_id'):
            return jsonify(error='生图进行中，稍后再锁定'), 409
        src = _jid_file(jid, '.json')
        if src is None:
            raise ValueError('图片不存在')
        lock = bool((request.json or {}).get('lock'))
        in_keeps = src.parent.name == 'keeps'
        if lock == in_keeps:
            return jsonify(ok=True, locked=lock, unchanged=True)
        dst_dir = OUTPUT / ('renders' if lock is False else 'keeps')
        for suf in ('.json', '.png'):
            f = src.with_suffix(suf)
            if f.is_file():
                shutil.move(str(f), str(dst_dir / f.name))
        j = read(dst_dir / (jid + '.json'))
        if lock:
            j['locked_at'] = time.time()
        else:
            j.pop('locked_at', None)
        write(dst_dir / (jid + '.json'), j)
    return jsonify(ok=True, locked=lock)


@app.get('/api/gallery/<jid>/thumbnail')
def image_thumbnail(jid):
    with LOCK:
        path = media.thumbnail(DATA, valid_id(jid), OUTPUT)
    return send_file(path, mimetype='image/webp', max_age=86400)


@app.route('/api/gallery/<jid>', methods=['DELETE'])
def change_image(jid):
    with LOCK:
        jid = valid_id(jid)
        path = _jid_file(jid, '.json')
        if path is None or path.parent.name == 'keeps':
            return jsonify(error='画作不存在或已锁定：请先解锁再删除'), 409
        # 无回收站：删除即永久清除（缩略图一并清掉）
        for suffix in ('.png',):
            (path.parent / (jid + suffix)).unlink(missing_ok=True)
        path.unlink(missing_ok=True)
        for suffix in ('.webp', '.tmp'):
            (DATA / '_system' / 'thumbnails' / (jid + suffix)).unlink(missing_ok=True)
    return jsonify(ok=True)


@app.get('/api/works')
def works():
    with LOCK:
        rows = media.images(DATA, OUTPUT)
        grouped = {}
        for item in rows:
            grouped.setdefault(item['conversation_id'], []).append(item)
        items = []
        for path in (DATA / 'works').glob('*.json'):
            cluster = read(path)
            pictures = grouped.get(cluster['id'], [])
            items.append({'id': cluster['id'], 'title': cluster['title'], 'updated': cluster['updated'],
                          'image_count': len(pictures), 'cover': pictures[0]['id'] if pictures else None})
        items.sort(key=lambda item: item['updated'], reverse=True)
        return jsonify(media.paginate(items, request.args.get('page', 1)))


@app.route('/api/works/<cid>', methods=['DELETE', 'PATCH'])
def change_work(cid):
    with LOCK:
        path, value = conversation(cid)
        active = read(SYS / 'jobs' / (ACTIVE + '.json'), {}) if ACTIVE else {}
        if active.get('conversation_id') == cid:
            return jsonify(error='当前工作簇正在生图，请等待完成后操作'), 409
        if request.method == 'DELETE':
            # 无回收站：删除即永久清除——级联删本簇未锁定画作（锁定的在 keeps/ 免疫），再删簇
            purged = 0
            for jf in (OUTPUT / 'renders').glob('*.json'):
                jv = read(jf)
                if jv and jv.get('conversation_id') == cid:
                    jf.with_suffix('.png').unlink(missing_ok=True)
                    jf.unlink(missing_ok=True)
                    purged += 1
            path.unlink()
            return jsonify(ok=True, purged=purged)
        else:
            title = str((request.json or {}).get('title', '')).strip()
            if not title or len(title) > 80:
                raise ValueError('工作簇名称须为 1–80 字')
            value['title'] = title
        value['revision'] += 1
        value['updated'] = time.time()
        write(path, value)
    return jsonify(ok=True)


@app.get('/api/images/<folder>/<name>')
def image(folder, name):
    if folder not in ('renders', 'keeps'):
        raise ValueError('无效的图片目录')
    return send_file(asset(name, folder), mimetype='image/png')


if __name__ == '__main__':
    for path in (SYS / 'jobs').glob('*.json'):
        if path.name.endswith('.case.json'):
            continue
        previous = read(path)
        if previous.get('status') == 'running':
            previous.update(status='failed', error='服务重启，任务中断，请重试')
            write(path, previous)
    app.run(host=os.getenv('MOSS_HOST', '127.0.0.1'), port=int(config().get('port', 8804)), threaded=True)
