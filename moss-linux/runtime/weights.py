import json

import torch
import comfy.utils
from moss_native import loaders

_FP8_FORMATS = {
    torch.float8_e4m3fn: 'float8_e4m3fn',
    torch.float8_e5m2: 'float8_e5m2',
}


def normalize(values, split_qkv=False):
    # 社区新导出（ComfyUI 新原生保存）带 model.diffusion_model. 前缀，moss 命名空间不带——
    # 先剥前缀再进后续管线；rope.bands 缺失时模型按配置动态生成（实测无害）。
    _P = 'model.diffusion_model.'
    if any(k.startswith(_P) for k in values):
        values = {k[len(_P):] if k.startswith(_P) else k: v for k, v in values.items()}
    if split_qkv:
        for key in list(values):
            if key.startswith('layers.') and '.proj.qkv.' in key:
                tensor = values.pop(key)
                if key.endswith('.comfy_quant') or tensor.dim() == 0:
                    # 元数据 / per-tensor 标量 scale 不可切分，q/k/v 共享同一份
                    for name in ('q', 'k', 'v'):
                        values[key.replace('.qkv.', f'.{name}.')] = tensor.clone()
                else:
                    for name, chunk in zip(('q', 'k', 'v'), tensor.chunk(3, dim=0)):
                        values[key.replace('.qkv.', f'.{name}.')] = chunk.contiguous()
    # 社区 FP8 导出（miaomiao 系列）：fp8 weight + per-tensor weight_scale，但无 comfy_quant
    # 元数据——合成一份让 ops 走量化反解路径，否则 fp8 原样进 linear 直接报错。
    for key in list(values):
        if key.endswith('.weight') and values[key].dtype in _FP8_FORMATS:
            prefix = key[:-7]
            if prefix + '.weight_scale' in values and prefix + '.comfy_quant' not in values:
                conf = json.dumps({'format': _FP8_FORMATS[values[key].dtype]}).encode('utf-8')
                values[prefix + '.comfy_quant'] = torch.tensor(list(conf), dtype=torch.uint8)
    for key in list(values):
        if key.endswith('.weight') and values[key].dtype == torch.int8:
            prefix = key[:-7]
            if prefix + '.weight_scale' not in values:
                raise ValueError(f'INT8 tensor missing scale: {key}')
            if prefix + '.comfy_quant' not in values:
                raise ValueError(f'INT8 tensor missing quantization metadata: {key}')
    return values


def state(path, split_qkv=False):
    return normalize(comfy.utils.load_torch_file(str(path)), split_qkv)


def load_dit(path):
    return loaders.load_model_state(state(path, True), None, False)


def load_text(path, device='default'):
    return loaders.load_clip_state(state(path), device, False, loaders.MOSSImageTokenizer, {})
