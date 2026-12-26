#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""FramePilot H3 总控台 · 本地网页后端

纯 Python 标准库，零第三方依赖，与 Director 引擎同源的零依赖哲学。
作用：把分镜、渲染、角色库、项目、画廊、服务状态收进一个窗口。
引擎仍由 director.py 提供，本文件只做调度与展示，不改动其行为。

用法：python webui/server.py --open
"""
import json
import os
import re
import shutil
import socket
import sys
import threading
import time
import urllib.error
import urllib.request as U
import webbrowser
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE = Path(__file__).resolve().parent
REPO = BASE.parent
sys.path.insert(0, str(REPO))
import director as D  # noqa: E402

STATIC = BASE / 'static'
PORT = int(os.getenv('FRAMEPILOT_WEB_PORT', '8790'))
AGENT = 8190
COMFY = 8188
OLLAMA = 11434
HTTP = U.build_opener(U.ProxyHandler({}))
VIDEO = {'.mp4', '.mov', '.mkv', '.webm'}
IMAGE = {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp'}
STATE = BASE / 'state.json'
HTTPD = None


def api(path, data=None, port=8188, timeout=10):
    body = None if data is None else json.dumps(data).encode()
    req = U.Request(f'http://127.0.0.1:{port}/' + path, body, {'Content-Type': 'application/json'})
    with HTTP.open(req, timeout=timeout) as res:
        return json.loads(res.read() or b'{}')


def probe(port):
    path = {COMFY: 'system_stats', AGENT: 'api/status', OLLAMA: 'api/tags'}[port]
    try:
        r = api(path, port=port, timeout=4)
    except Exception:
        return {'online': False}
    if port == COMFY:
        dev = (r.get('devices') or [{}])[0]
        return {'online': True, 'version': (r.get('system') or {}).get('comfyui_version', '?'),
                'vram_free': dev.get('vram_free'), 'vram_total': dev.get('vram_total')}
    if port == AGENT:
        return {'online': True, 'version': r.get('version', '?'), 'comfy_online': r.get('comfy_online')}
    return {'online': True, 'models': len(r.get('models') or [])}


FAVICON = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
           '<rect width="32" height="32" rx="8" fill="#08695f"/>'
           '<text x="16" y="22" font-family="monospace" font-size="13" fill="#fff" '
           'text-anchor="middle">FP</text></svg>').encode()


def media_rel(rel):
    """把画廊/角色卡的相对路径解析到真实文件：先找作品目录，再找 ComfyUI output。"""
    for root in ((D.ROOT, D.PORTABLE / 'ComfyUI/output')):
        root = Path(root).resolve()
        p = (root / rel).resolve()
        if p.is_relative_to(root) and p.is_file():
            return p
    return None


def cards():
    try:
        return [c for c in api('api/characters', port=AGENT, timeout=10).get('characters', [])]
    except Exception:
        return []


SERVER_PY = Path(__file__).resolve()


def stamp(p):
    try:
        return p.stat().st_mtime_ns
    except OSError:
        return 0


SERVER_STAMP = stamp(SERVER_PY)


PIDFILE = BASE / 'server.pid'
RELOADING = BASE / '.reloading'
BOOTLOG = BASE / 'boot.log'
# 换新期间的两个闸门，是整个换新机制的关键：
#   FROZEN  置位后，新来的请求一律立刻回「正在换新」，不再做任何真实工作
#   LIVE    正在处理中的请求数；换新前要等它归零，也就是「等浏览器把这一轮问完」
# 为什么必须这样做：本机实测，只要浏览器还有请求在飞，此时去起新进程
# （execv 或 spawn 都一样）会被系统在启动阶段干掉，退出码 5，连模块级代码都跑不到。
# 所以换新的正确顺序是「先冻住入口 → 等在飞的请求落地 → 再换上」。
FROZEN = threading.Event()
LIVE = set()
LIVE_LOCK = threading.Lock()


def boot(text):
    """记下启动与换新的关键节点。stdout 在换新期间可能被接管的进程弄丢，
    所以另写一份文件，出问题时一眼能看出卡在哪一步。"""
    try:
        with open(BOOTLOG, 'a', encoding='utf-8') as f:
            f.write('%s [%d] %s\n' % (time.strftime('%H:%M:%S'), os.getpid(), text))
    except OSError:
        pass


def boot_tidy():
    """只留最近 60 行，别让这个文件无限长。"""
    try:
        lines = BOOTLOG.read_text(encoding='utf-8').splitlines()[-60:]
        BOOTLOG.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    except OSError:
        pass


def reload_all():
    """重读引擎；顺带看看后端自己有没有被改过。
    引擎改动 importlib.reload 就能立刻生效；后端路由改了必须换一整个进程。"""
    import importlib
    importlib.reload(D)
    return {'engine': True, 'restart': stamp(SERVER_PY) != SERVER_STAMP}


def reexec():
    """收到换新请求：写信号 + 冻住入口 + 叫停服务循环。
    换新的执行在 main() 循环里：不另起进程，而是在本进程内重新载入这份新代码
    （见 main 里的说明——这台机器上新建 Python 进程会被系统拦掉，退出码 5）。"""
    RELOADING.write_text('1', encoding='utf-8')
    FROZEN.set()
    boot('收到换新请求：写信号 + 冻住入口 + 叫停服务循环')
    HTTPD.shutdown()


def wait_drained(timeout=6.0):
    """等正在处理中的请求清零。浏览器每 1.2 秒来一次轮询，冻住入口后最多一轮就空。
    重载模块时若有请求正在处理，可能撞上半成品状态，所以先等它们落地。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        with LIVE_LOCK:
            if not LIVE:
                return True
        time.sleep(0.1)
    with LIVE_LOCK:
        if LIVE:
            boot(f'还有 {len(LIVE)} 个请求没落地，不再等')
        return not LIVE


def wait_port_free(host='127.0.0.1', timeout=15):
    """确认监听 socket 真的松手了再重新绑定，免得新监听器绑到旧 socket 上——
    连接会继续落在已经关掉的旧监听器，页面就只见「Failed to fetch」。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            s = socket.create_connection((host, PORT), 0.4)
        except OSError:
            return True
        s.close()
        time.sleep(0.25)
    return False


def reload_self():
    """在本进程内重新执行 server.py 的新代码，让新定义覆盖旧的全局名字，实现「换新代码」。
    不新建任何进程——这台机器上实测，服务退出后再新建 Python 进程（自己拉、外部拉、
    execv 全试过）会被系统在启动阶段拦掉，退出码 5，连模块级代码都跑不到。
    所以换成「同一个进程里换掉代码」，从根上绕开这个限制。
    _FP_SKIP_AUTORUN 让模块体末尾的自动启动别再跑一次 main()（否则会递归）。"""
    import importlib
    importlib.reload(D)                              # 引擎也一起换新的
    src = Path(__file__).read_text(encoding='utf-8')
    os.environ['_FP_SKIP_AUTORUN'] = '1'
    try:
        exec(compile(src, str(Path(__file__).resolve()), 'exec'), globals())
    finally:
        os.environ.pop('_FP_SKIP_AUTORUN', None)


def projects():
    out = []
    for f in sorted(D.ROOT.glob('*/剧本.json'), reverse=True):
        try:
            d = D.read(f)
        except Exception:
            continue
        folder = f.parent
        movies = sorted(folder.glob('成片_*.mp4'), key=lambda p: p.stat().st_mtime, reverse=True)
        shots = [p for p in folder.glob('S*.mp4')]
        out.append({'id': folder.name, 'folder': str(folder), '片名': d.get('片名', folder.name),
                    '镜数': len(d.get('镜头') or []), '已完成': len(shots),
                    '成片': movies[0].name if movies else '', '更新': datetime.fromtimestamp(
                        f.stat().st_mtime).strftime('%m-%d %H:%M'),
                    '有角色': bool(d.get('角色表')), '接力': bool(d.get('接力'))})
    return out


def trash():
    t = D.ROOT / '_trash'
    if not t.exists():
        return []
    out = []
    for f in sorted(t.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if not f.is_dir():
            continue
        size = sum(p.stat().st_size for p in f.rglob('*') if p.is_file())
        out.append({'name': f.name, 'path': str(f), 'size': size, 'files': len(list(f.rglob('*'))),
                    'mtime': datetime.fromtimestamp(f.stat().st_mtime).strftime('%m-%d %H:%M')})
    return out[:200]


def gallery():
    items = []
    for f in sorted(D.ROOT.glob('*/*.mp4'), key=lambda p: p.stat().st_mtime, reverse=True):
        if re.match(r'S\d', f.name) or f.name.startswith('rendering'):
            continue
        items.append({'name': f.name, 'folder': f.parent.name, 'kind': 'video',
                      'path': str(f.relative_to(D.ROOT)), 'size': f.stat().st_size,
                      'mtime': datetime.fromtimestamp(f.stat().st_mtime).strftime('%m-%d %H:%M')})
    return items[:200]


class Job:
    """一次只跑一个 GPU 任务。日志进环形缓冲，前端轮询取增量。"""

    def __init__(self, kind, folder=None):
        self.kind = kind
        self.folder = folder
        self.lines = deque(maxlen=400)
        self.seq = 0
        self.status = 'running'
        self.result = None
        self.error = None
        self.stop = threading.Event()
        self.t0 = time.time()

    def log(self, text):
        self.seq += 1
        self.lines.append({'n': self.seq, 't': datetime.now().strftime('%H:%M:%S'), 'text': str(text)})

    def snapshot(self, since=0):
        return {'kind': self.kind, 'status': self.status, 'result': self.result, 'error': self.error,
                'folder': self.folder, 'elapsed': int(time.time() - self.t0),
                'lines': [x for x in self.lines if x['n'] > since], 'seq': self.seq}


class Control:
    def __init__(self):
        self.job = None
        self.lock = threading.Lock()

    def busy(self):
        return bool(self.job and self.job.status == 'running')

    def start(self, kind, fn):
        with self.lock:
            if self.busy():
                raise RuntimeError('已有任务在跑，先等它结束或停止')
            job = Job(kind)
            self.job = job
        threading.Thread(target=self._run, args=(job, fn), daemon=True).start()
        return job

    def _run(self, job, fn):
        try:
            job.result = fn(job)
            job.status = 'done'
        except Exception as e:
            job.error = str(e)[:600]
            job.status = 'failed'
            job.log('失败：' + job.error)


CTRL = Control()


def run_plan(job, idea, seconds, each, vertical, cast, relay):
    count = max(1, min(12, -(-int(seconds) // int(each))))
    job.log(f'分镜规划：{count} 镜 × {each} 秒')
    roster = D.roster_from(cast, AGENT) if cast else None
    folder = D.plan(idea, count, vertical, roster, job.log)
    d = D.read(folder / '剧本.json')
    d['接力'] = bool(relay)
    for x in d['镜头']:
        x.setdefault('帧数', D.snap(int(each) * D.FRAME))
    D.save(folder / '剧本.json', d)
    job.log('分镜已保存：' + str(folder))
    return {'folder': str(folder), 'id': folder.name, '片名': d.get('片名')}


def run_render(job, folder, agent=False, retake=0):
    job.log('开始渲染：' + str(folder) + (f'（自动质检重拍 最多{retake}次）' if retake else ''))
    out = D.render(Path(folder), job.log, job.stop, agent, retake)
    if out:
        D.release()
        job.log('成片：' + out.name)
        return {'movie': out.name, 'folder': str(folder)}
    return {'movie': '', 'folder': str(folder)}


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    quiet = ('/favicon.ico', '/api/state', '/api/job')

    def log_message(self, fmt, *a):
        """状态轮询和图标请求每几秒就来一次，刷屏没意义，跳过它们。"""
        line = fmt % a
        if any(q in line for q in self.quiet) and ('200' in line or '404' in line):
            return
        sys.stdout.write('[%s] %s\n' % (datetime.now().strftime('%H:%M:%S'), line))
        sys.stdout.flush()

    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def send_file(self, path, mime, download=None):
        try:
            size = path.stat().st_size
        except OSError:
            return self.send_json({'ok': False, 'error': '文件不存在'}, 404)
        rng = self.headers.get('Range')
        start, end = 0, size - 1
        code = 200
        if rng and rng.startswith('bytes='):
            a, _, b = rng[6:].partition('-')
            if a:
                start = int(a)
                end = int(b) if b else size - 1
            elif b:
                start = max(0, size - int(b))
            if start >= size:
                self.send_response(416)
                self.send_header('Content-Range', f'bytes */{size}')
                self.end_headers()
                return
            code = 206
        self.send_response(code)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(end - start + 1))
        self.send_header('Accept-Ranges', 'bytes')
        if code == 206:
            self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
        if download:
            self.send_header('Content-Disposition', f'attachment; filename="{download}"')
        self.end_headers()
        if self.command == 'HEAD':
            return
        try:
            with open(path, 'rb') as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    buf = f.read(min(65536, left))
                    if not buf:
                        break
                    self.wfile.write(buf)
                    left -= len(buf)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            # 拖进度条、关窗口都会让浏览器半路掐线，这是正常操作，不是错误
            self.close_connection = True

    def body(self):
        n = int(self.headers.get('Content-Length') or 0)
        raw = self.rfile.read(n) if n else b'{}'
        if (self.headers.get('Content-Type') or '').startswith('multipart/'):
            return {}
        try:
            return json.loads(raw)
        except Exception:
            return {}

    def do_HEAD(self):
        return self.do_GET()

    def frozen_reply(self):
        """换新当中。只回一句「正在换新」，绝不做真实工作：
        换新要等的就是「不再有请求在干活」，这时候再去碰磁盘/探服务只会拖长这段窗口。"""
        if self.path.partition('?')[0] == '/api/state':
            return self.send_json({'ok': False, 'reloading': True, 'msg': '正在换新'}, 200)
        return self.send_json({'ok': False, 'reloading': True, 'msg': '正在换新'}, 503)

    def do_GET(self):
        with LIVE_LOCK:
            LIVE.add(self)
        try:
            return self._get()
        finally:
            with LIVE_LOCK:
                LIVE.discard(self)

    def _get(self):
        if FROZEN.is_set():
            return self.frozen_reply()
        path, _, query = self.path.partition('?')
        q = {}
        for kv in query.split('&'):
            if '=' in kv:
                k, _, v = kv.partition('=')
                q[k] = U.unquote(v)
        if path == '/favicon.ico':
            self.send_response(200)
            self.send_header('Content-Type', 'image/svg+xml')
            self.send_header('Content-Length', str(len(FAVICON)))
            self.send_header('Cache-Control', 'max-age=86400')
            self.end_headers()
            if self.command != 'HEAD':
                self.wfile.write(FAVICON)
            return
        if path == '/':
            return self.send_file(STATIC / 'index.html', 'text/html; charset=utf-8')
        if path in ('/style.css', '/app.js'):
            mime = 'text/css; charset=utf-8' if path.endswith('css') else 'text/javascript; charset=utf-8'
            return self.send_file(STATIC / path.lstrip('/'), mime)
        if path == '/api/state':
            svc = {}
            for name, port in (('comfy', COMFY), ('agent', AGENT), ('ollama', OLLAMA)):
                svc[name] = probe(port)
            return self.send_json({'ok': True, 'services': svc, 'busy': CTRL.busy(),
                                   'job': CTRL.job.status if CTRL.job else None,
                                   'root': str(D.ROOT), 'now': datetime.now().strftime('%H:%M:%S')})
        if path == '/api/job':
            if not CTRL.job:
                return self.send_json({'ok': True, 'job': None})
            return self.send_json({'ok': True, 'job': CTRL.job.snapshot(int(q.get('since') or 0))})
        if path == '/api/characters':
            return self.send_json({'ok': True, 'characters': cards()})
        if path == '/api/projects':
            return self.send_json({'ok': True, 'projects': projects()})
        if path == '/api/projects/get':
            f = D.ROOT / q.get('id', '') / '剧本.json'
            if not f.exists():
                return self.send_json({'ok': False, 'error': '项目不存在'}, 404)
            return self.send_json({'ok': True, 'script': D.read(f), 'folder': str(f.parent), 'id': f.parent.name})
        if path == '/api/gallery':
            return self.send_json({'ok': True, 'items': gallery()})
        if path == '/api/trash':
            return self.send_json({'ok': True, 'items': trash()})
        if path == '/api/precheck':
            f = D.ROOT / q.get('id', '') / '剧本.json'
            if not f.exists():
                return self.send_json({'ok': False, 'error': '项目不存在'}, 404)
            try:
                d = D.read(f)
                i = max(0, int(q.get('shot') or 1) - 1)
                if i >= len(d.get('镜头') or []):
                    return self.send_json({'ok': False, 'error': f'没有第 {i + 1} 镜'}, 400)
                graph = D.shot_graph(d, i)
                return self.send_json({'ok': True, 'shot': i + 1, 'node': graph['5']['class_type'],
                                       'problems': D.precheck(graph)})
            except Exception as e:
                return self.send_json({'ok': False, 'error': str(e)[:400]}, 500)
        if path == '/api/fftrace':
            # 引擎每次调 ffmpeg 的留痕：退出码、耗时、输出文件、stderr。
            # 留着它是因为「退出码 5」这类问题只有留痕能说清是第几次、写哪个文件时断的。
            if q.get('clear'):
                D._FF_TRACE.clear()
                return self.send_json({'ok': True, 'msg': '留痕已清空'})
            return self.send_json({'ok': True, 'trace': list(D._FF_TRACE)})
        if path == '/api/media':
            rel = q.get('path', '')
            p = media_rel(rel) if not os.path.isabs(rel) else Path(rel)
            if not p or not p.exists():
                return self.send_json({'ok': False, 'error': '素材不存在'}, 404)
            ext = p.suffix.lower()
            mime = 'video/mp4' if ext in VIDEO else ('image/' + ext.lstrip('.') if ext in IMAGE else 'application/octet-stream')
            if mime == 'image/jpg':
                mime = 'image/jpeg'
            return self.send_file(p, mime, q.get('download'))
        if path == '/api/media/characters':
            try:
                r = api('api/characters', port=AGENT, timeout=10)
            except Exception:
                return self.send_json({'ok': False, 'error': 'ComfyAgent 离线'}, 503)
            return self.send_json(r)
        return self.send_json({'ok': False, 'error': '无此接口'}, 404)

    def do_POST(self):
        with LIVE_LOCK:
            LIVE.add(self)
        try:
            return self._post()
        finally:
            with LIVE_LOCK:
                LIVE.discard(self)

    def _post(self):
        if FROZEN.is_set():
            return self.frozen_reply()
        path = self.path.partition('?')[0]
        body = self.body()
        if path == '/api/characters/save':
            try:
                api('api/characters/save', body, port=AGENT, timeout=15)
                return self.send_json({'ok': True, 'msg': '角色已保存'})
            except Exception as e:
                return self.send_json({'ok': False, 'error': f'ComfyAgent 写入失败：{e}'}, 503)
        if path == '/api/characters/delete':
            try:
                api('api/characters/delete', {'id': body.get('id', '')}, port=AGENT, timeout=15)
                return self.send_json({'ok': True, 'msg': '已删除'})
            except Exception as e:
                return self.send_json({'ok': False, 'error': str(e)}, 503)
        if path == '/api/projects/delete':
            folder = D.ROOT / body.get('id', '')
            if not folder.exists():
                return self.send_json({'ok': False, 'error': '项目不存在'}, 404)
            trash = D.ROOT / '_trash'
            trash.mkdir(exist_ok=True)
            dst = trash / f'{folder.name}_{datetime.now().strftime("%H%M%S")}'
            shutil.move(str(folder), str(dst))
            return self.send_json({'ok': True, 'msg': '已移入回收站', 'trash': str(dst)})
        if path == '/api/projects/restore':
            src = D.ROOT / '_trash' / body.get('name', '')
            if not src.is_dir():
                return self.send_json({'ok': False, 'error': '回收站里没有这一项'}, 404)
            dst = D.ROOT / src.name.rsplit('_', 1)[0]
            if dst.exists():
                return self.send_json({'ok': False, 'error': f'{dst.name} 已存在，先改名再恢复'}, 409)
            shutil.move(str(src), str(dst))
            return self.send_json({'ok': True, 'msg': '已恢复', 'id': dst.name})
        if path == '/api/script':
            f = Path(body.get('folder') or '') / '剧本.json'
            if not f.parent.exists():
                return self.send_json({'ok': False, 'error': '项目不存在'}, 404)
            D.save(f, body.get('script') or {})
            return self.send_json({'ok': True, 'msg': '分镜已保存'})
        if path == '/api/plan':
            idea = (body.get('idea') or '').strip()
            if not idea:
                return self.send_json({'ok': False, 'error': '请先写一句要求'}, 400)
            if not probe(OLLAMA).get('online'):
                return self.send_json({'ok': False, 'error': 'Ollama 离线，无法写分镜'}, 503)
            try:
                CTRL.start('plan', lambda job: run_plan(job, idea, body.get('seconds', 10),
                                                        body.get('each', 5), bool(body.get('vertical')),
                                                        body.get('cast') or [], bool(body.get('relay'))))
            except RuntimeError as e:
                return self.send_json({'ok': False, 'error': str(e)}, 409)
            return self.send_json({'ok': True, 'msg': '开始写分镜'})
        if path == '/api/render':
            folder = body.get('folder') or ''
            if not folder or not (Path(folder) / '剧本.json').exists():
                return self.send_json({'ok': False, 'error': '项目不存在'}, 404)
            if not probe(COMFY).get('online'):
                return self.send_json({'ok': False, 'error': 'ComfyUI 离线，请先在服务页启动'}, 503)
            try:
                CTRL.start('render', lambda job: run_render(job, folder, bool(body.get('agent')),
                                                            max(0, min(3, int(body.get('retake') or 0)))))
            except RuntimeError as e:
                return self.send_json({'ok': False, 'error': str(e)}, 409)
            return self.send_json({'ok': True, 'msg': '开始渲染'})
        if path == '/api/stop':
            if CTRL.job and CTRL.job.status == 'running':
                CTRL.job.stop.set()
                CTRL.job.log('已请求停止：本镜结束后暂停')
                return self.send_json({'ok': True, 'msg': '将在本镜结束后停止'})
            return self.send_json({'ok': True, 'msg': '当前没有任务'})
        if path == '/api/reload':
            if CTRL.busy():
                return self.send_json({'ok': False, 'error': '有任务在跑，等它结束或停止后再重载，免得打断正在渲染的镜头'}, 409)
            try:
                r = reload_all()
            except Exception as e:
                return self.send_json({'ok': False, 'error': f'重载失败：{e}'}, 500)
            level = '后端也改过' if r['restart'] else '引擎已重读'
            return self.send_json({'ok': True, 'msg': f'{level} · 代码已刷新', 'restart': r['restart']})
        if path == '/api/reexec':
            if CTRL.busy():
                return self.send_json({'ok': False, 'error': '有任务在跑，先停下再换进程'}, 409)
            self.send_json({'ok': True, 'msg': '正在换上新代码，页面会在几秒后自己连回来'})
            threading.Timer(0.5, reexec).start()
            return
        if path == '/api/services':
            name = body.get('name', '')
            action = body.get('action', '')
            if name == 'ollama' and action == 'start':
                D.ensure(OLLAMA, print)
                return self.send_json({'ok': True, 'msg': 'Ollama 已就绪'})
            if name == 'comfy':
                if action == 'start':
                    D.ensure(COMFY, print)
                    return self.send_json({'ok': True, 'msg': 'ComfyUI 已就绪'})
                if action == 'stop':
                    D.release()
                    return self.send_json({'ok': True, 'msg': '已释放显存（模型已卸载）'})
            return self.send_json({'ok': False, 'error': '不支持的操作'}, 400)
        return self.send_json({'ok': False, 'error': '无此接口'}, 404)


def bind(host):
    """绑端口。良性重试若干次，失败就抛出去，别让进程悄悄消失。"""
    for i in range(40):
        try:
            h = ThreadingHTTPServer((host, PORT), Handler)
            boot(f'端口绑上（第 {i} 次尝试）')
            return h
        except OSError as e:
            boot(f'第 {i} 次 bind 失败：{e}')
            time.sleep(0.5)
    boot(f'端口 {PORT} 一直占着，退出')
    raise RuntimeError(f'端口 {PORT} 一直被占用，请检查是否还有旧的总控台在跑')


def main():
    global HTTPD
    host = os.getenv('FRAMEPILOT_WEB_HOST', '127.0.0.1')
    boot_tidy()
    boot(f'main 进入 · pid {os.getpid()}')
    ThreadingHTTPServer.allow_reuse_address = True
    # 关键：浏览器开着时会有多条 keep-alive 连接。默认设置下 server_close() 会等这些
    # 连接的处理线程自然结束，旧进程就卡着不退、端口也放不出来，换新必然失败。
    # 把处理线程设为守护线程、关闭时不阻塞等待，旧进程才能干脆退场。
    ThreadingHTTPServer.daemon_threads = True
    ThreadingHTTPServer.block_on_close = False
    # 陈迹：换新中途崩掉会留下 .reloading，超过 2 分钟就当它无效，别一直不让启动
    if RELOADING.exists() and time.time() - RELOADING.stat().st_mtime > 120:
        boot('清掉过期的换新标记')
        RELOADING.unlink(missing_ok=True)
    HTTPD = bind(host)
    PIDFILE.write_text(str(os.getpid()), encoding='utf-8')
    RELOADING.unlink(missing_ok=True)
    url = f'http://{host}:{PORT}/'
    print(f'FramePilot H3 总控台已启动 {url} · pid {os.getpid()}')
    print(f'作品根目录 {D.ROOT}')
    sys.stdout.flush()
    if '--open' in sys.argv:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    while True:
        try:
            HTTPD.serve_forever()
        except KeyboardInterrupt:
            boot('收到 Ctrl+C，退出')
            return
        if not RELOADING.exists():
            boot('服务已停止（非换新）')
            return
        # ── 换新 ──
        HTTPD.server_close()
        wait_drained()          # 等还在飞的请求落地
        wait_port_free()        # 确认旧监听器真让出了端口
        boot('换新：本进程内重新载入新代码')
        FROZEN.clear()          # 先解冻，新登记的路由要能立刻接客
        try:
            reload_self()
        except Exception as e:
            boot(f'换新：重新载入失败 {e!r}（继续用旧代码服务）')
        RELOADING.unlink(missing_ok=True)
        HTTPD = bind(host)
        PIDFILE.write_text(str(os.getpid()), encoding='utf-8')
        boot('换新完成：新代码已生效')


if __name__ == '__main__' and os.getenv('_FP_SKIP_AUTORUN') != '1':
    main()

