from director import ROOT, EXAMPLE, plan, render, release, read, save, cards, snap, secs, SHOT
import threading, os
import tkinter as tk
from tkinter import ttk, messagebox
from tkinter.scrolledtext import ScrolledText
import queue, re

def app(parent=None, idea=None, test=False):
    w = tk.Toplevel(parent) if parent else tk.Tk()
    if test:
        w.withdraw()
    w.title('FramePilot H3  /  AI 短剧导演')
    w.geometry('960x' + str(min(750, max(620, w.winfo_screenheight() - 115))))
    w.minsize(810, 610)
    w.configure(bg='#f1f4f3')
    home = tk.Frame(w, bg='#f1f4f3', padx=22, pady=14)
    home.pack(fill='both', expand=True)

    def label(frame, text, **kw):
        return tk.Label(frame, text=text, bg=frame['bg'], fg='#163844', **kw)

    def row():
        r = tk.Frame(home, bg=home['bg'])
        r.pack(fill='x', pady=4)
        return r
    controls = []

    def btn(r, name, fn, main=False):
        b = tk.Button(r, text=name, command=fn, relief='flat', bg='#08695f' if main else '#dae6e4', fg='white' if main else '#123d43', padx=12, pady=5, font=('Microsoft YaHei UI', 10))
        b.pack(side='left', padx=(0, 7))
        controls.append(b)
        return b
    top = row()
    label(top, 'AI 短剧导演', font=('Microsoft YaHei UI', 18, 'bold')).pack(side='left')
    label(top, '本地 Qwen   /   H3 Turbo 8 步   /   480p').pack(side='left', padx=12)
    agent = tk.BooleanVar(value=os.getenv('FRAMEPILOT_AGENT') == '1')
    toggle = ttk.Checkbutton(top, text='经 ComfyAgent', variable=agent)
    toggle.pack(side='left', padx=4)
    controls.append(toggle)
    history = ttk.Combobox(top, width=31, state='readonly')
    history.pack(side='right')
    label(top, '历史项目  ').pack(side='right')
    label(home, '01    说说你想拍什么    ·    只写题材也可以，时长和画幅以下方选项为准', font=('Microsoft YaHei UI', 10, 'bold')).pack(anchor='w', pady=5)
    box = ScrolledText(home, height=3, wrap='word', font=('Microsoft YaHei UI', 11), relief='flat', padx=9, pady=7)
    box.pack(fill='x')
    box.insert('1.0', idea or EXAMPLE)
    bar = row()
    length = ttk.Combobox(bar, width=12, values=['5 秒', '10 秒', '15 秒', '30 秒', '45 秒', '60 秒'], state='readonly')
    length.current(1)
    length.pack(side='left', padx=(0, 8))
    aspect = ttk.Combobox(bar, width=10, values=['横屏 16:9', '竖屏 9:16'], state='readonly')
    aspect.current(0)
    aspect.pack(side='left', padx=(0, 12))
    btn(bar, '先看分镜', lambda: start('plan'))
    btn(bar, '一键生成新片', lambda: start('all'), True)
    eta = label(bar, '')
    eta.pack(side='left')

    per = row()
    label(per, '每镜时长  ').pack(side='left')
    shot_len = ttk.Combobox(per, width=9, values=['5 秒', '10 秒', '12 秒', '15 秒'], state='readonly')
    shot_len.current(0)
    shot_len.pack(side='left', padx=(0, 10))
    relay = tk.BooleanVar(value=False)
    rtoggle = ttk.Checkbutton(per, text='接力长镜头（上一镜末帧接到下一镜）', variable=relay)
    rtoggle.pack(side='left', padx=(0, 12))
    controls.append(rtoggle)
    cast_btn = btn(per, '载入演员表', lambda: load_cast())
    cast_info = label(per, '未载入角色卡')
    cast_info.pack(side='left', padx=8)

    def estimate(*_):
        span = int(length.get().split()[0])
        each = int(shot_len.get().split()[0])
        n = max(1, min(12, -(-span // each)))
        eta.config(text=f'{n} 镜 × {each}s · 约 {3 * n} 分钟起（估算）')
    length.bind('<<ComboboxSelected>>', estimate)
    shot_len.bind('<<ComboboxSelected>>', estimate)
    estimate()

    roster = []

    def load_cast():
        nonlocal roster
        got = cards()
        if not got:
            cast_info.config(text='未发现 ComfyAgent 角色卡（可跳过）')
            return
        roster = [dict(id=c['id'], lock=c.get('lock', ''), note=c.get('cn_note', '')) for c in got.values()]
        cast_info.config(text='演员表：' + '、'.join(c['id'] for c in roster) + f'（{len(roster)} 位）')

    def infer(e=None):
        if busy:
            return
        text = box.get('1.0', 'end-1c')
        match = re.search('(?<![\\d.])(5|10|15|30|45|60)\\s*秒(?:钟)?(?:的|短|视频|悬|校|剧|片|[，。！、,\\s]|$)', text)
        if match:
            length.set(match.group(1) + ' 秒')
        elif '一分钟' in text or '1分钟' in text:
            length.set('60 秒')
        if '竖屏' in text or '9:16' in text:
            aspect.current(1)
        elif '横屏' in text or '16:9' in text:
            aspect.current(0)
        estimate()
    box.bind('<KeyRelease>', infer)
    box.bind('<<Paste>>', lambda e: w.after(20, infer))
    title = label(home, '02    分镜预览    ·    可以直接修改下方文字', font=('Microsoft YaHei UI', 10, 'bold'))
    title.pack(anchor='w', pady=(9, 4))
    style = tk.StringVar()
    cast = tk.StringVar()
    for k, v in [('整体画风', style), ('角色道具', cast)]:
        r = row()
        label(r, k + '  ').pack(side='left')
        e = ttk.Entry(r, textvariable=v)
        e.pack(side='left', fill='x', expand=True)
        controls.append(e)
    r = row()
    pick = ttk.Combobox(r, state='readonly', width=15)
    pick.pack(side='left', padx=(0, 9))
    label(r, '选择镜头，编辑画面和对白。重拍将更换本镜种子，并补齐未完成镜头。').pack(side='left')
    screen = ScrolledText(home, height=4, font=('Microsoft YaHei UI', 11), wrap='word', padx=9, pady=6, relief='flat')
    screen.pack(fill='both', expand=True)
    speech = tk.StringVar()
    sound = tk.StringVar()
    for k, v in [('台词草稿', speech), ('环境音效', sound)]:
        r = row()
        label(r, k + '  ').pack(side='left')
        e = ttk.Entry(r, textvariable=v)
        e.pack(side='left', fill='x', expand=True)
        controls.append(e)
    bottom = row()
    make = btn(bottom, '按分镜生成 / 续做', lambda: start('resume'), True)
    redo = btn(bottom, '重拍本镜', lambda: start('redo'))
    stop = threading.Event()
    pause = btn(bottom, '本镜后暂停', lambda: stop.set())
    openbtn = btn(bottom, '播放成片', lambda: os.startfile(str(movie)))
    folderbtn = btn(bottom, '作品目录', lambda: os.startfile(str(folder or ROOT)))
    status = tk.StringVar(value='输入要求后点“一键生成新片”。每次新建项目，已有作品保留。')
    label(home, '', textvariable=status, wraplength=700, justify='left', font=('Microsoft YaHei UI', 10)).pack(anchor='w', pady=4)
    ROOT.mkdir(parents=True, exist_ok=True)
    folder = movie = None
    data = {}
    index = 0
    busy = False
    events = queue.Queue()

    def refresh():
        nonlocal projects
        projects = sorted(ROOT.glob('*/剧本.json'), reverse=True)
        history['values'] = [p.parent.name[:15] + '  ' + read(p)['片名'] for p in projects]
    projects = []

    def lock(flag):
        nonlocal busy
        busy = flag
        for b in controls + [box, screen]:
            b.configure(state='disabled' if flag else 'normal')
        for b in (length, aspect, history, pick):
            b.configure(state='disabled' if flag else 'readonly')
        pause.config(state='normal' if flag else 'disabled')
        if not folder:
            make.config(state='disabled')
            redo.config(state='disabled')
        if not movie:
            openbtn.config(state='disabled')
        folderbtn.config(state='normal')

    def commit():
        if not folder:
            return
        data['画风'] = style.get()
        data['角色与道具'] = cast.get()
        data['接力'] = bool(relay.get())
        data['镜头'][index].update(画面=screen.get('1.0', 'end-1c').strip(), 台词=speech.get(), 音效=sound.get())
        save(folder / '剧本.json', data)

    def display(j):
        nonlocal index
        index = j
        pick.current(j)
        x = data['镜头'][j]
        screen.config(state='normal')
        screen.delete('1.0', 'end')
        screen.insert('1.0', x['画面'])
        speech.set(x['台词'])
        sound.set(x['音效'])

    def load(path):
        nonlocal folder, movie, data, roster
        folder = path
        data = read(path / '剧本.json')
        movie = max(path.glob('成片_*.mp4'), key=lambda p: p.stat().st_mtime, default=None)
        box.config(state='normal')
        box.delete('1.0', 'end')
        box.insert('1.0', data['要求'])
        length.set(str(5 * len(data['镜头'])) + ' 秒')
        aspect.current(int(data['竖屏']))
        frames = (data['镜头'][0].get('帧数') if data.get('镜头') else None) or SHOT
        shot_len.set(f'{int(secs(frames))} 秒')
        relay.set(bool(data.get('接力')))
        if data.get('角色表'):
            roster = [dict(id=k, lock=v.get('锁', ''), note=v.get('附注', '')) for k, v in data['角色表'].items()]
            cast_info.config(text='演员表：' + '、'.join(c['id'] for c in roster) + f'（{len(roster)} 位）')
        estimate()
        style.set(data['画风'])
        cast.set(data['角色与道具'])
        title.config(text='02    ' + data['片名'] + '   ·   修改后点“按分镜生成”，未改动的成品镜头会复用')
        pick['values'] = [f"镜头 {j + 1} / {len(data['镜头'])}" for j in range(len(data['镜头']))]
        display(0)
        refresh()
        history.current(projects.index(path / '剧本.json'))
        lock(busy)

    def browse(e):
        p = projects[history.current()]
        commit()
        load(p.parent)
        status.set('已载入历史项目，支持续做或重拍。')
    history.bind('<<ComboboxSelected>>', browse)
    pick.bind('<<ComboboxSelected>>', lambda e: (commit(), display(pick.current())))

    def start(mode):
        if busy:
            return
        via_agent = agent.get()
        request = box.get('1.0', 'end-1c').strip()
        each = int(shot_len.get().split()[0])
        count = max(1, min(12, -(-int(length.get().split()[0]) // each)))
        vertical = aspect.current() == 1
        commit()
        if mode in ('resume', 'redo'):
            if (request, count, vertical) != (data['要求'].strip(), len(data['镜头']), data['竖屏']):
                status.set('顶部要求、时长或画幅已变。请点“先看分镜”创建新项目，或从历史项目重新载入。')
                return
            if any((not x['画面'].strip() for x in data['镜头'])):
                status.set('镜头画面不能为空。')
                return
            for x in data['镜头']:
                x['帧数'] = snap(each * 24)
            if mode == 'redo':
                x = data['镜头'][index]
                x['重拍'] = x.get('重拍', 0) + 1
            commit()
        lock(True)
        stop.clear()
        status.set('准备中…')

        def run():
            p = folder

            def log(x):
                events.put(('log', x))
            try:
                if mode in ('plan', 'all'):
                    p = plan(request, count, vertical, roster, log)
                    events.put(('load', p))
                if mode == 'plan':
                    events.put(('done', '分镜已保存。可逐镜检查，再点“按分镜生成 / 续做”。'))
                else:
                    result = render(p, log, stop, via_agent)
                    release()
                    if result:
                        events.put(('film', result))
                    events.put(('done', '已完成，点击“播放成片”。' if result else '已暂停，点“按分镜生成 / 续做”继续。'))
            except Exception as exc:
                events.put(('error', str(exc)))
        threading.Thread(target=run, daemon=True).start()
        w.after(200, poll)

    def poll():
        nonlocal movie
        while not events.empty():
            kind, msg = events.get()
            if kind == 'load':
                load(msg)
            elif kind == 'film':
                movie = msg
            elif kind == 'log':
                status.set(msg)
            else:
                lock(False)
                status.set(msg[:135])
                if kind == 'error':
                    messagebox.showerror('本地任务未完成', msg, parent=w)
        if busy:
            w.after(300, poll)

    def close():
        if busy:
            stop.set()
            status.set('将在本镜结束后暂停，请稍后再关闭。')
            return
        commit()
        w.destroy()
    w.protocol('WM_DELETE_WINDOW', close)
    refresh()
    lock(False)
    infer()
    if test:
        if projects:
            load(projects[0].parent)
        box.delete('1.0', 'end')
        box.insert('1.0', '30秒的竖屏校园喜剧')
        infer()
        assert length.get() == '30 秒' and aspect.current() == 1
        w.update()
        print('UI', w.winfo_reqwidth(), w.winfo_reqheight(), len(projects))
        w.destroy()
    elif not parent:
        w.mainloop()
if __name__ == '__main__':
    app()
