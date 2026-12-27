"""Lightweight routing API. Torch is imported only by the GPU worker."""
from functools import lru_cache
import subprocess
import sys
import hashlib
import json
import os
from pathlib import Path
import re

VERSION = 'moss-torch-v1.3'
# Conditioning is identical to v1.2. Retain its keys for existing TE entries.
CONDITIONING_VERSION = 'moss-torch-v1.2'
SIGMAS = [1., .91, .717, .024, 0.]
PROJECTIONS = ('q', 'k', 'v', 'o', 'ffn_up_gate', 'ffn_down')
TARGET = re.compile(r'(?:(?:model\.)?diffusion_model\.)?(layers\.(\d+)\.proj\.(q|k|v|o|ffn_up_gate|ffn_down))\.(alpha|lora_(?:up|down)\.weight)$')


def tokenizer_dir():
    return Path(os.getenv('MOSS_TOKENIZER') or Path(__file__).resolve().parents[2] / 'pipeline/vendor/ComfyUI/comfy/text_encoders/qwen35_tokenizer').resolve()


def stamp(path):
    p = Path(path).resolve()
    st = p.stat()
    return str(p), st.st_size, st.st_mtime_ns


def header(path):
    with Path(path).open('rb') as f:
        size = int.from_bytes(f.read(8), 'little')
        if not 1 <= size <= 32 * 1024**2:
            raise ValueError('Invalid safetensors header')
        return json.loads(f.read(size))


def adapters(case):
    if case.get('accel'):
        yield case['models']['accel_lora'], 1., True
    for path, strength in case.get('loras', []):
        if not -4 <= strength <= 4:
            raise ValueError('LoRA weight outside [-4, 4]')
        if strength:
            yield path, strength, False


def adapter_spec(info, accelerator):
    mapping = {}
    for key in info:
        if key == '__metadata__':
            continue
        m = TARGET.fullmatch(key)
        if not m or int(m[2]) >= 42:
            raise ValueError('unsupported LoRA target')
        entry = mapping.setdefault(m[1], {})
        if m[4] in entry:
            raise ValueError('duplicate LoRA target')
        entry[m[4]] = key
    if not mapping or (accelerator and len(mapping) != 42 * len(PROJECTIONS)):
        raise ValueError('incomplete LoRA')
    for target, row in mapping.items():
        out_dim = 16384 if target.endswith('.ffn_up_gate') else 3072
        in_dim = 8192 if target.endswith('.ffn_down') else 3072
        down = info[row['lora_down.weight']]['shape']
        up = info[row['lora_up.weight']]['shape']
        if (len(down) != 2 or down[1] != in_dim or down[0] < 1 or up != [out_dim, down[0]]
                or (accelerator and down[0] != 64)):
            raise ValueError('unexpected LoRA shape')
    return mapping


def mode():
    result = os.getenv('MOSS_ENGINE', 'auto').strip().lower()
    if result not in ('comfy', 'auto', 'torch'):
        raise ValueError('MOSS_ENGINE must be comfy, auto or torch')
    return result


def encoder_identity():
    assets = [stamp(tokenizer_dir()/name) for name in ('vocab.json', 'merges.txt', 'tokenizer_config.json')]
    code = hashlib.sha256()
    for name in ('encoder.py','fused.py','fused.cu'):
        code.update(Path(__file__).with_name(name).read_bytes())
    return [CONDITIONING_VERSION, code.hexdigest(), os.getenv('MOSS_FUSION','auto'), assets]


def unsupported(case):
    if os.getenv('MOSS_CPU') or not case.get('te_gpu_encode', True) or (
            case.get('te_cpu_resident') and not case.get('album')):
        return 'CPU text encoder'
    if case.get('sampler') != 'euler' or case.get('scheduler') not in ('simple', 'normal', 'sgm_uniform'):
        return 'sampler or scheduler'
    if case.get('denoise', 1.) != 1. or case.get('accel_sigmas') not in (None, SIGMAS):
        return 'denoise or sigma override'
    if case.get('accel') and (case['steps'] != 4 or case['cfg'] != 1. or case['slg']):
        return 'accelerator preset'
    if case['width'] * case['height'] > 4194304:
        return 'pixel count'
    try:
        encoder_identity()
        models = case['models']
        if Path(models['dit']).name.lower() not in ('moss_image_base_bf16.safetensors',
                'moss_image_sft_bf16.safetensors', 'moss_image_sft_int8_convrot.safetensors'):
            return 'DiT variant'
        if header(models['te'])['model.language_model.embed_tokens.weight']['dtype'] != 'I8':
            return 'text weights'
        if header(models['vae'])['bn.running_mean']['shape'] != [128]:
            return 'VAE'
        dit = header(models['dit'])
        if dit['layers.41.proj.qkv.weight']['dtype'] not in ('I8', 'BF16'):
            return 'DiT format'
        for path, _, accel in adapters(case):
            if accel:
                family = 'base' if '_base_' in Path(models['dit']).name.lower() else 'sft'
                if not Path(path).stem.lower().startswith(f'moss_{family}_4step_rank_64_lora'):
                    return 'accelerator family'
            adapter_spec(header(path), accel)
    except (OSError, KeyError, ValueError, TypeError, IndexError):
        return 'missing asset or incompatible checkpoint'
    return ''


@lru_cache(maxsize=4)
def worker_available(executable):
    """Check the isolated worker environment once, without loading CUDA into Flask."""
    probe = """from importlib.util import find_spec
from pathlib import Path
import sys
spec = find_spec('transformers')
sys.exit(0 if spec and spec.origin and
         (Path(spec.origin).parent / 'models/qwen3_5/modeling_qwen3_5.py').is_file()
         and all(find_spec(m) for m in ('torch', 'safetensors', 'PIL', 'einops')) else 1)
"""
    try:
        return subprocess.run([executable, '-I', '-B', '-c', probe], timeout=10,
                              capture_output=True).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def select(case):
    policy = mode()
    if policy == 'comfy':
        return 'comfy', ''
    reason = unsupported(case)
    if not reason and not worker_available(os.getenv('MOSS_TORCH_PYTHON') or sys.executable):
        reason = 'Torch worker dependencies (including Qwen3.5)'
    if reason and policy == 'torch':
        raise ValueError(f'MOSS Torch 不支持当前任务 ({reason})')
    return ('comfy' if reason else 'torch'), reason
