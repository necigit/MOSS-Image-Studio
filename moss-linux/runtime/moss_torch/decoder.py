"""Inference only. Decode Flux2 KL latents without loading an encoder."""
import torch
import torch.nn.functional as F
from safetensors import safe_open
from PIL import Image


def load_vae(path, dtype=torch.float32):
    with safe_open(str(path), framework="pt", device="cpu") as f:
        return {k.removeprefix("decoder."): f.get_tensor(k).to("cuda", torch.float32 if k.startswith("bn.") else dtype)
                for k in f.keys() if k.startswith(("bn.running_", "decoder."))}


def stripe_conv(x, weight, bias):
    """3x3, stride 1, padding 1. Each internal boundary has one row of context."""
    n, _, h, w = x.shape
    result = x.new_empty((n, weight.size(0), h, w))
    step = (h + 7) // 8
    for lo in range(0, h, step):
        hi = min(h, lo + step)
        start = max(0, lo - 1)
        crop = x[:, :, start:hi + 1, :]
        value = F.conv2d(crop, weight, bias, padding=1)
        result[:, :, lo:hi, :].copy_(value[:, :, lo-start:hi-start, :])
        del value
    return result


@torch.inference_mode()
def decode(weights, latent, *, compact=False):
    def conv(x, name):
        w = weights[name + ".weight"]
        b = weights[name + ".bias"]
        if compact and w.shape[-2:] == (3,3) and x.numel() >= 320 * 1024**2:
            return stripe_conv(x, w, b)
        return F.conv2d(x, w, b, padding=w.size(-1) // 2)

    def norm(x, name):
        return F.group_norm(x, 32, weights[name + ".weight"], weights[name + ".bias"], eps=1e-6)

    def block(x, name):
        y = x
        for i in ("1", "2"):
            y = conv(F.silu(norm(y, name + ".norm" + i), inplace=compact), name + ".conv" + i)
        if x.shape[1] != y.shape[1]:
            x = conv(x, name + ".nin_shortcut")
        return y.add_(x) if compact else x + y

    def attend(x):
        h = norm(x, "mid.attn_1.norm")
        q, k, v = [conv(h, "mid.attn_1." + a).flatten(2).transpose(1, 2).unsqueeze(1).contiguous() for a in "qkv"]
        # The math SDPA fallback would otherwise allocate two full N x N matrices.
        # Chunk queries alone. Each query still attends to every key and value.
        chunk = max(1, (32 * 1024**2) // k.size(-2))
        parts = [F.scaled_dot_product_attention(part, k, v) for part in q.split(chunk, dim=-2)]
        y = torch.cat(parts, dim=-2).squeeze(1).transpose(1, 2).reshape_as(x)
        return x + conv(y, "mid.attn_1.proj_out")

    mean = weights["bn.running_mean"][:, None, None]
    std = (weights["bn.running_var"][:, None, None] + 1e-4).sqrt()
    x = F.pixel_shuffle(latent.cuda().float() * std + mean, 2)
    x = conv(conv(x.to(weights["conv_in.weight"].dtype), "post_quant_conv"), "conv_in")
    x = block(attend(block(x, "mid.block_1")), "mid.block_2")
    for level in (3, 2, 1, 0):
        for i in range(3):
            x = block(x, f"up.{level}.block.{i}")
        if level:
            x = conv(F.interpolate(x, scale_factor=2, mode="nearest"), f"up.{level}.upsample.conv")
    y = conv(F.silu(norm(x, "norm_out")), "conv_out")
    if not torch.isfinite(y).all():
        raise ArithmeticError("Non-finite output pixels")
    rgb = ((y[0].float().permute(1, 2, 0) + 1) * 127.5).clamp_(0, 255).round_().byte()
    return Image.fromarray(rgb.cpu().numpy())
