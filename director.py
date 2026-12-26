import base64, json, urllib.request as U, urllib.error, time, os, subprocess, uuid, shutil, hashlib, threading
from pathlib import Path
from datetime import datetime
s = {'type': 'string'}

def schema(fields):
    return dict(type='object', properties=fields, required=list(fields), additionalProperties=False)
BASE = Path(__file__).resolve().parent
def output_root():
    configured = os.getenv('FRAMEPILOT_OUT')
    if configured:
        return Path(configured).expanduser().resolve()
    if os.name == 'nt' and Path('D:/').is_dir():
        return Path('D:/AI/短剧作品')
    return Path.home() / 'Videos' / 'FramePilot'


ROOT = output_root()


def _portable():
    """定位 ComfyUI 便携版安装根目录。
    为什么要找而不是写死：本项目自带的 ComfyUI_windows_portable 只是个空壳，
    真正的 ComfyUI（含角色参考图 output/chars/）装在别处；写死一个绝对路径，
    换台机器或换次安装就又找不到图了。
    顺序：环境变量 COMFY_HOME → 常见安装位置 → 项目内老布局。
    「像」的判据：既有 python_embeded/python.exe，也有 ComfyUI 子目录。"""
    def looks_like(p):
        return bool(p) and (p / 'python_embeded/python.exe').exists() and (p / 'ComfyUI').is_dir()

    cands = []
    if os.getenv('COMFY_HOME'):
        cands.append(Path(os.environ['COMFY_HOME']))
    cands += [BASE / 'ComfyUI_windows_portable',
              Path('D:/AI/setup/ComfyUI_windows_portable'),
              Path('D:/AI/ComfyAgent/ComfyUI'),
              Path('E:/Tools/ComfyUI_windows_portable')]
    for p in cands:
        if looks_like(p):
            return p
    if os.getenv('COMFY_HOME'):
        return Path(os.environ['COMFY_HOME'])
    return BASE / 'ComfyUI_windows_portable'


PORTABLE = _portable()

try:
    import cv2  # 抽帧用它，不开子进程，避开 Windows 上刚写完的 mp4 被 ffmpeg 拒绝访问
except Exception:
    cv2 = None

HTTP = U.build_opener(U.ProxyHandler({}))
EXAMPLE = '校园奇幻短剧《纸船出发》。夕阳下的空教室，一张蓝色折纸小船自己在木桌上滑动。最后切到窗外的水洼，同一艘小船在倒映着天空的水面航行。无人、无对白，写实电影风，只有自然环境音。'
FRAME = 24            # H3 成片帧率
SHOT = 124            # 默认每镜帧数，124 帧约 5 秒
SHOT_MAX = 362        # 模型训练长度上限，约 15 秒
REFS_PER_CHAR = 2     # 每个角色送进模型的参考照片张数
AGENT_PORT = 8190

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

def snap(frames):
    """H3 只吃 17n+5 的帧数，把任意帧数吸附到最近的合法值。"""
    n = max(0, round((frames - 5) / 17))
    return int(min(SHOT_MAX, max(5, 17 * n + 5)))

def secs(frames):
    return round(frames / FRAME, 2)

def cards(port=AGENT_PORT, timeout=20):
    """读取 ComfyAgent 内置角色卡。返回 {id: 卡片}，未装 ComfyAgent 时返回空。"""
    try:
        res = api('api/characters', port=port, timeout=timeout)
    except Exception:
        return {}
    return {c['id']: c for c in res.get('characters', [])}

def stage(cid, card, input_dir=None):
    """把角色卡的参考照片复制进 ComfyUI input，返回可直接给 LoadImage 的文件名。"""
    input_dir = Path(input_dir) if input_dir else PORTABLE / 'ComfyUI/input'
    input_dir.mkdir(parents=True, exist_ok=True)
    out = input_dir / 'fp'
    out.mkdir(exist_ok=True)
    names = []
    for i, rel in enumerate((card.get('refs') or [])[:REFS_PER_CHAR], 1):
        src = (PORTABLE / 'ComfyUI/output' / rel)
        if not src.exists():
            src = (PORTABLE / 'ComfyUI' / rel)
        if not src.exists():
            raise FileNotFoundError(f'角色 {cid} 的参考图不存在：{rel}')
        dst = out / f'{cid}_{i}{src.suffix}'
        if not dst.exists() or dst.stat().st_size != src.stat().st_size:
            shutil.copyfile(src, dst)
        names.append(str(dst.relative_to(input_dir).as_posix()))
    return names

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

def on_battery():
    """笔记本在用电池吗？用电池时 GPU 会被功耗墙压住（实测 SM 只有 ~1.1GHz、30W，
    插电时能到 2.5GHz 以上），同一镜渲染时间会翻两三倍。返回 (是否电池, 原因说明)。"""
    try:
        p = subprocess.run(['powershell.exe', '-NoProfile', '-Command',
                            'Get-CimInstance -Namespace root\\wmi -ClassName BatteryStatus'
                            ' | Select-Object -First 1 -ExpandProperty PowerOnline'],
                           creationflags=subprocess.CREATE_NO_WINDOW, capture_output=True, timeout=15)
        online = (p.stdout or b'').decode(errors='replace').strip().lower()
        if online.startswith('false'):
            return True, ''
        if online.startswith('true'):
            return False, ''
        err = (p.stderr or b'').decode(errors='replace').strip()[:120]
        return None, f'powershell 退出码 {p.returncode}{("：" + err) if err else ""}'
    except Exception as e:
        return None, f'{type(e).__name__}: {e}'


def power_note(log):
    """渲染前把供电情况说出来——不然「怎么今天这么慢」会变成一个查半天的悬案。
    查不出来时也把原因说出来：查不出供电，往往同时意味着「这个进程起不了子进程」，
    那后面抽帧、拼接都会失败，早说一句比事后查半天强。"""
    batt, why = on_battery()
    if batt:
        log('提醒：现在是电池供电，笔记本会把显卡功耗压到 1/3 左右，同样一镜要慢两三倍。插上电源能立刻恢复满速。')
    elif batt is False:
        log('供电正常（已接电源），显卡跑满速。')
    else:
        log(f'供电查询失败（{why}）——这通常意味着当前进程被限制了创建子进程，接下来抽帧和拼接可能会失败。')


def plan(idea, count, vertical, cast=None, log=print):
    if not idea.strip():
        raise ValueError('请写一句要求，例如 校园悬疑，剧情自由发挥')
    ensure(11434, log)
    roster = cast or []
    names = [c['id'] for c in roster]
    fields = dict(画面=s, 台词=s, 音效=s)
    if names:
        fields.update(人物=dict(type='array', items=dict(type='string', enum=names)),
                      说话人=dict(type='string', enum=names + ['']))
    fmt = schema(dict(片名=s, 画风=s, 角色与道具=s, 世界=s,
                      镜头=dict(type='array', minItems=count, maxItems=count, items=schema(fields))))
    cast_line = ''
    if names:
        cast_line = ('本片固定角色（id｜外貌｜性格）：'
                     + '；'.join(f"{c['id']}｜{c.get('lock', '')}｜{c.get('note', '')}" for c in roster)
                     + '。每个镜头的“人物”字段只填这几位 id，画面必须出现该镜“人物”里的角色；“说话人”只有在台词非空时填一个 id。')
    prompt = (f"你是短剧导演。用中文生成原创完整分镜，共{count}镜，每镜5秒，"
              f"{('竖屏' if vertical else '横屏')}。尊重用户的剧情、风格、对白限制，不指定的自行创作。"
              f"第一镜立即有动作，尾镜揭晓，避免梦醒。画风写颜色光线和美术风格；角色与道具仅写固定外貌特征。"
              f"画面字段写地点、景别、画面主体位置、一个连续动作和运镜，明确出镜者，不跨镜引用。"
              f"台词字段仅填一句实际说的话，最多12字，无则空字符串，音效写环境音。不要字幕、水印、屏幕文字。"
              + cast_line + "用户要求：" + idea[:1800])
    log('Qwen 正在编写分镜…')
    res = api('api/chat', dict(model=os.getenv('OLLAMA_MODEL', 'qwen3.5:9b'), messages=[dict(role='user', content=prompt)], format=fmt, think=False, stream=False, keep_alive=0, options=dict(num_ctx=8192, temperature=0.65)), 11434, 600)
    d = json.loads(res['message']['content'])
    if len(d['镜头']) != count or any((not x['画面'].strip() for x in d['镜头'])):
        raise ValueError('分镜不完整，请重新生成')
    for x in d['镜头']:
        x.setdefault('音效', '')
        x.setdefault('台词', '')
        if names:
            x['人物'] = [c for c in (x.get('人物') or []) if c in names] or [names[0]]
            if x.get('台词', '').strip() and not x.get('说话人'):
                x['说话人'] = x['人物'][0]
        elif '人物' in x:
            x.pop('人物')
    d.update(要求=idea, 竖屏=vertical, 种子=uuid.uuid4().int % 100000000)
    if roster:
        d['角色表'] = {c['id']: dict(锁=c.get('lock', ''), 参考=stage(c['id'], cards().get(c['id']) or {})) for c in roster}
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
    graph['5']['inputs'].update(prompt=desc, width=w, height=h, length=snap(x.get('帧数', SHOT)))
    graph['6']['inputs']['noise_seed'] = d['种子'] + i + int(x.get('重拍', 0)) * 1000
    graph['14']['inputs']['filename_prefix'] = f"video/Drama_{d['种子']}_S{i + 1:02}"
    return graph

def _raw_photo_cast(d, i, anchor):
    """本镜哪些角色还需要把角色卡原照送进模型。

    默认每镜都送。项目设了「原照只定妆」且本镜由上一镜末帧接力时，
    只在上一镜没出场的角色（新入镜）才带原照；已出场的角色直接延续末帧，
    不再把原照反复喂给模型、把每一镜的开头都拉回照片里的正面站姿。
    """
    cast = set(d['镜头'][i].get('人物') or [])
    if not anchor or i <= 0 or not d.get('原照只定妆'):
        return cast
    return cast - set(d['镜头'][i - 1].get('人物') or [])


def refspec(d, i, anchor=None, table=None):
    """参考图工作流：用角色卡的真实照片定妆，用上一镜末帧接力。"""
    x = d['镜头'][i]
    table = table if table is not None else d.get('角色表') or {}
    cast = x.get('人物') or []
    raw_cast = _raw_photo_cast(d, i, anchor)
    files, labels, orders, pictured = [], [], [], set()
    locks = {}
    n = 0
    for cid in cast:
        card = table.get(cid) or {}
        lock = card.get('锁') or (cards().get(cid) or {}).get('lock') or ''
        if lock:
            locks[cid] = lock
        refs = card.get('参考') or stage(cid, cards().get(cid) or {})
        if cid in raw_cast:
            for fn in refs[:REFS_PER_CHAR]:
                n += 1
                files.append((fn, str(100 + n), n))
                labels.append(f'<Picture {n}> 是 {cid} 的定妆参考照片。')
                pictured.add(cid)
        if cid not in orders:
            orders.append(cid)
    line = (x.get('台词') or '').strip()
    if line:
        who = x.get('说话人') or (orders[0] if orders else '')
        others = [c for c in orders if c != who]
        if who in orders:
            speech = f'普通话对白（由 {who} 开口说出）：“{line}”。'
            if others:
                speech += f'画面中只有 {who} 的嘴在动，' + '、'.join(others) + '保持闭嘴。'
        else:
            speech = (f'画外音（由 {who} 用普通话在画外说出，画面中不要出现 {who}）：“{line}”。'
                      '画面中所有角色都保持闭嘴，只听到画外音。')
    else:
        speech = '无旁白，无对白。'
    world = d.get('世界') or ''
    if anchor:
        start = ('本镜从上一镜的最后一帧直接接演，属于同一段连续时间、同一个场景、同一次连续表演；'
                 '开场站位、服装和光线沿用上一镜，不要回到定妆照的姿势。')
    else:
        start = f'本镜是一场戏里的第 {i + 1} 段。'
    no_photo = [cid for cid in orders if cid not in pictured]
    lock_text = '；'.join(f'{cid}：{locks[cid]}' for cid in orders if cid in locks)
    desc = (f'{world}{start}单一连续镜头。{d["画风"]}。' + ' '.join(labels) + ' '
            + ('带参考图的角色，其五官、发型、眼镜、脸型和体型必须和对应参考照片里的人完全一致。' if pictured else '')
            + (f'角色外貌稳定描述：{lock_text}。' if lock_text else '')
            + ('没有附原照的已出场角色，五官、发型、眼镜、体型直接延续上一镜末帧，保持同一张脸。'
               if no_photo else '')
            + '本镜出场角色：' + '、'.join(orders) + '。' + x['画面'] + '。'
            + f'声音：{x["音效"]}。' + speech + '无字幕、无水印、无屏幕文字。')
    h3 = read(BASE / 'h3_api.json')
    w, h = (480, 864) if d['竖屏'] else (864, 480)
    g = {k: h3[k] for k in ('1', '2', '3', '4', '15')}
    ri = dict(clip=['2', 0], vae=['3', 0], prompt=desc, width=w, height=h,
              length=snap(x.get('帧数', SHOT)), ref_image_size=x.get('参考尺寸', 'match'))
    for fn, lid, slot in files:
        g[lid] = dict(class_type='LoadImage', inputs=dict(image=fn))
        ri[f'ref_images.ref_image_{slot}'] = [lid, 0]
    g['5'] = dict(class_type='MiniMaxH3ReferenceToVideo', inputs=ri)
    g['6'] = dict(class_type='RandomNoise', inputs=dict(noise_seed=d['种子'] + i + int(x.get('重拍', 0)) * 1000))
    g['8'] = dict(class_type='KSamplerSelect', inputs=dict(sampler_name='res_multistep'))
    g['9'] = dict(class_type='BasicScheduler', inputs=dict(model=['15', 0], scheduler='simple', steps=8, denoise=1.0))
    if anchor:
        g['16'] = dict(class_type='LoadImage', inputs=dict(image=anchor))
        g['17'] = dict(class_type='MiniMaxH3AddGuide', inputs=dict(
            positive=['5', 0], latent=['5', 1], vae=['3', 0], image=['16', 0], frame_idx=0))
        cond = ['17', 0]
    else:
        cond = ['5', 0]
    g['7'] = dict(class_type='BasicGuider', inputs=dict(model=['15', 0], conditioning=cond))
    g['10'] = dict(class_type='SamplerCustomAdvanced', inputs=dict(
        noise=['6', 0], guider=['7', 0], sampler=['8', 0], sigmas=['9', 0], latent_image=['5', 1]))
    g['11'] = dict(class_type='VAEDecode', inputs=dict(samples=['10', 0], vae=['3', 0]))
    g['12'] = dict(class_type='VAEDecodeAudio', inputs=dict(samples=['10', 0], vae=['4', 0]))
    g['13'] = dict(class_type='CreateVideo', inputs=dict(images=['11', 0], audio=['12', 0], fps=float(FRAME)))
    g['14'] = dict(class_type='SaveVideo', inputs=dict(
        video=['13', 0], filename_prefix=f"video/FramePilot_S{i + 1:02}", format='mp4', codec='h264'))
    return g

def shot_graph(d, i, anchor=None, table=None):
    """按镜头内容自动选工作流：本镜角色都有可用参考照片就锁脸，否则退回纯文本。"""
    x = d['镜头'][i]
    tab = table if table is not None else (d.get('角色表') or {})
    cast = x.get('人物') or []
    if cast and all(((tab.get(c) or {}).get('参考')) for c in cast):
        return refspec(d, i, anchor, tab)
    return spec(d, i)

_FF_TRACE = []       # 每次 ffmpeg 调用的留痕，排查用。由 webui 的 /api/fftrace 读走。


def _ff(args, tries=6):
    """跑一条 ffmpeg 命令，失败就退避重试。
    为什么要重试：这些命令都是在刚写完的 mp4 上跑的，Windows 上文件句柄有时还没
    释放干净，ffmpeg 会直接以「退出码 5（拒绝访问）」失败——退避重试通常就好。
    真正的问题（文件损坏、命令写错）重试也会照样失败，最后由 RuntimeError 抛出。"""
    last = None
    for n in range(tries):
        t0 = time.time()
        p = subprocess.run(args, creationflags=subprocess.CREATE_NO_WINDOW, capture_output=True)
        _FF_TRACE.append({'n': n, 'rc': p.returncode, 'sec': round(time.time() - t0, 2),
                          'out': str(args[-1]) if args else '',
                          'stderr': (p.stderr or b'').decode(errors='replace')[:300],
                          'stdout': (p.stdout or b'').decode(errors='replace')[:200]})
        if p.returncode == 0:
            return p
        last = p
        time.sleep(0.4 * (n + 1))
    detail = (last.stderr or b'').decode(errors='replace').strip()[-450:]
    if not detail:
        # 偶发情况：ffmpeg 进程直接被系统拒了，连错误输出都没有。把命令头带上，好排查。
        detail = '（ffmpeg 没有输出错误信息）命令：' + ' '.join(str(a) for a in args[:9])
    raise RuntimeError(f'ffmpeg 失败（码 {last.returncode}）：{detail}')


def _grab(clip, which='last', width=None):
    """用 OpenCV 抓一帧：which='last' 取末帧（接力锚点用），'mid' 取中间帧（质检样张用）。
    为什么不用 ffmpeg 抽帧：这些视频都是刚写完的，Windows 上文件句柄有时还没松开，
    ffmpeg 子进程会被系统拒绝（退出码 5）。OpenCV 是同进程内读文件，完全绕开这件事。
    读不出来（比如 cv2 没装、文件坏了）就返回 None，由调用方退回 ffmpeg。"""
    if cv2 is None:
        return None
    cap = cv2.VideoCapture(str(clip))
    try:
        if not cap.isOpened():
            return None
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if n <= 0:
            return None
        cap.set(cv2.CAP_PROP_POS_FRAMES, n - 1 if which == 'last' else n // 2)
        ok, frame = cap.read()
        if not ok and which == 'last' and n > 1:
            cap.set(cv2.CAP_PROP_POS_FRAMES, n - 2)   # 末帧偶尔读不出，退一格再试
            ok, frame = cap.read()
        if not ok or frame is None:
            return None
        if width and frame.shape[1] > width:
            h = max(1, int(frame.shape[0] * width / frame.shape[1]))
            frame = cv2.resize(frame, (width, h), interpolation=cv2.INTER_AREA)
        return frame
    except Exception:
        return None
    finally:
        cap.release()


def _write_img(frame, dst, quality=88):
    """把 OpenCV 的帧写成 jpg。走 imencode + bytes 落盘，中文路径也不会出错。"""
    ok, buf = cv2.imencode('.jpg', frame, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    if not ok:
        raise RuntimeError('抽出的帧编码失败')
    Path(dst).write_bytes(buf.tobytes())


def middle_frame(clip, folder, tag):
    """抽视频中间那一帧当质检样张。中间帧最不容易拍到转场或空白。"""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / f'qual_{tag}.jpg'
    frame = _grab(clip, 'mid', width=432)
    if frame is not None:
        _write_img(frame, out)
        return out
    _ff([shutil.which('ffmpeg') or 'ffmpeg', '-y', '-v', 'error', '-i', str(clip),
         '-vf', 'thumbnail,scale=432:-1', '-frames:v', '1', '-q:v', '3', str(out)])
    return out


def qc(d, i, clip, folder, log=print):
    """用本地视觉模型看一眼成片：人像对不对、有没有多手多脚、有没有字幕水印。
    返回 (是否通过, 理由)。本地模型判定不可靠时不拦人，只把理由说出来让人自己决定。"""
    x = d['镜头'][i]
    img = middle_frame(clip, folder, f'{i + 1:02}')
    table = d.get('角色表') or {}
    cast = x.get('人物') or []
    locks = [f'{c}（{table.get(c, {}).get("锁", "")[:50]}）' for c in cast]
    want = ('本镜应出现：' + '、'.join(locks) + '。' if locks else '本镜可以没有人。')
    q = (f'你是短剧质检员。画面要求：{x["画面"][:120]}。{want}'
         f'只看这三点：1) 该出现的人脸数量对不对、像不像描述的外貌（发型眼镜肤色）；'
         f'2) 有没有明显崩坏（多手多脚、脸变形、肢体错位）；3) 有没有字幕、水印、屏幕文字。'
         f'如果三点都没问题，只回答“通过”。有问题就回答“问题：”加一句具体描述。')
    try:
        b = base64.b64encode(img.read_bytes()).decode()
        res = api('api/chat', dict(model=os.getenv('OLLAMA_MODEL', 'qwen3.5:9b'),
                                   messages=[dict(role='user', content=q, images=[b])],
                                   stream=False, think=False, keep_alive=0,
                                   options=dict(num_ctx=4096, temperature=0)), 11434, 300)
        txt = (res['message']['content'] or '').strip().replace('\n', ' ')
    except Exception as e:
        log(f'质检跳过：{type(e).__name__}')
        return True, ''
    ok = txt.startswith('通过') or txt.startswith('没问题')
    return ok, txt[:160]


def last_frame(clip, folder, tag):
    """抽视频最后一帧，落到 ComfyUI input，返回可作为锚点的文件名。
    优先级：OpenCV 同进程读（最稳，不受句柄影响）→ ffmpeg -sseof 退避重试 → ffmpeg -ss 定位。
    三层都留着是因为接力一旦在这一小步断掉，后面整镜就白渲染了。"""
    input_dir = PORTABLE / 'ComfyUI/input'
    input_dir.mkdir(parents=True, exist_ok=True)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    png = folder / f'anchor_{tag}.png'
    ff = shutil.which('ffmpeg') or 'ffmpeg'

    frame = _grab(clip, 'last')
    if frame is not None:
        _write_img(frame, png, quality=92)
    else:
        try:
            _ff([ff, '-y', '-v', 'error', '-sseof', '-0.06', '-i', str(clip),
                 '-frames:v', '1', '-q:v', '2', str(png)])
        except RuntimeError:
            dur = clip_duration(clip)
            _ff([ff, '-y', '-v', 'error', '-ss', f'{max(0.0, dur - 0.05):.3f}', '-i', str(clip),
                 '-frames:v', '1', '-q:v', '2', str(png)])
        if not png.exists() or png.stat().st_size == 0:
            raise RuntimeError('最后一帧没抽出来，接力无法继续')
    dst = input_dir / f'fp_anchor_{tag}.jpg'
    shutil.copyfile(png, dst)
    return dst.name


def clip_duration(clip):
    """问 ffprobe 这个视频多少秒。拿不到就回 0，调用方会退化成从头抽帧。"""
    try:
        p = subprocess.run([shutil.which('ffprobe') or 'ffprobe', '-v', 'error', '-select_streams', 'v:0',
                            '-show_entries', 'format=duration', '-of', 'default=nw=1:nk=1', str(clip)],
                           creationflags=subprocess.CREATE_NO_WINDOW, capture_output=True)
        return float((p.stdout or b'0').decode().strip() or 0)
    except Exception:
        return 0.0


_GRAPH_CACHE = {}

def object_info(timeout=25):
    """ComfyUI 的节点清单，缓存一次，用来对照字段。"""
    if 'oi' not in _GRAPH_CACHE:
        _GRAPH_CACHE['oi'] = api('object_info', timeout=timeout)
    return _GRAPH_CACHE['oi']


def precheck(graph, oi=None, strict=True):
    """在提交之前把这份图的毛病挑出来：节点不存在、字段对不上、连线断头、帧数不合法、开关参数冲突。
    返回问题列表，空列表表示可以提交。

    strict=False 时用于离线场景（本机没开 ComfyUI、或单测里把网络挡掉）：
    拿不到节点表就只做本地能查的部分（连线、帧数、图片），不把「查不到节点」当成错误，
    免得把「ComfyUI 暂时没起来」误判成「工作流坏了」。"""
    bad = []
    try:
        oi = oi or object_info()
    except Exception:
        if strict:
            raise
        oi = None
    if not isinstance(graph, dict) or not all(isinstance(v, dict) for v in graph.values()) or len(graph) < 2:
        return ['这不像一份完整工作流']

    out_slots = {}
    if oi:
        for nid, node in graph.items():
            ctype = (node or {}).get('class_type')
            if ctype not in oi:
                bad.append(f'节点 {nid} 的 {ctype} 在本机 ComfyUI 里不存在')
                continue
            inp = (node.get('inputs') or {})
            spec = oi[ctype]['input']
            req, opt = list(spec.get('required') or {}), list(spec.get('optional') or {})
            out_slots[nid] = len(oi[ctype].get('output', []))
            allowed = set(req) | set(opt)
            if any('.' in k for k in inp):
                allowed |= {k for k in inp if '.' in k}
            missing = [k for k in req if k not in inp]
            if missing:
                bad.append(f'节点 {nid}（{ctype}）缺少必填：{"、".join(missing)}')
            extra = [k for k in inp if k not in allowed]
            if extra:
                bad.append(f'节点 {nid}（{ctype}）多了它不认识的字段：{"、".join(extra)}')

    # 帧数规则与工程与否无关，离线也照查
    for nid, node in graph.items():
        for k in ('length',):
            inp = (node.get('inputs') or {})
            if k in inp and not isinstance(inp[k], (list, tuple)):
                try:
                    if snap(int(inp[k])) != int(inp[k]):
                        bad.append(f'节点 {nid} 的帧数 {inp[k]} 不是 17n+5，模型会报错')
                except (TypeError, ValueError):
                    bad.append(f'节点 {nid} 的帧数不是整数')

    for nid, node in graph.items():
        for k, v in (node.get('inputs') or {}).items():
            if not (isinstance(v, (list, tuple)) and len(v) == 2 and isinstance(v[0], str)):
                continue
            src, slot = v
            if src not in graph:
                bad.append(f'节点 {nid} 的 {k} 指向不存在的节点 {src}')
            elif src in out_slots and slot >= out_slots[src]:
                bad.append(f'节点 {nid} 的 {k} 用了 {src} 的第 {slot} 路输出，但它只有 {out_slots[src]} 路')

    inp_dir = PORTABLE / 'ComfyUI/input'
    if inp_dir.exists():      # 没有这个目录说明 ComfyUI 还没铺开，此时不拿图片说事
        for nid, node in graph.items():
            if node.get('class_type') == 'LoadImage':
                name = (node.get('inputs') or {}).get('image')
                if isinstance(name, str) and not (inp_dir / name).exists():
                    bad.append(f'节点 {nid} 要用的图片 {name} 不在 ComfyUI/input 里')
    for nid, node in graph.items():
        if node.get('class_type') == 'MiniMaxH3AddGuide' and not (node.get('inputs') or {}).get('vae'):
            bad.append(f'节点 {nid} 钉帧时没接 vae，末帧会对不上色')
    return bad



def submit(graph, project, agent=False, check=True):
    """提交前先预检：结构、连线、长度、节点字段都对得上才发，省一次白跑。
    check=False 用于已经自己做过预检、或离线测试的场景。"""
    if check:
        problems = precheck(graph)
        if problems:
            raise ValueError('预检未通过：' + '；'.join(problems[:4]))
    if not agent:
        return api('prompt', dict(prompt=graph, client_id='local_drama_' + project))['prompt_id']
    status = api('api/status', port=8190)
    if not status.get('comfy_online'):
        raise RuntimeError('请将 ComfyAgent 连到 127.0.0.1:8188')
    result = api('api/prompt', dict(api=graph, name='FramePilot H3', times=1, target='http://127.0.0.1:8188', seed=graph['6']['inputs']['noise_seed']), 8190, 60)
    if not result.get('ok') or not result.get('prompt_ids'):
        raise RuntimeError(str(result.get('msg') or result.get('error') or 'ComfyAgent 未返回任务 ID'))
    return result['prompt_ids'][0]

def take(d, i, folder, history, state, anchor, agent, stop, log):
    """渲染第 i 镜并等它落地，返回文件路径。密钥变化视为新任务，缓存里找不到就重新提交。"""
    x = d['镜头'][i]
    total = len(d['镜头'])
    frames = snap(x.get('帧数', SHOT))
    graph = shot_graph(d, i, anchor)
    key = hashlib.sha256(json.dumps(graph, sort_keys=True).encode()).hexdigest()[:16]
    file = folder / f'S{i + 1:02}_{key}.mp4'
    if file.exists() and file.stat().st_size > 0:
        return file
    pid = history.get(key)
    if pid and (not api('history/' + pid)) and (not any((pid == item[1] for items in api('queue').values() for item in items))):
        pid = None
    if not pid:
        log(f'提交镜头 {i + 1}/{total}' + (f' · {secs(frames)}秒' if frames != SHOT else '') + (' · 接力' if anchor else ''))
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
            return file
        elapsed = int(time.monotonic() - start)
        log(f'镜头 {i + 1}/{total} · 等待或生成中 {elapsed // 60:02}:{elapsed % 60:02}' + (' · 本镜结束后暂停' if stop.is_set() else ''))
        if elapsed > 7200:
            raise TimeoutError('等待过久，请检查 ComfyUI 队列')
        if stop.is_set():
            return None
        time.sleep(4)


def render(folder, log=print, stop=None, agent=False, retake=0):
    """retake>0 时，每镜出片后先用本地视觉模型质检，不合格就换种子重拍，最多 extra 次。"""
    stop = stop or threading.Event()
    ensure(8188, log)
    power_note(log)
    folder = Path(folder)
    d = read(folder / '剧本.json')
    total = len(d['镜头'])
    if not 1 <= total <= 12:
        raise ValueError('每次最多12镜')
    state = folder / '进度.json'
    history = read(state) if state.exists() else {}
    clips = []
    anchor = None
    report = []
    if d.get('原照只定妆'):
        log('原照只定妆：角色首次入镜时用原照，后续镜头靠上一镜末帧接力。')
        if not (d.get('接力') or any(x.get('接力') for x in d['镜头'])):
            log('提醒：没有开启接力，原照仍会在每一镜重复使用。')
    for i in range(total):
        if stop.is_set():
            return None
        x = d['镜头'][i]
        file = take(d, i, folder, history, state, anchor, agent, stop, log)
        if file is None:
            return None
        clips.append(file)
        if retake and x.get('人物'):
            tries = 0
            while tries < retake:
                ok, why = qc(d, i, file, folder, log)
                if ok:
                    log(f'镜头 {i + 1} 质检通过')
                    break
                tries += 1
                log(f'镜头 {i + 1} 质检不过：{why} → 换种子重拍（第 {tries} 次）')
                x['重拍'] = int(x.get('重拍', 0)) + 1
                save(folder / '剧本.json', d)
                file.unlink(missing_ok=True)
                file = take(d, i, folder, history, state, anchor, agent, stop, log)
                if file is None:
                    return None
                clips[-1] = file
            else:
                report.append({'镜': i + 1, '理由': why, '样张': f'qual_{i + 1:02}.jpg'})
        if i < total - 1 and (x.get('接力') or d.get('接力')):
            anchor = last_frame(file, folder, str(i + 1))
    if report:
        log('这些镜头质检仍未通过，建议人工看一眼：' + '；'.join(f"第 {r['镜']} 镜（{r['理由']}）" for r in report))
    log('正在拼接画面和声音…')
    return join(folder, clips, d)

def join(folder, clips, d):
    cmd = [shutil.which('ffmpeg') or 'ffmpeg', '-hide_banner', '-loglevel', 'error', '-y']
    filters = []
    inputs = []
    subs = []

    def stamp(ms):
        return f'00:{ms // 60000:02}:{ms // 1000 % 60:02},{ms % 1000:03}'
    start_ms = 0
    for i, file in enumerate(clips):
        # 用实际帧数算秒数，别用 secs() 的四舍五入值：10.125 秒会被写成 10.12，
        # 再乘回 24 帧并取整就只剩 242 帧，每镜悄悄丢 1 帧。下面 trim 直接按帧数裁。
        frames = snap(d['镜头'][i].get('帧数', SHOT))
        dur = frames / FRAME
        cmd += ['-i', str(file)]
        filters.extend([f'[{i}:v]trim=end_frame={frames},setpts=PTS-STARTPTS[v{i}]',
                        f'[{i}:a]aresample=48000,apad,atrim=duration={dur},asetpts=PTS-STARTPTS,'
                        f'afade=t=in:d=0.04,afade=t=out:st={dur - 0.1:.2f}:d=0.1[a{i}]'])
        inputs.append(f'[v{i}][a{i}]')
        line = d['镜头'][i]['台词'].strip()
        if line:
            subs.append(f'{len(subs) + 1}\n{stamp(start_ms + 300)} --> {stamp(start_ms + int(dur * 1000) - 350)}\n{line}\n\n')
        start_ms += int(dur * 1000)
    filters.append(''.join(inputs) + f'concat=n={len(clips)}:v=1:a=1[v][a]')
    tmp = folder / 'rendering.mp4'
    cmd += ['-filter_complex', ';'.join(filters), '-map', '[v]', '-map', '[a]', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '17', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '192k', '-movflags', '+faststart', str(tmp)]
    p = _ff(cmd)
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

def roster_from(ids, port=AGENT_PORT):
    """按角色 id 从 ComfyAgent 角色卡拼出演员表。"""
    got = cards(port)
    out = []
    for cid in ids:
        card = got.get(cid)
        if not card:
            raise ValueError(f'找不到角色卡：{cid}')
        out.append(dict(id=cid, lock=card.get('lock', ''), note=card.get('cn_note', '')))
    return out

def cli(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog='director', description='FramePilot H3 命令行：一句中文，直接出片。')
    ap.add_argument('idea', nargs='?', default=EXAMPLE, help='剧情要求，只写题材也可以')
    ap.add_argument('-s', '--seconds', type=int, default=10, help='成片总时长（秒），默认 10')
    ap.add_argument('-e', '--each', type=int, default=5, help='每镜时长（秒），取 5/10/12/15，默认 5')
    ap.add_argument('-n', '--shots', type=int, default=0, help='直接指定镜数，覆盖总时长推算')
    ap.add_argument('-p', '--portrait', action='store_true', help='竖屏 9:16')
    ap.add_argument('-c', '--cast', default='', help='角色 id，逗号分隔，例如 actor_a,actor_b')
    ap.add_argument('-r', '--relay', action='store_true', help='接力长镜头：上一镜末帧钉住下一镜开头')
    ap.add_argument('--agent', action='store_true', help='经 ComfyAgent 提交（任务页可见）')
    ap.add_argument('--retake', type=int, default=0, metavar='N',
                    help='自动质检：每镜出片后让本地视觉模型看一眼，不合格换种子重拍，最多 N 次')
    ap.add_argument('--plan', action='store_true', help='只写分镜，不渲染')
    ap.add_argument('--folder', default='', help='续做一个已有项目目录（跳过分镜）')
    a = ap.parse_args(argv)
    each = snap(a.each * FRAME)
    count = a.shots or max(1, min(12, -(-a.seconds // a.each)))
    if a.folder:
        folder = Path(a.folder)
    else:
        cast = roster_from([x for x in a.cast.split(',') if x.strip()]) if a.cast else None
        folder = plan(a.idea, count, a.portrait, cast)
    d = read(folder / '剧本.json')
    d['接力'] = a.relay
    for x in d['镜头']:
        x.setdefault('帧数', each)
    save(folder / '剧本.json', d)
    print(f'项目：{folder}')
    if a.plan:
        print(json.dumps(d, ensure_ascii=False, indent=2))
        return folder
    out = render(folder, agent=a.agent, retake=a.retake)
    release()
    print(f'成片：{out}')
    return out

if __name__ == '__main__':
    cli()
