from pathlib import Path
from queue import Empty, Queue
import subprocess
import sys
from threading import Thread
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

import sounddevice as sd

from audio import Mix, Playback, load_track
from live_panel import LivePanel
from presets import read_presets, write_presets

MODES = ('顺序播放', '列表循环', '单曲循环')
SLIDERS = (
    ('amount', '人声总弱化'),
    ('low', '低段 · 厚度（180–750 Hz）'),
    ('mid', '中段 · 字音（750–2500 Hz）'),
    ('high', '高段 · 齿音（2500–6500 Hz）'),
    ('side', '两侧声音弱化'),
    ('balance', '左右声道平衡'),
)


def clock(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    return f'{minutes}:{seconds:02d}'


def next_index(index, size, mode):
    if mode == MODES[2]:
        return index
    if index + 1 < size:
        return index + 1
    return 0 if mode == MODES[1] else None


class Player:
    def __init__(self, root):
        self.root = root
        self.playback = self.stream = self.seek_job = self.index = None
        self.running = self.loading = False
        self.loaded = Queue()
        self.paths = []
        self.mix = Mix()

        root.title('模糊化 BGM')
        root.minsize(850, 480)
        root.protocol('WM_DELETE_WINDOW', self.close)
        panel = ttk.Frame(root, padding=16)
        panel.pack(fill='both', expand=True)
        panel.columnconfigure(0, weight=2)
        panel.columnconfigure(1, weight=3)
        panel.rowconfigure(0, weight=1)

        self.tabs = ttk.Notebook(panel)
        self.tabs.grid(row=0, column=0, sticky='nsew', padx=(0, 10))
        self.local = ttk.Frame(self.tabs, padding=8)
        self.local.columnconfigure(0, weight=1)
        self.local.rowconfigure(2, weight=1)
        self.tabs.add(self.local, text='本地文件')
        self.live = LivePanel(self.tabs, lambda: self.mix)
        self.tabs.add(self.live, text='实时输入')
        self.tabs.bind('<<NotebookTabChanged>>', self.switch_mode)

        toolbar = ttk.Frame(self.local)
        toolbar.grid(row=0, column=0, sticky='ew')
        ttk.Button(toolbar, text='添加歌曲…', command=self.add_songs).pack(side='left')
        ttk.Button(toolbar, text='上一首', command=lambda: self.step(-1)).pack(side='left', padx=(10, 4))
        self.play_button = ttk.Button(toolbar, text='播放', command=self.toggle, state='disabled')
        self.play_button.pack(side='left')
        ttk.Button(toolbar, text='下一首', command=lambda: self.step(1)).pack(side='left', padx=4)
        self.mode = ttk.Combobox(toolbar, values=MODES, state='readonly', width=10)
        self.mode.current(0)
        self.mode.pack(side='right')

        now = ttk.Frame(self.local)
        now.grid(row=1, column=0, sticky='ew', pady=10)
        self.title = ttk.Label(now, text='请添加本地歌曲', wraplength=385)
        self.title.pack(anchor='w')
        self.progress = tk.DoubleVar()
        self.seek = ttk.Scale(now, variable=self.progress, command=self.queue_seek, state='disabled')
        self.seek.pack(fill='x', pady=(5, 0))
        self.elapsed = ttk.Label(now, text='0:00 / 0:00')
        self.elapsed.pack(anchor='e')

        playlist = ttk.LabelFrame(self.local, text='播放列表 · 双击播放', padding=8)
        playlist.grid(row=2, column=0, sticky='nsew')
        self.listbox = tk.Listbox(playlist, exportselection=False, width=22, height=10)
        scrollbar = ttk.Scrollbar(playlist, command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side='right', fill='y')
        self.listbox.pack(side='left', expand=True, fill='both')
        self.listbox.bind('<Double-1>', self.play_selected)
        self.listbox.bind('<Return>', self.play_selected)

        mixer = ttk.LabelFrame(panel, text='声音调节', padding=10)
        mixer.grid(row=0, column=1, sticky='nsew')
        mixer.columnconfigure(0, weight=1)
        self.values, self.readouts = {}, {}
        for i, (key, label) in enumerate(SLIDERS):
            ttk.Label(mixer, text=label).grid(row=2 * i, column=0, sticky='w')
            readout = ttk.Label(mixer, width=9, anchor='e')
            readout.grid(row=2 * i, column=1, sticky='e')
            self.readouts[key] = readout
            var = tk.DoubleVar()
            self.values[key] = var
            ttk.Scale(mixer, from_=-100 if key == 'balance' else 0, to=100,
                      variable=var, command=self.update_mix).grid(
                          row=2 * i + 1, column=0, columnspan=2, sticky='ew', pady=(0, 4))

        presets_bar = ttk.Frame(panel)
        presets_bar.grid(row=1, column=0, columnspan=2, sticky='ew', pady=(12, 4))
        ttk.Label(presets_bar, text='预设').pack(side='left', padx=(0, 6))
        self.preset = ttk.Combobox(presets_bar, state='readonly', width=19)
        self.preset.pack(side='left')
        ttk.Button(presets_bar, text='加载', command=self.load_preset).pack(side='left', padx=(6, 0))
        ttk.Button(presets_bar, text='保存为…', command=self.save_preset).pack(side='left', padx=6)
        ttk.Button(presets_bar, text='恢复原声', command=self.reset_mix).pack(side='left')
        self.status = ttk.Label(panel, text='支持 MP3、MP4、M4A、WAV、FLAC、OGG', wraplength=630)
        self.status.grid(row=2, column=0, columnspan=2, sticky='w')
        try:
            self.presets = read_presets()
        except (OSError, ValueError):
            self.presets = {}
            self.status.configure(text='没能读取预设文件。')
        self.preset.configure(values=sorted(self.presets))
        self.update_mix()
        root.after(60, self.tick)

    def local_mode(self):
        return self.tabs.select() == str(self.local)

    def switch_mode(self, _event=None):
        if self.local_mode():
            self.live.stop()
            return
        self.cancel_seek()
        self.close_stream()
        if self.playback is not None:
            self.show_position()

    def update_mix(self, _value=None):
        controls = {key: var.get() / 100 for key, var in self.values.items()}
        self.mix = Mix(**controls)
        for key, value in controls.items():
            percent = round(value * 100)
            text = f'{percent}%'
            if key == 'balance':
                text = '居中' if percent == 0 else f'{"左" if percent < 0 else "右"} {abs(percent)}%'
            self.readouts[key].configure(text=text)
        if self.playback is not None:
            self.playback.mix = self.mix
        self.live.set_mix(self.mix)

    def apply_mix(self, mix):
        for key, var in self.values.items():
            var.set(getattr(mix, key) * 100)
        self.update_mix()

    def reset_mix(self):
        self.apply_mix(Mix())
        self.preset.set('')
        self.status.configure(text='已恢复原声。')

    def load_preset(self):
        name = self.preset.get()
        if name in self.presets:
            self.apply_mix(self.presets[name])
            self.status.configure(text=f'已加载预设：{name}')

    def save_preset(self):
        name = simpledialog.askstring('保存预设', '输入预设名称（同名会更新）：', parent=self.root)
        if not name or not name.strip():
            return
        name = name.strip()
        presets = {**self.presets, name: self.mix}
        try:
            write_presets(presets)
        except OSError as exc:
            messagebox.showerror('无法保存预设', str(exc), parent=self.root)
            return
        self.presets = presets
        self.preset.configure(values=sorted(presets))
        self.preset.set(name)
        self.status.configure(text=f'已保存预设：{name}')

    def add_songs(self):
        files = filedialog.askopenfilenames(parent=self.root, title='添加本地歌曲', filetypes=[
            ('歌曲和视频', '*.mp3 *.mp4 *.m4a *.wav *.flac *.ogg'), ('所有文件', '*.*'),
        ])
        for file in files:
            path = Path(file)
            if path not in self.paths:
                self.paths.append(path)
                self.listbox.insert('end', path.name)
        if self.paths and self.index is None:
            self.load_index(0, autoplay=False)

    def play_selected(self, _event=None):
        selection = self.listbox.curselection()
        if selection:
            self.load_index(selection[0], autoplay=True)

    def step(self, direction):
        if self.index is None or self.loading:
            return
        target = self.index + direction
        if self.mode.get() == MODES[1]:
            target %= len(self.paths)
        if 0 <= target < len(self.paths):
            self.load_index(target, autoplay=True)

    def load_index(self, index, autoplay):
        if self.loading:
            return
        self.cancel_seek()
        if index == self.index and self.playback is not None:
            self.close_stream()
            self.playback.position = 0
            if autoplay and self.local_mode():
                self.start()
            self.show_position()
            return
        self.close_stream()
        self.playback = None
        self.index = index
        self.loading = True
        self.listbox.selection_clear(0, 'end')
        self.listbox.selection_set(index)
        self.listbox.see(index)
        path = self.paths[index]
        self.title.configure(text=path.name)
        self.progress.set(0)
        self.elapsed.configure(text='0:00 / 0:00')
        self.play_button.configure(text='播放', state='disabled')
        self.seek.configure(state='disabled')
        self.status.configure(text='正在读取音轨并处理…')
        Thread(target=self.load, args=(path, autoplay), daemon=True).start()

    def load(self, path, autoplay):
        # 解码和频段预处理放在后台，以便继续调节界面。
        try:
            self.loaded.put((load_track(path), autoplay, None))
        except (RuntimeError, OSError, ValueError) as exc:
            self.loaded.put((None, autoplay, str(exc)))

    def finish_load(self, track, autoplay, error):
        self.loading = False
        if error is not None:
            self.status.configure(text=f'无法打开歌曲：{error}')
            return
        self.playback = Playback(track, self.mix)
        self.seek.configure(to=len(track.samples) / track.rate, state='normal')
        self.play_button.configure(state='normal')
        self.status.configure(text='单声道：没有两侧声音可以削弱。' if track.mono else '立体声音轨已就绪。')
        if autoplay and self.local_mode():
            self.start()
        self.show_position()

    def close_stream(self):
        self.running = False
        if self.stream is not None:
            self.stream.abort()
            self.stream.close()
            self.stream = None

    def start(self):
        try:
            if self.stream is None:
                self.stream = sd.OutputStream(samplerate=self.playback.track.rate, channels=2,
                                              dtype='float32', callback=self.playback.callback)
            if not self.stream.stopped:
                self.stream.stop(ignore_errors=False)
            self.stream.start()
            self.running = True
        except sd.PortAudioError as exc:
            self.close_stream()
            messagebox.showerror('无法播放', f'请检查 Windows 默认输出设备：{exc}', parent=self.root)

    def toggle(self):
        if self.playback is None or self.loading:
            return
        was_running = self.running
        if self.seek_job is not None:
            self.apply_seek()
        if was_running:
            self.running = False
            if self.stream is not None and not self.stream.stopped:
                self.stream.stop()
        else:
            if self.playback.position >= len(self.playback.track.samples):
                self.playback.position = 0
            self.start()
        self.show_position()

    def cancel_seek(self):
        if self.seek_job is not None:
            self.root.after_cancel(self.seek_job)
            self.seek_job = None

    def queue_seek(self, value):
        if self.playback is None or self.loading:
            return
        self.cancel_seek()
        track = self.playback.track
        self.elapsed.configure(text=f'{clock(float(value))} / {clock(len(track.samples) / track.rate)}')
        self.seek_job = self.root.after(120, self.apply_seek)

    def apply_seek(self):
        self.cancel_seek()
        track = self.playback.track
        requested = self.progress.get()
        resume = self.running
        if resume:
            self.running = False
            self.stream.abort()
        self.playback.position = min(int(requested * track.rate), len(track.samples))
        if resume and self.playback.position < len(track.samples):
            self.start()
        self.show_position()

    def show_position(self):
        track = self.playback.track
        if self.seek_job is None:
            current = self.playback.position / track.rate
            self.progress.set(current)
            self.elapsed.configure(text=f'{clock(current)} / {clock(len(track.samples) / track.rate)}')
        self.play_button.configure(text='暂停' if self.running else '播放')

    def tick(self):
        self.live.tick()
        try:
            result = self.loaded.get_nowait()
        except Empty:
            pass
        else:
            self.finish_load(*result)
        if (self.running and not self.stream.active and self.seek_job is None):
            self.running = False
            if self.playback.position >= len(self.playback.track.samples):
                target = next_index(self.index, len(self.paths), self.mode.get())
                if target is not None:
                    self.load_index(target, autoplay=True)
        if self.playback is not None:
            self.show_position()
        self.root.after(60, self.tick)

    def close(self):
        self.live.stop()
        self.cancel_seek()
        self.close_stream()
        self.root.destroy()


def smoke_test():
    from imageio_ffmpeg import get_ffmpeg_exe

    # 验证打包后的 Tcl/Tk、音频库和解码程序均可加载。
    root = tk.Tk()
    root.withdraw()
    player = Player(root)
    try:
        root.update()
        sd.query_devices()
        subprocess.run([get_ffmpeg_exe(), '-version'], capture_output=True, check=True,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        for filename in sys.argv[2:]:
            load_track(Path(filename))
    finally:
        player.close()


if __name__ == '__main__':
    if sys.argv[1:2] == ['--smoke-test']:
        smoke_test()
        raise SystemExit(0)
    root = tk.Tk()
    Player(root)
    root.mainloop()
