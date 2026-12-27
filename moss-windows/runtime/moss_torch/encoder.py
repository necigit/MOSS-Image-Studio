"""Local Qwen3.5-9B text-only encoder for row-scaled INT8 MOSS weights."""
import json
from . import fused
import torch
from torch import nn
import torch.nn.functional as F
from safetensors import safe_open


class RowInt8(nn.Module):
    def __init__(self, weight, scale, embedding, rotation):
        super().__init__()
        if scale.shape != (len(weight), 1):
            raise ValueError("Expected per-output-channel scales")
        self.register_buffer("weight", weight)
        self.register_buffer("scale", scale)
        self.embedding = embedding
        self.register_buffer('rotation', rotation)

    def rotate(self, x):
        return (x.reshape(-1, 256) @ self.rotation).view_as(x)

    def forward(self, x):
        if self.embedding:
            return (self.rotate(self.weight[x].float()) * self.scale[x]).bfloat16()
        # Bound temporary FP32 rotation and rowwise quantization on large canvases.
        if x.numel() > 16 * 1024**2 or (x.numel() // x.size(-1)) * self.weight.size(0) > 16 * 1024**2:
            rows = (16 * 1024**2) // max(x.size(-1), self.weight.size(0))
            parts = [self.project(a) for a in x.reshape(-1, x.size(-1)).split(rows)]
            return torch.cat(parts, dim=0).reshape(*x.shape[:-1], -1)
        return self.project(x)

    def pack(self, x):
        # ConvRot weights are already in the rotated basis. Rotate input only.
        a = self.rotate(x.float()).flatten(0, -2)
        packed = fused.quantize(a)
        if packed is not None:
            return packed
        scale = a.abs().amax(dim=1, keepdim=True).clamp_min(1e-12) / 127
        q = (a / scale).round().clamp_(-127, 127).to(torch.int8)
        return F.pad(q, (0, 0, 0, -len(q)%32)), scale

    def int_project(self, x, packed):
        q, scale = packed
        product = torch._int_mm(q, self.weight.t())[:len(scale)]
        y = fused.rescale(product, scale, self.scale, x.dtype)
        return y.reshape(*x.shape[:-1], -1)

    def project(self, x):
        if hasattr(torch, "_int_mm"):
            return self.int_project(x,self.pack(x))
        a = self.rotate(x.float()).flatten(0, -2)
        y = F.linear(a.bfloat16(), self.weight.bfloat16()).float() * self.scale.t()
        return y.to(x.dtype).reshape(*x.shape[:-1], -1)


def load_text(path):
    from transformers.models.qwen3_5.modeling_qwen3_5 import (
        Qwen3_5TextModel, Qwen3_5TextRotaryEmbedding, Qwen3_5TextConfig,
    )
    config = Qwen3_5TextConfig(use_cache=False, rope_parameters={
        "rope_type": "default", "rope_theta": 10000000.0,
        "partial_rotary_factor": 0.25, "mrope_section": [11, 11, 10],
    })
    with torch.device("meta"):
        model = Qwen3_5TextModel(config)
    model.rotary_emb = Qwen3_5TextRotaryEmbedding(config, device="cuda")
    rotation = rotation_matrix()
    with safe_open(str(path), framework="pt", device="cpu") as f:
        for name, param in list(model.named_parameters()):
            key = "model.language_model." + name
            weight = f.get_tensor(key).cuda()
            if weight.shape != param.shape:
                raise ValueError(f"Wrong shape for {key}")
            parent, attr = name.rsplit(".", 1)
            module = model.get_submodule(parent)
            if weight.dtype == torch.int8:
                if not isinstance(module, (nn.Embedding, nn.Linear)) or attr != "weight":
                    raise ValueError(f"Unexpected INT8 parameter {key}")
                spec = json.loads(bytes(f.get_tensor(key[:-6] + "comfy_quant").tolist()))
                if (spec.get("format"), spec.get("convrot"), spec.get("convrot_groupsize")) != ("int8_tensorwise", True, 256):
                    raise ValueError(f"Unsupported text quantization {key}")
                scale = f.get_tensor(key + "_scale").cuda()
                model.set_submodule(parent, RowInt8(weight, scale, isinstance(module, nn.Embedding), rotation))
            else:
                setattr(module, attr, nn.Parameter(weight, requires_grad=False))
    return model.eval()


def tokenizer(path):
    from transformers import Qwen2Tokenizer
    return Qwen2Tokenizer.from_pretrained(str(path), local_files_only=True)


def tokenize(tok, prompts):
    sequences = []
    for prompt in prompts:
        text = f"<|im_start|>user\n{prompt}<|im_end|>\n<|im_start|>assistant\n<think>\n"
        ids = tok.encode(text, add_special_tokens=False)
        if len(ids) >= 4096:
            raise ValueError("Prompt exceeds the 4096-token context")
        sequences.append(ids)
    return sequences


@torch.inference_mode()
def encode(model, tok, prompts):
    sequences = tokenize(tok, prompts)
    results = []
    for ids in sequences:
        state = model(input_ids=torch.tensor([ids], device="cuda"), use_cache=False).last_hidden_state
        if not torch.isfinite(state).all():
            raise ArithmeticError("Non-finite text embedding")
        results.append(state.cpu())
    return results


def rotation_matrix():
    # Normalized regular Hadamard transform of order 256.
    h = 0.5 - torch.eye(4, device='cuda').flip(1)
    h16 = torch.kron(h, h)
    rotation = torch.kron(h16, h16)
    return rotation
