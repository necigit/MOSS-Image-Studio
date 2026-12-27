"""Opt-in DiT paths. Neither the text encoder nor checkpoint files are changed."""
from contextlib import nullcontext
import inspect
import os
import warnings
import zlib

import torch
from torch import nn

from . import fused
from .encoder import RowInt8


def requested():
    value = os.environ.get('MOSS_INT8', 'native').strip().lower()
    if value not in ('native', 'fast', 'kitchen'):
        raise ValueError('MOSS_INT8 must be native, fast or kitchen')
    return value


def resolve():
    mode = requested()
    if mode == 'native':
        return mode
    try:
        if mode == 'fast':
            if not hasattr(torch, '_int_mm') or not fused.kernels(torch.cuda.current_device()):
                raise RuntimeError('requires CUDA fusion and torch._int_mm')
        else:
            from comfy_kitchen import int8_linear
            from comfy_kitchen.tensor.int8 import TensorWiseINT8Layout as layout
            if not {'residual','residual_scale'} <= set(inspect.signature(int8_linear).parameters):
                raise RuntimeError('requires Kitchen with fused residual')
            # Check API and CUDA support before loading the full checkpoint.
            x = torch.zeros(32, 256, device='cuda', dtype=torch.bfloat16)
            data, params = layout.quantize(x.float(), convrot=True, convrot_groupsize=256,
                                           per_channel=True, stochastic_rounding=17)
            out = int8_linear(x, data, params.scale, convrot=True)
            if out.shape != (32,32) or not torch.isfinite(out).all():
                raise RuntimeError('failed Kitchen probe')
        return mode
    except torch.cuda.OutOfMemoryError:
        raise
    except (ImportError, AttributeError, OSError, RuntimeError, TypeError, ValueError) as exc:
        warnings.warn(f'INT8 {mode} unavailable ({exc}), using native')
        return 'native'


def layer_seed(name):
    return zlib.crc32(('diffusion_model.' + name).encode('utf8')) or 1


def fold_rotated(weight, scale, rotation, updates, seed):
    # W is already in the rotated basis. Only rotate LoRA's small input matrix.
    value = weight.float().mul_(scale)
    for down, up, strength in updates:
        rotated = (down.reshape(-1,256) @ rotation).reshape_as(down)
        value.addmm_(up, rotated, alpha=strength)
    scale = value.abs().amax(1, keepdim=True).clamp_min_(1.e-12).div_(127)
    # Stochastic rounding keeps small deltas in expectation, independently of image RNG.
    rng = torch.Generator(device=value.device).manual_seed(seed)
    noise = torch.rand(value.shape, generator=rng, dtype=value.dtype, device=value.device)
    weight = value.div_(scale).add_(noise).floor_().clamp_(-127,127).to(torch.int8)
    return weight, scale


class FastLinear(RowInt8):
    def forward(self, x, packed=None):
        if packed is not None:
            return self.int_project(x, packed)
        return super().forward(x)

    def pack(self, x):
        width = x.size(-1)
        if (width not in (3072,8192) or not x.is_cuda or x.dtype != torch.bfloat16
                or not x.is_contiguous() or not 0 < x.numel() < 2**30):
            return super().pack(x)
        ops = fused.kernels(x.device.index)
        if not ops:
            return super().pack(x)
        rows = x.numel() // width
        padded = (rows+31)//32*32
        q = x.new_empty((padded,width), dtype=torch.int8)
        scale = x.new_empty((rows,1), dtype=torch.float32)
        ops['pack_rot'](grid=(padded,1,1), block=(256,1,1), args=[x,q,scale,rows,width])
        return q, scale


class KitchenLinear(nn.Module):
    def __init__(self, weight, scale, updates, seed):
        super().__init__()
        from comfy_kitchen import int8_linear
        self.linear = int8_linear
        if updates is not None:
            from comfy_kitchen.tensor.int8 import TensorWiseINT8Layout as layout
            params = layout.Params(scale=scale, orig_dtype=torch.float32,
                                   orig_shape=tuple(weight.shape), convrot=True, convrot_groupsize=256)
            value = layout.dequantize(weight, params)
            for down, up, strength in updates:
                value.add_(torch.mm(up, down), alpha=strength)
            weight, params = layout.quantize(value, convrot=True, convrot_groupsize=256,
                                              per_channel=True, stochastic_rounding=seed)
            scale = params.scale
        self.register_buffer('weight',weight)
        self.register_buffer('scale',scale)

    def forward(self, x, **kwargs):
        return self.linear(x, self.weight, self.scale, convrot=True, **kwargs)


def combine_kitchen(model):
    # Only enable the block fast path when all six projections support it.
    for layer in model.layers:
        proj = layer.proj
        if all(isinstance(p, KitchenLinear) for p in proj.values()):
            weight = torch.cat([proj[c].weight for c in 'qkv'])
            scale = torch.cat([proj[c].scale for c in 'qkv'])
            proj['qkv'] = KitchenLinear(weight, scale, None, 0)
            for c in 'qkv':
                del proj[c]


def attention_context(mode):
    """Change dispatch priority only inside a serial DiT sample, never TE or VAE."""
    if mode not in ('fast','kitchen') or os.getenv('MOSS_SDPA') == 'default':
        return nullcontext(), 'default'
    try:
        from torch.nn.attention import sdpa_kernel, SDPBackend as B
        if (not torch.backends.cudnn.is_available() or not torch.backends.cudnn.enabled
                or torch.cuda.get_device_capability()[0] < 8
                or 'set_priority' not in inspect.signature(sdpa_kernel).parameters):
            return nullcontext(), 'default'
        order = [B.CUDNN_ATTENTION, B.FLASH_ATTENTION, B.EFFICIENT_ATTENTION, B.MATH]
        return sdpa_kernel(order, set_priority=True), 'cudnn_first'
    except (ImportError, AttributeError, TypeError, ValueError):
        return nullcontext(), 'default'


def projection(mode, name, weight, scale, rotation, updates):
    if scale.shape != (weight.shape[0],1):
        raise ValueError('Unexpected INT8 scale shape')
    seed = layer_seed(name)
    if mode == 'kitchen':
        return KitchenLinear(weight, scale, updates, seed)
    if mode != 'fast':
        raise ValueError('Unknown accelerated projection')
    if updates is not None:
        weight, scale = fold_rotated(weight, scale, rotation, updates, seed)
    return FastLinear(weight, scale, False, rotation)
