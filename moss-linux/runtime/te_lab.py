"""Offline text-only expansion. No upstream calls, album writes or disk cache."""
import json
import os
from pathlib import Path
import re
import threading
import time

LENGTHS = {'short': ('35 to 55', 150), 'regular': ('65 to 95', 224), 'long': ('115 to 145', 310)}
RULE = ("You write a precise, vivid English image prompt in one paragraph of {length} words. "
        "Preserve the user's scene, identities, exact text on objects, timing and pose. "
        "Describe the visible moment, framing, materials, light and setting. No commentary, headers or lists.")
LITERALS = re.compile(r'“([^”\n]+)”|"([^"\n]+)"|「([^」\n]+)」|『([^』\n]+)』')
CONTROL = re.compile(r'<\||\|>|</?(?:think|analysis|reasoning)>|[\x00-\x08\x0b\x0c\x0e-\x1f]', re.I)
ID = re.compile('[0-9a-f]{32}')


# The model receives compact library references. The UI never supplies identity prose.
PERSON = re.compile(r'@([0-9]+)')


def people_for(terms):
    import knowledge
    if not isinstance(terms, dict) or not isinstance(terms.get('items', []), list):
        raise ValueError('人物列表无效')
    if any(not isinstance(row, dict) or row.get('kind') != 'character' for row in terms.get('items', [])):
        raise ValueError('离线扩写仅接收人物词条')
    state = knowledge.validate(terms)
    if not state['enabled'] or not state['items']:
        return []
    for item in state['items']:
        if item['weight'] and item['key'] not in knowledge.index('character'):
            raise ValueError(f"人物 @{item['slot']:02d} 已不在知识库，请重新选择")
    return sorted(knowledge.describe(state, include_artists=False), key=lambda r: r['number'])


def unquoted(text, change):
    chunks, at = [], 0
    for m in LITERALS.finditer(text):
        chunks.extend([change(text[at:m.start()]), m[0]])
        at = m.end()
    return ''.join(chunks) + change(text[at:])


def use_people(text, refs):
    names = {int(row['number']): row['text'] for row in refs}
    def resolve(match):
        raw = match[1]
        if len(raw) > 2 or not 1 <= int(raw) <= 20:
            raise ValueError('人物编号范围为 @01 到 @20')
        if int(raw) not in names:
            raise ValueError(f'人物 @{int(raw):02d} 未启用，请检查权重区')
        return ' ' + names[int(raw)] + ' '
    scene = unquoted(text, lambda part: PERSON.sub(resolve, part)).strip()
    if not refs:
        return scene
    roles = []
    for row in refs:
        name, work = row['text'], row['work']
        identity = name if not work or name.casefold().endswith(' (' + work.casefold() + ')') else f'{name} ({work})'
        traits = row['details'].removeprefix(work).lstrip(', ')
        if traits:
            identity += ': ' + traits
        if CONTROL.search(identity):
            raise ValueError('人物资料含有控制符，请检查词条')
        roles.append(identity)
    return 'Cast:\n' + '\n'.join(roles) + '\nScene: ' + scene


EDIT = ("Edit the supplied image prompt in English. Apply the requested change and only its necessary "
        "consequences. Preserve unrelated identities, positions, lighting, lettering and composition. "
        "Keep the exact stage of motion and who holds what. Return only the complete revised prompt.")


def adjusted_rule(rule, adjustment):
    """Add only the configured visual guidance, never the provider configuration."""
    if not adjustment:
        return rule
    if CONTROL.search(adjustment):
        raise ValueError('附加微调含控制符，请检查设置。')
    return rule + '\nAdditional visual guidance (keep the output format): ' + adjustment


def prompt_for(body, refs=(), adjustment=''):
    text, focus = body.get('text', ''), body.get('focus', '')
    length, mode = body.get('length', 'regular'), body.get('mode', 'custom')
    if (not isinstance(text, str) or len(text) > 4000 or not isinstance(focus, str)
            or len(focus) > 500 or not isinstance(length, str) or length not in LENGTHS
            or mode not in ('custom','edit') or CONTROL.search(text + focus)):
        raise ValueError('离线描述限 4000 字，指令限 500 字，请勿输入控制符。')
    text, focus = text.strip(), focus.strip()
    if mode == 'edit':
        if not text or not focus:
            raise ValueError('微调需要原稿和修改指令。')
        text = 'Original prompt: ' + text + '\nRequested change: ' + focus
    elif not text:
        text = focus
    elif focus:
        text += '\nVisual priority: ' + focus
    if not text:
        raise ValueError('请先输入画面描述。')
    number, limit = LENGTHS[length]
    rule = {'custom':RULE, 'edit':EDIT}[mode].format(length=number)
    if mode == 'edit':
        limit = 480
    if refs:
        rule += ' Name each cast member in full, with their series. Keep their actions separate. Scene overrides defaults.'
    labels = [''.join(parts) for parts in LITERALS.findall(text)]
    scene = use_people(text, refs)
    if labels:
        rule += ' Keep printed words exactly as supplied, in their original script. Never translate lettering.'
        if mode != 'edit':
            scene += '\nExact lettering: ' + ' / '.join(labels)

    return dict(scene=scene, rule=adjusted_rule(rule, adjustment), limit=limit, labels=labels)


def finish_caption(value, refs):
    import knowledge
    caption = value['prompt']
    if refs:
        visible = LITERALS.sub('', caption).casefold().replace('_',' ')
        missing = [r['number'] for r in refs if r['text'].casefold() not in visible]
        if missing:
            value['warnings'].append('请核对人物动作 ' + ' '.join('@'+n for n in missing))
        caption = knowledge.keep_identities(caption, refs)
    value['prompt'] = caption


def check_result(answer, labels, complete):
    if not answer or CONTROL.search(answer) or not re.search('[A-Za-z]{2,}', answer):
        raise ValueError('TE 没有返回可用英文正文，请精简后再试。')
    notes = []
    if not complete:
        raise ValueError('TE 回复被截断，请精简后重试。')
    if any(value not in answer for value in labels):
        notes.append('有引号内的原文未保留')
    prose = LITERALS.sub('', answer)
    for label in labels:
        prose = prose.replace(label, '')
    first = re.split(r'[。！？!?\r\n]|\.(?!\d)', prose, maxsplit=1)[0]
    if re.search(r'[\u3400-\u9fff]', first):
        notes.append('首句有中文，请检查画内文字')
    return notes


def infer(path, data, state=None, key=None):
    os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1')
    import torch
    from safetensors import safe_open
    from moss_torch import encoder, tokenizer_dir
    state = {} if state is None else state
    reused = 'model' in state
    if not torch.cuda.is_available() or (not reused and torch.cuda.mem_get_info()[0] < 11264 * 2**20):
        return {'error': '需要至少 11 GiB 空闲显存，请稍后再试。'}
    if not reused:
        torch.set_num_threads(4)
        free, total = torch.cuda.mem_get_info()
        torch.cuda.set_per_process_memory_fraction(min(0.95, (free - 512*2**20) / total))
    with torch.inference_mode():
        tok = state['tok'] if reused else encoder.tokenizer(tokenizer_dir())
        message = (f"<|im_start|>system\n{data['rule']}<|im_end|>\n"
                   f"<|im_start|>user\n{data['scene']}<|im_end|>\n"
                   "<|im_start|>assistant\n<think>\n\n</think>\n\n")
        ids = tok.encode(message, add_special_tokens=False)
        if len(ids) > 2048:
            return {'error': '超出离线扩写长度，请精简描述、附加微调或关闭全量 Tag。'}
        with safe_open(path, framework='pt', device='cpu') as f:
            if 'lm_head.comfy_quant' not in f.keys():
                return {'error': '此 TE 缺少可用的文本输出层。'}
            meta = json.loads(bytes(f.get_tensor('lm_head.comfy_quant').tolist()))
            if (meta.get('format'), meta.get('convrot'), meta.get('convrot_groupsize')) != ('int8_tensorwise', True, 256):
                return {'error': '离线扩写只支持当前格式的 INT8 TE。'}
            head = encoder.RowInt8(f.get_tensor('lm_head.weight').cuda(),
                                  f.get_tensor('lm_head.weight_scale').cuda(), False, encoder.rotation_matrix())
        if not reused:
            state.update(model=encoder.load_text(Path(path)), tok=tok, key=key)
        net = state['model']
        x = torch.tensor([ids], device='cuda')
        stops = {tok.convert_tokens_to_ids(k) for k in ('<|im_end|>', '<|endoftext|>')}
        cache, tokens = None, []
        for _ in range(data['limit']):
            out = net(input_ids=x, past_key_values=cache, use_cache=True)
            cache = out.past_key_values
            if cache is None:
                return {'error': 'TE 不支持增量生成。'}
            token = head(out.last_hidden_state[:, -1:, :])[0, 0].argmax().item()
            if token in stops:
                break
            tokens.append(token)
            x = torch.tensor([[token]], device='cuda')
        answer = tok.decode(tokens, skip_special_tokens=True).strip()
        try:
            if data.get('planning'):
                if not answer or token not in stops or CONTROL.search(answer):
                    raise ValueError('TE 构图计划不完整，请精简主题后重试。')
                notes = []
            else:
                notes = check_result(answer, data['labels'], token in stops)
        except ValueError as e:
            return {'error': str(e)}
        return dict(prompt=answer, warnings=notes, tokens=len(tokens), te_reused=reused,
                    peak=round(torch.cuda.max_memory_allocated()/2**30, 2))



# Local planning uses brief lines, never a long JSON answer. IDs, lengths, and
# resolutions belong to the queue. Each caption gets a fresh text-only forward.
def album_context(context):
    fields = [('Required', context['required']), ('May vary', context['vary']),
              ('Optional', context['optional']), ('Reference only', context['references'])]
    cast = []
    for ref in context['characters']:
        cast.append(', '.join(filter(None,(ref['text'], ref['details']))))
    def describe(item):
        return item if isinstance(item, str) else item.get('details') or item.get('text','')
    fields.append(('Style', ' / '.join(map(describe, context.get('knowledge', [])))))
    fields.append(('Cast', ' / '.join(cast)))
    text = '\n'.join(k+': '+v for k,v in fields if v)
    if CONTROL.search(text):
        raise ValueError('主题条件含有控制符')
    return text


def album_reply(frozen, task, usage, ask):
    import knowledge
    import caption_contract as captions
    context = frozen['copy_source']
    note = task['batch_request']
    scene = album_context(context) + ('\nThis batch: '+note if note else '')
    if CONTROL.search(scene):
        raise ValueError('主题条件含有控制符')
    def call(rule, content, limit, plan=False):
        rule = adjusted_rule(rule, frozen.get('adjustment', ''))
        result = ask(dict(rule=rule,scene=content,limit=limit,labels=[],planning=plan))
        usage['local_calls'] = usage.get('local_calls',0)+1
        usage['reuse'] = usage.get('reuse',0)+int(result.get('te_reused',False))
        if 'error' in result:
            raise ValueError(result['error'])
        usage['tokens'] = usage.get('tokens',0)+result['tokens']
        return result['prompt']
    if 'shots' not in task:
        n, ratios = task['count'], task['ratios']
        recent = task.get('recent',[])
        # Full earlier lines encourage a small greedy decoder to copy the entire
        # previous group verbatim. Rotate short framing cues instead.
        if recent:
            import secrets
            cues = ('对角线取景','局部细节','场景纵深','侧面轮廓','动作将起','前景框景','镜面反射',
                    '俯视几何','光影分区','平视近景','留白','高低落差','遮挡关系','远处剪影',
                    '低机位','长焦压缩','动静对照','逆光边缘','偏心构图','透视引导线')
            scene += '\n新一组。仅在允许变化的范围内参考这些构图方向：' + '、'.join(
                secrets.SystemRandom().sample(cues,n))
        rule = (f'为同一个主题构思 {n} 张独立画面。只输出 {n} 行，每行格式为 比例|中文构图简述。'
                f'比例只能从 {", ".join(ratios)} 选择。每行描述一个不同的瞬间，简述限40字。'
                '只改变允许变化的动作、视角和取景。每张都保持固定的数量、姿势和物件的相对位置。'
                '直接写画面，避免概括、编号、表头和解释。')
        raw = call(rule,scene,90*n+48,True)
        seen = {''.join(x.split()).casefold() for x in recent}
        shots = []
        for line in raw.splitlines():
            line = re.sub(r'^\s*(?:[-*•]|\d+[.、)）])\s*','',line).strip(' |｜*')
            m = re.fullmatch(r'(\d{1,2})\s*[:：]\s*(\d{1,2})\s*(?:[|｜,，、\-：:]|\s)\s*(.+)',line)
            if not m:
                continue
            ratio = m[1]+':'+m[2] if len(ratios)>1 else ratios[0]
            idea = m[3].strip(' |｜*')
            key = ''.join(idea.split()).casefold()
            if ratio not in ratios or not 3<=len(idea)<=320 or key in seen or CONTROL.search(idea):
                continue
            shots.append(dict(idea=idea,ratio=ratio))
            seen.add(key)
            if len(shots)==n:
                break
        if not shots:
            raise ValueError('TE 没有给出新的有效构图，请继续重试或调整主题')
        return {'shots':shots}

    shot, = task['shots']
    subject = context['characters']
    copy = captions.required_text(context['required'],note)
    rule = ('Write ONE standalone English image prompt, one natural paragraph, '
            + ('95 to 135' if len(subject)>1 else '70 to 105') + ' words. '
            'Show the planned instant and framing. Required facts and the batch request take priority. '
            'Keep every cast name, appearance, prop and action with its owner. Describe hand contact and '
            'visible light. Keep printed text verbatim in quotes. No headings, analysis, tags or numbering.')
    scene += '\nShot: '+shot['ratio']+' '+shot['idea']
    if copy:
        scene += '\nExact printed text: '+' / '.join(copy)
    raw = call(rule, scene, 360)
    text = captions.normalize(raw,scene,required=copy)
    if re.search(r'@\d{1,2}\b',LITERALS.sub('',text)):
        raise ValueError('TE 输出了未解析的人物编号，请重试')
    text = knowledge.keep_identities(text,subject)
    return {'shots':[{'id':shot['id'],'prompt':text}]}


def exchange(child, payload, path):
    child.stdin.write(json.dumps(dict(action='expand',te=str(path),payload=payload))+'\n')
    child.stdin.flush()
    for line in child.stdout:
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(msg,dict) and msg.get('stage') in ('expanded','request_error'):
            return msg
    return {}



class WarmTE:
    """An idle worker owns no GPU lease. Claim or evict it under the server lock."""
    seconds = 30

    def __init__(self, lock):
        self.lock = lock
        self.running = {}
        self.album_active = False
        self.worker = self.timer = None
        self.deadline = 0

    def __call__(self):
        with self.lock:
            return self.album_active or bool(self.running)

    def status(self):
        with self.lock:
            live = self.worker and self.worker.status()['running']
            return {'warm': bool(live), 'seconds_left': max(0, round(self.deadline-time.monotonic(), 1)) if live else 0}

    def take(self):
        with self.lock:
            worker, self.worker = self.worker, None
            if self.timer:
                self.timer.cancel()
                self.timer = None
            if worker and (time.monotonic() >= self.deadline or not worker.status()['running']):
                worker.stop()
                return None
            return worker

    def stop(self):
        with self.lock:
            worker = self.take()
            if worker:
                worker.stop()

    def park(self, worker):
        def expire():
            with self.lock:
                if self.timer is timer:
                    self.stop()
        with self.lock:
            self.stop()
            self.worker = worker
            self.deadline = time.monotonic() + self.seconds
            timer = self.timer = threading.Timer(self.seconds, expire)
            timer.daemon = True
            timer.start()


def register(app, *, lock, gpu, blocked, te_path, renderer, encoder, adjustment):
    from flask import request, jsonify
    from resident import ResidentRenderer
    session = WarmTE(lock)
    running = session.running
    resident = session.resident = ResidentRenderer(Path(__file__).resolve().parents[1])

    @app.post('/api/te-lab/cancel')
    def cancel_trial():
        body = request.get_json(silent=True)
        with lock:
            if not running or not isinstance(body, dict) or body.get('id') != running['id']:
                return jsonify(stopped=False)
            running['cancelled'] = True
            if running['process'].poll() is None:
                running['process'].kill()
            return jsonify(stopped=True)

    @app.post('/api/te-lab/expand')
    def expand_trial():
        body = request.get_json(silent=True)
        if (not isinstance(body, dict) or set(body) - {'id','text','focus','length','terms','mode'}
                or not isinstance(body.get('id'), str) or not ID.fullmatch(body['id'])):
            return jsonify(error='离线扩写请求无效，请刷新页面。'), 400
        try:
            refs = people_for(body.get('terms', {}))
            payload = prompt_for(body, refs, adjustment())
        except (ValueError, TypeError) as exc:
            return jsonify(error=str(exc)), 400
        started = time.monotonic()
        worker = watchdog = None
        acquired = keep = False
        try:
            with lock:
                path = te_path()
                if not path or not Path(path).is_file():
                    return jsonify(error='未找到管线的 TE 权重。'), 409
                if blocked() or not gpu.acquire(blocking=False):
                    return jsonify(error='生图、画册或另一条 TE 任务正在运行，请稍后再试。'), 409
                acquired = True
                renderer.stop()
                if encoder.status()['device'] == 'cuda':
                    encoder.stop()
                worker = session.take() or resident
                child = worker.start(backend='torch')
                running.update(id=body['id'], process=child, cancelled=False)
                def timeout():
                    with lock:
                        if running.get('process') is child and running.get('watchdog') is watchdog:
                            running['timeout'] = True
                            child.kill()
                watchdog = threading.Timer(150, timeout)
                watchdog.daemon = True
                running['watchdog'] = watchdog
                watchdog.start()
            event = exchange(child, payload, path)
            with lock:
                if running.get('timeout'):
                    return jsonify(error='TE 扩写超时，已停止。'), 504
                if running['cancelled']:
                    return jsonify(error='已停止，保留上次结果。'), 409
                if event.get('stage') != 'expanded':
                    raise RuntimeError('TE worker failed')
                value = event['result']
                if 'error' in value:
                    return jsonify(value), 422
                try:
                    finish_caption(value, refs)
                except ValueError as exc:
                    return jsonify(error=str(exc)), 422
                keep = True
                return jsonify(**value, seconds=round(time.monotonic()-started, 1))
        except (OSError, RuntimeError, ValueError, KeyError):
            return jsonify(error='TE 启动或推理失败，请检查权重和空闲显存。'), 503
        finally:
            if acquired:
                with lock:
                    if watchdog:
                        watchdog.cancel()
                    try:
                        if worker:
                            if keep and not running.get('cancelled') and not running.get('timeout'):
                                session.park(worker)
                            else:
                                worker.stop()
                    finally:
                        running.clear()
                        gpu.release()

    return session
