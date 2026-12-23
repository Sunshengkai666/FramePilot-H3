import json, urllib.request as U, urllib.error, time, os, subprocess, uuid, shutil, hashlib, threading
from pathlib import Path
from datetime import datetime
s = {'type': 'string'}

def schema(fields):
    return dict(type='object', properties=fields, required=list(fields), additionalProperties=False)
BASE = Path(__file__).resolve().parent
ROOT = Path(os.getenv('FRAMEPILOT_OUT', str(Path.home() / 'Videos' / 'FramePilot')))
PORTABLE = Path(os.getenv('COMFY_HOME', str(BASE / 'ComfyUI_windows_portable')))
HTTP = U.build_opener(U.ProxyHandler({}))
EXAMPLE = '校园奇幻短剧《纸船出发》。夕阳下的空教室，一张蓝色折纸小船自己在木桌上滑动。最后切到窗外的水洼，同一艘小船在倒映着天空的水面航行。无人、无对白，写实电影风，只有自然环境音。'

def api(path, data=None, port=8188, timeout=15):
    body = None if data is None else json.dumps(data).encode()
    req = U.Request(f'http://127.0.0.1:{port}/' + path, body, {'Content-Type': 'application/json'})
    try:
        with HTTP.open(req, timeout=timeout) as res:
            return json.loads(res.read() or b'{}')
    except urllib.error.HTTPError as e:
        raise RuntimeError(e.read().decode(errors='replace')[:400]) from e

def save(p, d):
    tmp = p.with_suffix('.writing')
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding='utf8')
    tmp.replace(p)

def ensure(port, log):
    path = 'system_stats' if port == 8188 else 'api/tags'
    try:
        return api(path, port=port, timeout=5)
    except urllib.error.URLError:
        pass
    if port == 8188:
        args = [str(PORTABLE / 'python_embeded/python.exe'), '-s', 'ComfyUI/main.py', '--windows-standalone-build', '--disable-auto-launch', '--disable-api-nodes', '--listen', '127.0.0.1', '--port', '8188']
    else:
        args = [shutil.which('ollama') or 'ollama', 'serve']
    log('正在启动本地服务 ' + str(port))
    ROOT.mkdir(exist_ok=True, parents=True)
    with (ROOT / f'{port}.log').open('ab') as f:
        proc = subprocess.Popen(args, cwd=PORTABLE if port == 8188 else BASE, stdout=f, stderr=f, creationflags=subprocess.CREATE_NO_WINDOW, env=dict(os.environ, HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', OLLAMA_HOST='127.0.0.1:11434'))
    for _ in range(120):
        time.sleep(1)
        try:
            return api(path, port=port, timeout=3)
        except urllib.error.URLError:
            if proc.poll() is not None:
                break
    raise RuntimeError(f'启动失败，查看 {ROOT}/{port}.log')

def plan(idea, count, vertical, log=print):
    if not idea.strip():
        raise ValueError('请写一句要求，例如 校园悬疑，剧情自由发挥')
    ensure(11434, log)
    fmt = schema(dict(片名=s, 画风=s, 角色与道具=s, 镜头=dict(type='array', minItems=count, maxItems=count, items=schema(dict(画面=s, 台词=s, 音效=s)))))
    prompt = f"你是短剧导演。用中文生成原创完整分镜，共{count}镜，每镜5秒，{('竖屏' if vertical else '横屏')}。尊重用户的剧情、风格、对白限制，不指定的自行创作。第一镜立即有动作，尾镜揭晓，避免梦醒。画风写颜色光线和美术风格；角色与道具仅写固定外貌特征。画面字段写地点、景别、画面主体位置、一个连续动作和运镜，明确出镜者，不跨镜引用。台词字段仅填一句实际说的话，最多12字，无则空字符串，音效写环境音。不要字幕、水印、屏幕文字。用户要求：" + idea[:1800]
    log('Qwen 正在编写分镜…')
    res = api('api/chat', dict(model=os.getenv('OLLAMA_MODEL', 'qwen3.5:9b'), messages=[dict(role='user', content=prompt)], format=fmt, think=False, stream=False, keep_alive=0, options=dict(num_ctx=8192, temperature=0.65)), 11434, 600)
    d = json.loads(res['message']['content'])
    if len(d['镜头']) != count or any((not x['画面'].strip() for x in d['镜头'])):
        raise ValueError('分镜不完整，请重新生成')
    d.update(要求=idea, 竖屏=vertical, 种子=uuid.uuid4().int % 100000000)
    folder = ROOT / datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    folder.mkdir(parents=True)
    save(folder / '剧本.json', d)
    return folder

def read(p):
    return json.loads(p.read_text(encoding='utf-8-sig'))

def spec(d, i):
    x = d['镜头'][i]
    desc = f"单一连续镜头。{d['画风']}。只让画面中提到的角色出镜，外观参考：{d['角色与道具']}。{x['画面']}。声音：{x['音效']}。"
    desc += ('普通话对白：“' + x['台词'] + '”。' if x['台词'] else '无旁白，无对白。') + '无字幕、无水印。'
    graph = read(BASE / 'h3_api.json')
    w, h = (480, 864) if d['竖屏'] else (864, 480)
    graph['5']['inputs'].update(prompt=desc, width=w, height=h)
    graph['6']['inputs']['noise_seed'] = d['种子'] + i + int(x.get('重拍', 0)) * 1000
    graph['14']['inputs']['filename_prefix'] = f"video/Drama_{d['种子']}_S{i + 1:02}"
    return graph

def submit(graph, project, agent=False):
    """Use one backend per shot. Do not auto-retry an ambiguous submission."""
    if not agent:
        return api('prompt', dict(prompt=graph, client_id='local_drama_' + project))['prompt_id']
    status = api('api/status', port=8190)
    if not status.get('comfy_online'):
        raise RuntimeError('请将 ComfyAgent 连到 127.0.0.1:8188')
    result = api('api/prompt', dict(api=graph, name='FramePilot H3', times=1, target='http://127.0.0.1:8188', seed=graph['6']['inputs']['noise_seed']), 8190, 60)
    if not result.get('ok') or not result.get('prompt_ids'):
        raise RuntimeError(str(result.get('msg') or result.get('error') or 'ComfyAgent 未返回任务 ID'))
    return result['prompt_ids'][0]

def render(folder, log=print, stop=None, agent=False):
    stop = stop or threading.Event()
    ensure(8188, log)
    d = read(folder / '剧本.json')
    total = len(d['镜头'])
    if not 1 <= total <= 12:
        raise ValueError('每次最多12镜')
    state = folder / '进度.json'
    history = read(state) if state.exists() else {}
    clips = []
    for i in range(total):
        if stop.is_set():
            return None
        graph = spec(d, i)
        key = hashlib.sha256(json.dumps(graph, sort_keys=True).encode()).hexdigest()[:16]
        file = folder / f'S{i + 1:02}_{key}.mp4'
        clips.append(file)
        if file.exists() and file.stat().st_size > 0:
            continue
        pid = history.get(key)
        if pid and (not api('history/' + pid)) and (not any((pid == item[1] for items in api('queue').values() for item in items))):
            pid = None
        if not pid:
            log(f'提交镜头 {i + 1}/{total}')
            job = submit(graph, folder.name, agent)
            pid = history[key] = job
            save(state, history)
        start = time.monotonic()
        while True:
            h = api('history/' + pid).get(pid)
            if h:
                if h['status']['status_str'] != 'success':
                    history.pop(key, None)
                    save(state, history)
                    raise RuntimeError(str([b.get('exception_message', '') for a, b in h['status']['messages'] if a == 'execution_error'])[:300] + ' 生成中断，可继续')
                info = h['outputs']['14']['images'][0]
                root = (PORTABLE / 'ComfyUI/output').resolve()
                src = (root / info['subfolder'] / info['filename']).resolve()
                if not src.is_relative_to(root):
                    raise ValueError('输出目录异常')
                tmp = file.with_suffix('.part')
                shutil.copyfile(src, tmp)
                tmp.replace(file)
                break
            elapsed = int(time.monotonic() - start)
            log(f'镜头 {i + 1}/{total} · 等待或生成中 {elapsed // 60:02}:{elapsed % 60:02}' + (' · 本镜结束后暂停' if stop.is_set() else ''))
            if elapsed > 7200:
                raise TimeoutError('等待过久，请检查 ComfyUI 队列')
            time.sleep(4)
    log('正在拼接画面和声音…')
    return join(folder, clips, d)

def join(folder, clips, d):
    cmd = [shutil.which('ffmpeg') or 'ffmpeg', '-hide_banner', '-loglevel', 'error', '-y']
    filters = []
    inputs = []
    subs = []

    def stamp(ms):
        return f'00:{ms // 60000:02}:{ms // 1000 % 60:02},{ms % 1000:03}'
    for i, file in enumerate(clips):
        cmd += ['-i', str(file)]
        filters.extend([f'[{i}:v]trim=end_frame=120,setpts=PTS-STARTPTS[v{i}]', f'[{i}:a]aresample=48000,apad,atrim=duration=5,asetpts=PTS-STARTPTS,afade=t=in:d=0.04,afade=t=out:st=4.90:d=0.1[a{i}]'])
        inputs.append(f'[v{i}][a{i}]')
        line = d['镜头'][i]['台词'].strip()
        if line:
            subs.append(f'{len(subs) + 1}\n{stamp(5000 * i + 300)} --> {stamp(5000 * i + 4650)}\n{line}\n\n')
    filters.append(''.join(inputs) + f'concat=n={len(clips)}:v=1:a=1[v][a]')
    tmp = folder / 'rendering.mp4'
    cmd += ['-filter_complex', ';'.join(filters), '-map', '[v]', '-map', '[a]', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '17', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '192k', '-movflags', '+faststart', str(tmp)]
    p = subprocess.run(cmd, creationflags=subprocess.CREATE_NO_WINDOW, capture_output=True)
    if p.returncode:
        raise RuntimeError(p.stderr.decode(errors='replace')[-450:])
    out = folder / ('成片_' + datetime.now().strftime('%H%M%S_%f') + '.mp4')
    tmp.replace(out)
    if subs:
        out.with_suffix('.srt').write_text(''.join(subs), encoding='utf-8-sig')
    return out

def release():
    try:
        if not any(api('queue').values()):
            api('free', dict(unload_models=True, free_memory=True))
    except Exception:
        pass
