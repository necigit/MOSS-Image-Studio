"""Dense MOSS Euler FLOW inference, single-sample latent, optional skip guidance."""
from contextlib import ExitStack
import json
import math

from safetensors import safe_open
import torch
from torch import nn
import torch.nn.functional as F

from . import int8_dit, adapters, adapter_spec, header
from .dit import MOSSImageTransformer
from .encoder import RowInt8, rotation_matrix


def projections(src):
    for name in src.keys():
        if name.endswith(('.weight_scale', '.comfy_quant', '.comfy_attention.config')):
            continue
        w = src.get_tensor(name).cuda()
        scale = None
        if w.dtype == torch.int8:
            if not name.startswith('layers.') or '.proj.' not in name:
                raise ValueError(f'Unexpected quantized tensor {name}')
            meta = json.loads(bytes(src.get_tensor(name[:-6]+'comfy_quant').tolist()))
            if (meta.get('format'),meta.get('convrot'),meta.get('convrot_groupsize')) != ('int8_tensorwise',True,256):
                raise ValueError('Unsupported DiT quantization')
            scale = src.get_tensor(name + '_scale').cuda()
        elif name != 'rope.bands' and w.dtype != torch.bfloat16:
            raise ValueError(f'Unexpected DiT dtype for {name}')
        if name.startswith('layers.') and name.endswith('.proj.qkv.weight'):
            scales = scale.chunk(3) if scale is not None else [None]*3
            for label, part, s in zip('qkv', w.chunk(3), scales):
                yield name.replace('.qkv.', f'.{label}.'), part, s
        else:
            yield name, w, scale


def pairs(changes):
    for handle, keys, strength in changes:
        a = handle.get_tensor(keys['lora_down.weight']).cuda().float()
        b = handle.get_tensor(keys['lora_up.weight']).cuda().float()
        rank = a.size(0)
        alpha = handle.get_tensor(keys['alpha']).item() if 'alpha' in keys else rank
        if not math.isfinite(alpha):
            raise ValueError('Non-finite LoRA alpha')
        yield a, b, strength*alpha/rank


class AdaptedInt8(RowInt8):
    """Keep original quantization untouched. Evaluate low ranks in the input basis."""
    def __init__(self, weight, scale, rotation, changes):
        super().__init__(weight, scale, False, rotation)
        updates = list(pairs(changes))
        if updates:
            self.register_buffer('down', torch.cat([a.bfloat16() for a,b,f in updates],0))
            self.register_buffer('up', torch.cat([(b*f).bfloat16() for a,b,f in updates],1))

    def forward(self, x, packed=None):
        result = self.int_project(x,packed) if packed is not None else super().forward(x)
        if hasattr(self,'down'):
            result.add_(F.linear(F.linear(x, self.down), self.up))
        return result


def merge(weight, changes):
    if not changes:
        return weight
    x = weight.float()
    for a, b, factor in pairs(changes):
        x.addmm_(b, a, alpha=factor)
    return x.bfloat16()


@torch.inference_mode()
def load_dit(case):
    model = MOSSImageTransformer(device='meta', dtype=torch.bfloat16, operations=nn)
    model.int8_backend = 'bf16'
    expected = model.state_dict()
    changes = {}
    h = rotation_matrix()
    with ExitStack() as stack:
        def opened(path):
            return stack.enter_context(safe_open(str(path), framework='pt', device='cpu'))
        for path, strength, accel in adapters(case):
            table = adapter_spec(header(path), accel)
            handle = opened(path)
            for target, keys in table.items():
                changes.setdefault(target+'.weight', []).append((handle, keys, strength))
        for name, part, scale in projections(opened(case['models']['dit'])):
            if name not in expected or expected.pop(name).shape != part.shape:
                raise ValueError(f'Unexpected DiT parameter: {name}')
            patches = changes.pop(name, None) or []
            parent, attr = name.rsplit('.',1)
            if scale is not None:
                if model.int8_backend == 'bf16':
                    model.int8_backend = int8_dit.resolve()
                if model.int8_backend == 'native':
                    proj = AdaptedInt8(part, scale, h, patches)
                else:
                    proj = int8_dit.projection(model.int8_backend, name, part, scale, h,
                                               pairs(patches) if patches else None)
                model.set_submodule(parent, proj)
            elif name == 'rope.bands':
                model.rope.bands = part
            else:
                setattr(model.get_submodule(parent), attr, nn.Parameter(merge(part, patches), requires_grad=False))
    if changes or expected:
        raise ValueError(f'Unmatched LoRA or missing parameters: {list(changes)[:2]} {list(expected)[:2]}')
    if model.int8_backend == 'kitchen':
        int8_dit.combine_kitchen(model)
    return model.eval()


def schedule(case):
    if case.get('accel_sigmas') and case.get('accel'):
        return torch.tensor(case['accel_sigmas'], dtype=torch.float32)
    count, shift, kind = case['steps'], case['shift'], case['scheduler']
    def flow(t):
        return shift*t/(1+(shift-1)*t)
    if kind == 'simple':
        t = torch.tensor([1000-int(i*(1000/count)) for i in range(count)]) / 1000
    elif kind in ('sgm_uniform', 'normal'):
        end = flow(torch.tensor(.001))*1000
        t = torch.linspace(1000, end, count + int(kind=='sgm_uniform'))[:count] / 1000
    else:
        raise ValueError(f'Unknown scheduler {kind}')
    return torch.cat((flow(t), torch.zeros(1)))


@torch.inference_mode()
def sample(net, case, states, callback):
    rng = torch.Generator(device='cpu').manual_seed(case['seed'])
    x = torch.randn(1,128,case['height']//16,case['width']//16,
                    generator=rng,dtype=torch.float32).cuda()
    def prepare(name):
        return net.prepare(states[name].to('cuda',torch.bfloat16),x.size(2),x.size(3))
    positive = prepare('positive')
    cfg = case['cfg']
    if cfg != 1:
        negative = prepare('negative')
    sigmas = schedule(case).cuda()
    for step, (t, next_t) in enumerate(zip(sigmas[:-1], sigmas[1:]), 1):
        model_input = x.bfloat16()
        velocity = net(model_input, t*1000, positive).float()
        if cfg != 1:
            other = net(model_input, t*1000, negative, skip_layer=22 if case['slg'] else None).float()
            velocity = other + cfg*(velocity-other)
        x.add_(velocity*(next_t-t))
        callback(step)
    if not torch.isfinite(x).all():
        raise ArithmeticError('Non-finite latent')
    return x.cpu()
