#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""FramePilot H3 MCP 入口（stdio，纯标准库）

任何 MCP host 都能通过 stdio 拉起本进程，用一个窗口（总控台）指挥整条产线：
查角色、看项目、写分镜、出片、盯进度、预检工作流。

它自己不碰 GPU，所有任务都转发给总控台（127.0.0.1:8790）执行，
这样无论从网页点还是从 AI 点，都只有一个任务在跑，不会两边抢显存。

配置示例（mcpServers 片段）：
  "framepilot": {
    "command": "python",
    "args": ["D:/path/to/FramePilot-H3/webui/mcp_server.py"]
  }

协议：newline-delimited JSON-RPC 2.0 over stdio，
支持 initialize / notifications/initialized / ping / tools/list / tools/call
"""
import json
import os
import subprocess
import sys
import time
import urllib.request

BASE = os.environ.get('FRAMEPILOT_URL', 'http://127.0.0.1:8790').rstrip('/')
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VERSION = '1.0.0'
PROTOCOL = '2025-06-18'
HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))

TOOLS = [
    {
        'name': 'framepilot_status',
        'description': '查总控台三个本地服务（ComfyUI / ComfyAgent / Ollama）在线状态、显存、当前有没有任务在跑。动手前先看一眼。',
        'inputSchema': {'type': 'object', 'properties': {}},
    },
    {
        'name': 'framepilot_characters',
        'description': '列出角色库里的角色卡（id / 名字 / 锁脸描述）。写分镜要指定出场人物时，先用这个拿到可用 id。',
        'inputSchema': {'type': 'object', 'properties': {}},
    },
    {
        'name': 'framepilot_projects',
        'description': '列出历史短剧项目：片名、镜数、已渲染几镜、有没有成片、是否锁脸或接力。',
        'inputSchema': {'type': 'object', 'properties': {}},
    },
    {
        'name': 'framepilot_project',
        'description': '读某个项目的完整分镜（每一镜的画面、台词、说话人、帧数）。想改某一镜之前先用这个。',
        'inputSchema': {'type': 'object', 'properties': {'id': {'type': 'string', 'description': '项目目录名，来自 framepilot_projects'}},
                        'required': ['id']},
    },
    {
        'name': 'framepilot_plan',
        'description': ('按一句中文要求生成分镜（本地 Qwen 写，不占 GPU，约 1 分钟）。'
                        'seconds 是成片总时长，each 是每镜秒数（5/10/12/15），relay=true 表示接力长镜头，'
                        'cast 传角色 id 列表就会用真人照片锁脸。只写分镜，不渲染。'),
        'inputSchema': {'type': 'object', 'properties': {
            'idea': {'type': 'string', 'description': '剧情要求，一句中文，越具体越好'},
            'seconds': {'type': 'integer', 'default': 15},
            'each': {'type': 'integer', 'enum': [5, 10, 12, 15], 'default': 5},
            'vertical': {'type': 'boolean', 'default': False, 'description': 'true=竖屏 9:16，false=横屏 16:9'},
            'relay': {'type': 'boolean', 'default': False, 'description': '接力长镜头：上一镜末帧钉住下一镜开头，接缝更顺'},
            'cast': {'type': 'array', 'items': {'type': 'string'}, 'description': '出场角色 id，例如 ["actor_a","actor_b"]'},
        }, 'required': ['idea']},
    },
    {
        'name': 'framepilot_render',
        'description': ('把某个项目渲染成片（占 GPU，每 5 秒镜头约 3 分钟）。可以只重拍被改过的镜头，'
                        '已经渲过的镜头会跳过。folder 传项目目录名或绝对路径。'),
        'inputSchema': {'type': 'object', 'properties': {'folder': {'type': 'string', 'description': '项目目录名或绝对路径'}},
                        'required': ['folder']},
    },
    {
        'name': 'framepilot_write_shot',
        'description': ('改某一镜的画面描述、台词或说话人，改完再调 framepilot_render 只会重拍这一镜。'
                        '说话人必须点名，否则模型会把台词当内心独白，嘴不动。'),
        'inputSchema': {'type': 'object', 'properties': {
            'folder': {'type': 'string'},
            'shot': {'type': 'integer', 'description': '第几镜，从 1 开始'},
            '画面': {'type': 'string'}, '台词': {'type': 'string'}, '说话人': {'type': 'string'},
            '帧数': {'type': 'integer', 'description': '这一镜的帧数，必须是 17n+5（124≈5秒，243≈10秒，362≈15秒）'},
        }, 'required': ['folder', 'shot']},
    },
    {
        'name': 'framepilot_progress',
        'description': '看当前任务跑到哪一镜了。since 传上次返回的 seq，只取新增日志，省得刷屏。',
        'inputSchema': {'type': 'object', 'properties': {'since': {'type': 'integer', 'default': 0}}},
    },
    {
        'name': 'framepilot_stop',
        'description': '让正在跑的任务在当前这一镜结束后停下，不会中途打断已经渲染到一半的镜头。',
        'inputSchema': {'type': 'object', 'properties': {}},
    },
    {
        'name': 'framepilot_gallery',
        'description': '列出所有成片（文件名、项目、大小、时间），想看效果或找旧片子时用。',
        'inputSchema': {'type': 'object', 'properties': {}},
    },
    {
        'name': 'framepilot_precheck',
        'description': ('在提交之前检查一份工作流有没有毛病：节点不存在、字段对不上、连线断头、帧数不合法。'
                        '返回空列表代表这份图可以直接交给 ComfyUI。'),
        'inputSchema': {'type': 'object', 'properties': {'folder': {'type': 'string'}, 'shot': {'type': 'integer', 'default': 1}},
                        'required': ['folder']},
    },
]


def http(path, body=None, timeout=60):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method='POST' if data is not None else 'GET',
                                 headers={'Content-Type': 'application/json'})
    with HTTP.open(req, timeout=timeout) as r:
        return json.loads(r.read() or b'{}')


def console_up():
    try:
        http('/api/state', timeout=4)
        return True
    except Exception:
        return False


def ensure_console():
    """总控台没起就拉起来，保证有唯一的任务调度中心。"""
    if console_up():
        return True
    env = dict(os.environ, NO_PROXY='127.0.0.1,localhost')
    subprocess.Popen([sys.executable, '-X', 'utf8', '-u', os.path.join(REPO, 'webui', 'server.py')],
                     cwd=REPO, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), env=env)
    for _ in range(20):
        time.sleep(1)
        if console_up():
            return True
    return False


def need_up():
    if not ensure_console():
        raise RuntimeError('总控台起不来（127.0.0.1:8790），请手动运行 python webui/server.py')


def snap(frames):
    """H3 只吃 17n+5 帧，跟引擎同一套算法，这里自己算，省得依赖环境变量。"""
    n = max(0, round((frames - 5) / 17))
    return int(min(362, max(5, 17 * n + 5)))


def call_tool(name, args):
    """执行工具，返回 (text, is_error)。"""
    if name == 'framepilot_status':
        need_up()
        st = http('/api/state')
        busy = st.get('busy')
        lines = []
        for k, label in (('comfy', 'ComfyUI'), ('agent', 'ComfyAgent'), ('ollama', 'Ollama')):
            v = st['services'].get(k) or {}
            note = ''
            if k == 'comfy' and v.get('online'):
                note = f" · 显存空闲 {v['vram_free'] / 1073741824:.1f}/{v['vram_total'] / 1073741824:.1f} GB"
            if k == 'comfy' and v.get('online') and v.get('ice_ok') is False:
                note += ' · 队列有异常'
            lines.append(f"{label}: {'在线' if v.get('online') else '离线'}{note if v.get('online') else ''}")
        lines.append(f"当前任务: {st.get('job') or '空闲'}")
        lines.append(f"作品目录: {st.get('root')}")
        return '\n'.join(lines), (not st['services']['comfy'].get('online')) if busy else False
    if name == 'framepilot_characters':
        need_up()
        r = http('/api/characters')
        cs = r.get('characters') or []
        if not cs:
            return '角色库是空的，先去 ComfyAgent（127.0.0.1:8190）建卡。', False
        return '\n'.join(f"{c.get('id')} | {c.get('name') or c.get('id')} | 参考图 {len(c.get('refs') or [])} 张 | "
                         f"{(c.get('lock') or '（未写锁脸串）')[:90]}" for c in cs), False
    if name == 'framepilot_projects':
        need_up()
        ps = http('/api/projects').get('projects') or []
        if not ps:
            return '还没有项目。', False
        return '\n'.join(f"{p['id']} | {p['片名']} | {p['镜数']}镜 已渲{p['已完成']} | "
                         f"{'有成片' if p['成片'] else '未出片'} | {'锁脸' if p['有角色'] else '纯文字'}"
                         f"{' | 接力' if p['接力'] else ''} | {p['更新']}" for p in ps), False
    if name == 'framepilot_project':
        need_up()
        pid = args.get('id', '')
        r = http('/api/projects/get?id=' + urllib.request.quote(pid))
        if not r.get('ok'):
            return f"读不到项目 {pid}：{r.get('error')}", True
        s = r['script']
        head = (f"{s.get('片名')} | {'竖屏' if s.get('竖屏') else '横屏'} | {'接力' if s.get('接力') else '单镜独立'} | "
                f"种子 {s.get('种子')}\n画风: {s.get('画风')}\n世界: {s.get('世界')}\n要求: {s.get('要求')}")
        shots = []
        for i, x in enumerate(s.get('镜头') or [], 1):
            f = x.get('帧数')
            sec = f" ({round(f / 24, 2)}秒)" if f else ''
            who = f" | 说话人 {x['说话人']}" if x.get('说话人') else ''
            cast = f" | 人物 {'、'.join(x['人物'])}" if x.get('人物') else ''
            shots.append(f"{i:02d}{sec}{cast}{who}\n   画面: {x.get('画面')}\n"
                         f"   台词: {x.get('台词') or '（无）'} | 音效: {x.get('音效') or '（无）'}")
        return head + '\n\n' + '\n'.join(shots) + f"\n\n目录: {r.get('folder')}", False
    if name == 'framepilot_plan':
        need_up()
        payload = {'idea': args.get('idea', ''), 'seconds': args.get('seconds', 15),
                   'each': args.get('each', 5), 'vertical': bool(args.get('vertical')),
                   'relay': bool(args.get('relay')), 'cast': args.get('cast') or []}
        r = http('/api/plan', payload)
        if not r.get('ok'):
            return f"提交失败：{r.get('error')}", True
        return (f"已开始写分镜（{payload['seconds']}秒 / 每镜{payload['each']}秒"
                f"{' / 接力' if payload['relay'] else ''}"
                f"{' / 锁脸 ' + '、'.join(payload['cast']) if payload['cast'] else ' / 纯文字'}）。"
                f"用 framepilot_progress 看进度，完成后用 framepilot_projects 拿项目 id。"), False
    if name == 'framepilot_render':
        need_up()
        folder = args.get('folder', '')
        if os.path.isabs(folder) or '/' in folder or '\\' in folder:
            full = folder.replace('\\\\', os.sep).replace('/', os.sep)
        else:
            full = os.path.join(http('/api/state').get('root', ''), folder)
        r = http('/api/render', {'folder': full})
        if not r.get('ok'):
            return f"提交失败：{r.get('error')}", True
        return '已开始渲染。已渲过的镜头会跳过，只跑新改的。用 framepilot_progress 盯进度。', False
    if name == 'framepilot_write_shot':
        need_up()
        pid = args.get('folder', '')
        got = http('/api/projects/get?id=' + urllib.request.quote(os.path.basename(pid.replace('\\', '/'))))
        if not got.get('ok'):
            return f"读不到项目：{got.get('error')}", True
        s = got['script']
        i = int(args.get('shot', 0)) - 1
        if not 0 <= i < len(s.get('镜头') or []):
            return f"这个项目只有 {len(s.get('镜头') or [])} 镜，没有第 {args.get('shot')} 镜。", True
        x = s['镜头'][i]
        changed = []
        for k in ('画面', '台词', '说话人', '音效'):
            if k in args and args[k] is not None:
                x[k] = args[k]
                changed.append(k)
        if args.get('帧数'):
            x['帧数'] = snap(int(args['帧数']))
            changed.append(f"帧数→{x['帧数']}")
        if not changed:
            return '没给要改的字段（画面/台词/说话人/帧数）。', True
        x['重拍'] = int(x.get('重拍', 0)) + 1
        r = http('/api/script', {'folder': got['folder'], 'script': s})
        if not r.get('ok'):
            return f"保存失败：{r.get('error')}", True
        if (x.get('台词') or '').strip() and not (x.get('说话人') or '').strip():
            return f"已改第 {args.get('shot')} 镜（{'、'.join(changed)}）。注意：有台词但没写说话人，模型会当成内心独白、嘴不动，建议补上。", False
        return f"已改第 {args.get('shot')} 镜（{'、'.join(changed)}），这一镜已标记重拍。调 framepilot_render 只会重跑它。", False
    if name == 'framepilot_progress':
        need_up()
        d = http('/api/job?since=%d' % int(args.get('since') or 0))
        j = d.get('job')
        if not j:
            return 'seq: 0 | 目前没有任务。', False
        tail = '\n'.join(f"{l['t']} {l['text']}" for l in (j.get('lines') or [])[-25:])
        head = (f"seq: {j['seq']} | {j['kind']} | {j['status']} | 已跑 {j['elapsed']} 秒" +
                (f" | 结果 {j['result']}" if j.get('result') else '') +
                (f" | 错误 {j['error']}" if j.get('error') else ''))
        return head + ('\n' + tail if tail else ''), j['status'] == 'failed'
    if name == 'framepilot_stop':
        need_up()
        r = http('/api/stop', {})
        return r.get('msg', '已请求停止'), False
    if name == 'framepilot_gallery':
        need_up()
        gs = http('/api/gallery').get('items') or []
        if not gs:
            return '还没有成片。', False
        return '\n'.join(f"{g['folder']}/{g['name']} | {g['size'] / 1048576:.1f} MB | {g['mtime']}" for g in gs), False
    if name == 'framepilot_precheck':
        # 由总控台执行：它持有 ComfyUI 路径和节点表，判断才准
        need_up()
        pid = os.path.basename(args.get('folder', '').replace('\\', '/'))
        r = http('/api/precheck?id=%s&shot=%d' % (urllib.request.quote(pid), int(args.get('shot') or 1), ),
                 timeout=40)
        if not r.get('ok'):
            return f"预检没跑起来：{r.get('error')}", True
        if not r['problems']:
            return f"第 {r['shot']} 镜（{r['node']}）预检通过，可以直接提交。", False
        return '预检发现问题：\n' + '\n'.join(f'- {b}' for b in r['problems']), True
    return f'unknown tool: {name}', True


def rpc_result(rid, result):
    return {'jsonrpc': '2.0', 'id': rid, 'result': result}


def rpc_error(rid, code, message):
    return {'jsonrpc': '2.0', 'id': rid, 'error': {'code': code, 'message': message}}


def handle(msg):
    method = msg.get('method', '')
    rid = msg.get('id')
    params = msg.get('params') or {}
    if method == 'initialize':
        return rpc_result(rid, {'protocolVersion': PROTOCOL, 'capabilities': {'tools': {}},
                               'serverInfo': {'name': 'framepilot-h3', 'version': VERSION}})
    if method.startswith('notifications/'):
        return None
    if method == 'ping':
        return rpc_result(rid, {})
    if method == 'tools/list':
        return rpc_result(rid, {'tools': TOOLS})
    if method == 'tools/call':
        try:
            text, is_err = call_tool(params.get('name', ''), params.get('arguments') or {})
            return rpc_result(rid, {'content': [{'type': 'text', 'text': text}], 'isError': is_err})
        except Exception as e:
            return rpc_result(rid, {'content': [{'type': 'text', 'text': f'tool error: {e}'}], 'isError': True})
    if rid is not None:
        return rpc_error(rid, -32601, f'method not found: {method}')
    return None


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        try:
            resp = handle(msg)
        except Exception as e:
            resp = rpc_error(msg.get('id'), -32603, f'internal error: {e}')
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + '\n')
            sys.stdout.flush()


if __name__ == '__main__':
    main()
