"""Offline worker for the existing MOSS single and album job protocol."""
import argparse
from functools import lru_cache
import gc
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1')


class FrameworkGuard:
    def find_spec(self, fullname, path=None, target=None):
        root = fullname.split('.')[0]
        if root in {'comfy','comfyui','comfy_extras'} or (
                root == 'comfy_kitchen' and os.getenv('MOSS_INT8','').strip().lower() != 'kitchen'):
            raise ImportError(f'Unexpected framework import {fullname}')


sys.meta_path.insert(0, FrameworkGuard())
import torch
from PIL import PngImagePlugin, ImageStat
from moss_torch import VERSION, CONDITIONING_VERSION, adapters, stamp, tokenizer_dir, unsupported
from moss_torch import encoder, sampler, decoder

THREADS = min(6,torch.get_num_threads())
torch.set_num_threads(THREADS)


def progress(stage, **values):
    print(json.dumps(dict(stage=stage, backend='torch', **values)), flush=True)


def clear(cache):
    cache.clear()
    gc.collect()
    torch.cuda.empty_cache()


@lru_cache(maxsize=1)
def cached_tokenizer(path, revision):
    # The revision argument invalidates the tokenizer after a local asset change.
    return encoder.tokenizer(path)


def text_key(te):
    folder = tokenizer_dir()
    vocab = tuple(stamp(folder / name) for name in ('vocab.json','merges.txt','tokenizer_config.json'))
    return stamp(te), vocab


def encode(case, output, cache):
    te = case['models']['te']
    folder = tokenizer_dir()
    key = text_key(te)
    vocab = key[1]
    reused = cache.get('key') == key
    if not reused:
        if cache:
            clear(cache)
        progress('loading_text')
        tok = cached_tokenizer(folder, vocab) if os.getenv('MOSS_REUSE') == '1' else encoder.tokenizer(folder)
        cache.update(model=encoder.load_text(te), tok=tok, key=key)
    progress('encoding')
    negative = case.get('negative','')
    prompts = [case['prompt']]
    # Comfy consumes both branches even at CFG 1. Keep these files separate.
    bridge = case.get('te_bridge', False)
    if (bridge or case['cfg'] != 1) and cache.get('neg_prompt') != negative:
        prompts.append(negative)
    result = encoder.encode(cache['model'],cache['tok'],prompts)
    if len(result) > 1:
        cache.update(neg_prompt=negative, neg=result[1])
    values = {'version':CONDITIONING_VERSION, 'positive':result[0]}
    if bridge:
        def wrap(state):
            mask = torch.ones(state.shape[:2], dtype=torch.long, device='cpu')
            return [[state.float(), {'pooled_output': None, 'attention_mask': mask}]]
        values = {'positive': wrap(result[0]), 'negative': wrap(cache['neg'])}
    elif case['cfg'] != 1:
        values['negative'] = cache['neg']
    torch.save(values,output)
    progress('te_batch' if case.get('album') else 'te_encoded', te_pid=os.getpid(),
             te_device='cuda', te_reused=reused, te_peak_mib=round(torch.cuda.max_memory_allocated()/1048576),
             te_gpu_mib=round(torch.cuda.memory_allocated()/1048576))
    progress('encoded', output=str(output))


def enough_free(mib):
    torch.cuda.empty_cache()
    return torch.cuda.mem_get_info()[0] >= mib * 1048576


def encode_once(case, output, cache):
    # Reuse the renderer process and imports. Never hold the 7.5 GiB TE between jobs.
    if 'model' in cache and not enough_free(9216):
        clear(cache)
        progress('loading_text', dit_evicted=True)
    shared = 'model' in cache
    temporary = {}
    try:
        encode(case, output, temporary)
        return
    except torch.cuda.OutOfMemoryError:
        if not shared:
            raise
    finally:
        temporary.clear()
    # Leave the except block first so traceback references no longer pin activations.
    clear(cache)
    progress('loading_text', dit_evicted=True)
    encode(case, output, {})


def can_keep_dit(resident, backend, pixels):
    return (resident and backend in ('native','fast','kitchen')
            and 1048576 < pixels <= 4194304 and os.getenv('MOSS_RETAIN_DIT') == '1'
            and enough_free(7680))


def render(case, cond, output, cache, resident):
    saved = torch.load(cond, map_location='cpu', weights_only=True)
    if saved.get('version') != CONDITIONING_VERSION:
        raise ValueError('Incompatible conditioning cache')
    models = case['models']
    key = sampler.int8_dit.requested(), stamp(models['dit']), tuple((stamp(path), strength) for path, strength, _ in adapters(case))
    reused = cache.get('key') == key
    progress('loading_dit')
    if not reused:
        clear(cache)
        progress('dit_reloading')
        cache.update(model=sampler.load_dit(case),key=key)
    backend = cache['model'].int8_backend
    context, priority = sampler.int8_dit.attention_context(backend)
    progress('dit_ready', dit_pid=os.getpid(), dit_reused=reused, int8_backend=backend, sdpa=priority)
    def step(i):
        progress('sampling', step=i, total=case['steps'])
    step(0)
    with context:
        latent = sampler.sample(cache['model'],case,saved,step)
    progress('decoding', sampling_peak_mib=round(torch.cuda.max_memory_allocated()/1048576))
    large = case['width']*case['height'] > 1048576
    dtype = torch.bfloat16 if large else torch.float16
    if os.getenv('MOSS_VAE') == 'reference':
        dtype = torch.bfloat16 if large else torch.float32
    vae_key = stamp(models['vae']), dtype
    retained = can_keep_dit(resident, backend, case['width']*case['height'])
    if large and not retained:
        if resident:
            cache['model'].cpu()
        else:
            del cache['model']
        torch.cuda.empty_cache()
    if cache.get('vae_key') != vae_key:
        cache.pop('vae',None)
        cache.update(vae=decoder.load_vae(models['vae'],dtype),vae_key=vae_key)
    try:
        im = decoder.decode(cache['vae'],latent,compact=retained)
    except torch.cuda.OutOfMemoryError:
        if not retained:
            raise
        im = None
    except ArithmeticError:
        if dtype != torch.float16:
            raise
        im = None
    if im is None and retained:
        # Retry decoding alone. The sampled CPU latent is still available.
        retained = False
        cache['model'].cpu()
        torch.cuda.empty_cache()
        im = decoder.decode(cache['vae'],latent)
    if im is None:
        # Release failed decode activations before allocating FP32 buffers.
        cache.pop('vae')
        cache.update(vae=decoder.load_vae(models['vae'],torch.float32),vae_key=(vae_key[0],torch.float32))
        im = decoder.decode(cache['vae'],latent)
    if large and resident:
        torch.cuda.empty_cache()
        if not retained:
            cache['model'].cuda()
        progress('decoding', dit_retained=retained)
    if im.size != (case['width'],case['height']):
        raise ValueError('Decoder size mismatch')
    stats = ImageStat.Stat(im)
    std = (sum(stats.sum2)/(3*stats.count[0])-(sum(stats.mean)/3)**2)**.5
    if std < 2:
        raise ValueError('Decoded image is nearly uniform')
    info = PngImagePlugin.PngInfo()
    public = {k:case[k] for k in ('prompt','negative','width','height','steps','sampler','scheduler',
                                  'cfg','shift','slg','seed','accel','engine') if k in case}
    public.update(moss_torch=VERSION, int8_backend=backend, sdpa=priority)
    public['loras'] = [[Path(path).name,w] for path,w in case.get('loras',[])]
    info.add_text('moss',json.dumps(public,ensure_ascii=False))
    target = Path(output)
    temp = target.with_suffix('.png.part')
    try:
        im.save(temp,format='PNG',pnginfo=info,compress_level=1)
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)
    progress('complete', output=str(output), std=round(std,2))


@torch.inference_mode()
def handle(action, task, cache, resident):
    start = time.monotonic()
    case = json.loads(Path(task['case']).read_text(encoding='utf-8'))
    # A bridge task only encodes text. Its LoRA stack stays with the Comfy renderer.
    bridge = case.get('te_bridge') and (action in ('serve','encode') or task.get('action') == 'encode')
    reason = unsupported(dict(case, loras=[]) if bridge else case)
    if reason:
        raise ValueError(f'Unsupported torch case: {reason}')
    torch.cuda.reset_peak_memory_stats()
    if action == 'serve-render' and task.get('action') == 'encode':
        try:
            if 'tok' in cache:
                # Hand off the initialized interpreter, never the expansion weights.
                encode(case, task['output'], cache)
                if not case.get('album'):
                    cache.clear()
                    torch.cuda.set_per_process_memory_fraction(1.)
                    torch.set_num_threads(THREADS)
            else:
                encode_once(case,task['output'],cache)
        finally:
            gc.collect()
            torch.cuda.empty_cache()
        field = 'encoding_seconds'
    elif action in ('serve','encode'):
        encode(case,task['output'],cache)
        field = 'encoding_seconds'
    else:
        render(case,task['conditioning'],task['output'],cache,resident)
        field = 'render_seconds'
    progress('request_complete' if resident else 'finished',
             **{field:round(time.monotonic()-start,3)}, peak_gpu_mib=round(torch.cuda.max_memory_allocated()/1048576))


def main():
    p = argparse.ArgumentParser()
    p.add_argument('action',choices=('encode','render','serve','serve-render'))
    p.add_argument('case',nargs='?')
    p.add_argument('conditioning',nargs='?')
    p.add_argument('--output')
    args = p.parse_args()
    cache = {}
    if args.action.startswith('serve'):
        for line in sys.stdin:
            try:
                task = json.loads(line)
                if args.action == 'serve-render' and task.get('action') == 'expand':
                    from te_lab import infer
                    key = text_key(task['te'])
                    if cache.get('key') != key:
                        clear(cache)
                    torch.cuda.reset_peak_memory_stats()
                    result = infer(task['te'], task['payload'], cache, key)
                    # No request-scoped KV cache, tokens or output projection between calls.
                    gc.collect()
                    torch.cuda.empty_cache()
                    progress('expanded', result=result, held_mib=round(torch.cuda.memory_allocated()/1048576))
                    del result, task
                else:
                    handle(args.action,task,cache,True)
            except Exception as exc:
                clear(cache)
                progress('request_error',error=str(exc))
    else:
        task = vars(args)
        if args.action == 'encode':
            task['output'] = args.conditioning
        handle(args.action,task,cache,False)


if __name__ == '__main__':
    main()
