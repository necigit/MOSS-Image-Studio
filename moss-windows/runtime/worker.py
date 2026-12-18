import argparse
import ctypes
import gc
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.umask(0o022)
sys.path.insert(0, str(ROOT / 'pipeline'))
import bootstrap
import numpy as np
import torch
from PIL import Image, PngImagePlugin
import comfy.sd
import comfy.sample
import comfy.utils
import comfy.model_management as mm
from comfy_extras.nodes_model_advanced import ModelSamplingSD3
from comfy_extras.nodes_slg import SkipLayerGuidanceDiTSimple
from weights import load_dit, load_text


def progress(stage, **values):
    print(json.dumps({'stage': stage, **values}), flush=True)


def encode(case, output, clip=None, negative_cache=None):
    import comfy.model_management as mm
    gpu_batch = bool(case.get('album') and case.get('te_gpu_encode', True) and not os.getenv('MOSS_CPU'))
    if clip is None:
        progress('loading_text')
        # 常驻 RAM（不占显存）；每次编码 staging 上卡、编完退回——微基准：CPU 编码 41.8s → GPU 2.5s
        clip = load_text(case['models']['te'], 'default' if gpu_batch else 'cpu')
    staged = False
    if not gpu_batch and case.get('te_gpu_encode', True) and not os.getenv('MOSS_CPU'):
        try:
            mm.load_models_gpu([clip])   # PCIe 秒级上卡
            staged = True
            progress('te_staged_gpu')
        except Exception:
            staged = False               # 上卡失败（显存紧张）退回 CPU 编码，保出图
    try:
        positive_tokens = clip.tokenize(case['prompt'])
        negative_tokens = clip.tokenize(case['negative'])
        if len(positive_tokens['qwen35_9b'][0]) >= 4096:
            raise ValueError('Prompt reaches the 4096-token limit; shorten it before encoding')
        progress('encoding')
        positive = clip.encode_from_tokens_scheduled(positive_tokens)
        if case.get('album'):
            progress('te_batch', te_device=str(clip.patcher.load_device), te_pid=os.getpid(),
                     te_gpu_mib=round(torch.cuda.memory_allocated()/1048576) if gpu_batch else 0)
        if negative_cache is not None and case['negative'] in negative_cache:
            negative = negative_cache[case['negative']]
        else:
            negative = clip.encode_from_tokens_scheduled(negative_tokens)
            if negative_cache is not None:
                negative_cache.clear()
                negative_cache[case['negative']] = negative
        torch.save({'positive': positive, 'negative': negative}, output)
    finally:
        if staged:
            mm.unload_all_models()       # 退回 RAM，显存归零给渲染
    progress('encoded', output=str(output))
    return clip


def _trim_heap():
    gc.collect()
    try:
        ctypes.CDLL('libc.so.6').malloc_trim(0)
    except Exception:
        pass


def _drop_cpu_backup(model):
    """常驻 DiT 全量上卡后丢弃 ComfyUI 的 CPU unpatched backup (~9.5G) 与 LoRA patches (~0.6G)。
    serve_render 每次切换底座/LoRA 都会整模型重建，不需要 unpatch 复用；
    丢弃后已合并 LoRA 的权重稳居显存，若极端高分辨率触发 partially_unload 也会把已合并权重直接迁 CPU 再回卡，不会重复打 LoRA。"""
    inner = getattr(model, 'model', None)
    if inner is None or getattr(inner, 'model_lowvram', False):
        return
    if hasattr(model, 'backup') and model.backup:
        model.backup.clear()
    if hasattr(model, 'patches') and model.patches:
        model.patches.clear()
    if hasattr(inner, 'current_weight_patches_uuid'):
        inner.current_weight_patches_uuid = model.patches_uuid
    _trim_heap()


def serve_render():
    """DiT 常驻显存渲染服务：跨任务复用显存里的权重，签名变化自动驱离重载。"""
    cache = {}
    torch.set_num_threads(min(8, os.cpu_count() or 1))
    for line in sys.stdin:
        started = time.monotonic()
        try:
            task = json.loads(line)
            case = json.loads(Path(task['case']).read_text(encoding='utf-8'))
            with torch.inference_mode():
                render(case, task['conditioning'], task['output'], cache)
            progress('request_complete', render_seconds=round(time.monotonic() - started, 2))
        except Exception as error:
            cache.clear()
            mm.unload_all_models()
            mm.soft_empty_cache()
            _trim_heap()
            progress('request_error', error=str(error))


def serve():
    clip = None
    identity = None
    negative_cache = {}
    torch.set_num_threads(min(8, os.cpu_count() or 1))
    for line in sys.stdin:
        started = time.monotonic()
        try:
            task = json.loads(line)
            case = json.loads(Path(task['case']).read_text(encoding='utf-8'))
            model = Path(case['models']['te'])
            current = (str(model), model.stat().st_size, model.stat().st_mtime_ns)
            reused = clip is not None and identity == current
            if not reused:
                clip = None
                negative_cache.clear()
            with torch.inference_mode():
                clip = encode(case, task['output'], clip, negative_cache)
            identity = current
            progress('request_complete', te_reused=reused, te_pid=os.getpid(), encoding_seconds=round(time.monotonic() - started, 2))
        except Exception as error:
            clip = None
            negative_cache.clear()
            progress('request_error', error=str(error))


def build_model(case):
    if case.get('accel'):
        # 加速档（SFT 4 步 eDMD+LADD 蒸馏 LoRA，rank 64，强度 1.0）
        model = load_dit(case['models']['dit'])
        progress('loading_lora')
        lora, lora_metadata = comfy.utils.load_torch_file(case['models']['accel_lora'], safe_load=True, return_metadata=True)
        model, _ = comfy.sd.load_lora_for_models(model, None, lora, 1.0, 0, lora_metadata=lora_metadata)
    else:
        model = load_dit(case['models']['dit'])
    # 权重区用户 LoRA（cart kind='lora' 项）：按序合并，强度随行；扳机词服务端已提到 prompt 最前
    for lora_path, strength in case.get('loras') or []:
        progress('loading_lora')
        lora_sd = comfy.utils.load_torch_file(lora_path, safe_load=True)
        model, _ = comfy.sd.load_lora_for_models(model, None, lora_sd, float(strength), 0)
    model = ModelSamplingSD3().patch(model, case['shift'])[0]
    if case.get('slg', True):
        model = SkipLayerGuidanceDiTSimple.execute(model, 0.0, 1.0, '', '22')[0]
    return model


def render(case, conditioning, output, cache=None):
    resident = cache is not None
    progress('loading_dit')
    if resident:
        # 常驻档：同签名直接复用显存里的 DiT；签名变化（质量/加速档切换、shift/slg 变化）驱离重载
        key = (case['models']['dit'], case['models'].get('accel_lora'),
               case.get('accel'), case['shift'], case.get('slg', True),
               tuple(map(tuple, case.get('loras') or [])))
        reused = cache.get('key') == key and cache.get('model') is not None
        if not reused:
            progress('dit_reloading')
            cache['model'] = None
            cache['vae'] = None
            cache['trimmed_key'] = None
            mm.unload_all_models()
            mm.soft_empty_cache()
            _trim_heap()
            cache['model'] = build_model(case)
            cache['key'] = key
        model = cache['model']
        progress('dit_ready',dit_pid=os.getpid(),dit_reused=reused)
    else:
        model = build_model(case)
    saved = torch.load(conditioning, map_location='cpu', weights_only=True)
    vae = cache.get('vae') if resident else None
    latent = torch.zeros([1, 128, case['height'] // 16, case['width'] // 16], device=mm.intermediate_device())
    progress('sampling', step=0, total=case['steps'])
    def callback(step, denoised, noisy, total):
        progress('sampling', step=step + 1, total=total)
    noise = comfy.sample.prepare_noise(latent, case['seed'])
    sampler = case.get('sampler', 'euler')
    scheduler = case.get('scheduler', 'simple' if case.get('accel') else 'sgm_uniform')
    sigmas = None
    if case.get('accel') and case.get('accel_sigmas'):
        raw_sigmas = [float(x) for x in case['accel_sigmas']]
        if len(raw_sigmas) == case['steps'] + 1:
            sigmas = torch.tensor(raw_sigmas, dtype=torch.float32)
    samples = comfy.sample.sample(model, noise, case['steps'], case['cfg'], sampler, scheduler, saved['positive'], saved['negative'], latent, denoise=case.get('denoise', 1.0), sigmas=sigmas, callback=callback, disable_pbar=True, seed=case['seed'])
    if not torch.isfinite(samples).all():
        raise ValueError('Non-finite sampled latent')
    if resident and cache.get('trimmed_key') != key:
        _drop_cpu_backup(model)
        _trim_heap()
        cache['trimmed_key'] = key
    if not resident:
        mm.unload_all_models()
    progress('decoding')
    if vae is None:
        vae = comfy.sd.VAE(comfy.utils.load_torch_file(case['models']['vae']))
        if resident:
            cache['vae'] = vae
    pixels = vae.decode(samples)
    if not torch.isfinite(pixels).all():
        raise ValueError('Non-finite decoded pixels')
    array = np.clip(pixels[0].cpu().numpy() * 255, 0, 255).astype(np.uint8)
    if float(array.std()) < 2:
        raise ValueError('Decoded image is nearly uniform; output rejected')
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text('moss', json.dumps({key: value for key, value in case.items() if key != 'models'}, ensure_ascii=False))
    Image.fromarray(array).save(output, pnginfo=metadata)
    progress('complete', output=str(output), std=float(array.std()))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['encode', 'render', 'serve', 'serve-render'])
    parser.add_argument('case', nargs='?')
    parser.add_argument('conditioning', nargs='?')
    parser.add_argument('--output')
    args = parser.parse_args()
    if args.action == 'serve':
        serve()
        sys.exit(0)
    if args.action == 'serve-render':
        serve_render()
        sys.exit(0)
    case = json.loads(Path(args.case).read_text(encoding='utf-8'))
    started = time.monotonic()
    with torch.inference_mode():
        if args.action == 'encode':
            encode(case, args.conditioning)
        else:
            render(case, args.conditioning, args.output)
    progress('finished', seconds=round(time.monotonic() - started, 2))
