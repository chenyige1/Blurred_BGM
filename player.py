from pathlib import Path
from queue import Empty, Queue
from threading import Thread
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import sounddevice as sd

from audio import Playback, load_track


def clock(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    return f'{minutes}:{seconds:02d}'


class Player:
    def __init__(self, root):
        self.root = root
        self.playback = self.stream = self.seek_job = None
        self.loaded = Queue()

        root.title('模糊化 BGM')
        root.minsize(465, 265)
        root.protocol('WM_DELETE_WINDOW', self.close)
        panel = ttk.Frame(root, padding=20)
        panel.pack(fill='both', expand=True)
        panel.columnconfigure(1, weight=1)

        self.open_button = ttk.Button(panel, text='打开歌曲…', command=self.open_song)
        self.open_button.grid(row=0, column=0, sticky='w')
        self.play_button = ttk.Button(panel, text='播放', command=self.toggle, state='disabled')
        self.play_button.grid(row=0, column=2, sticky='e')
        self.title = ttk.Label(panel, text='请选择本地歌曲', wraplength=415)
        self.title.grid(row=1, column=0, columnspan=3, sticky='w', pady=(14, 4))

        self.progress = tk.DoubleVar()
        self.seek = ttk.Scale(panel, variable=self.progress, command=self.queue_seek, state='disabled')
        self.seek.grid(row=2, column=0, columnspan=3, sticky='ew')
        self.elapsed = ttk.Label(panel, text='0:00 / 0:00')
        self.elapsed.grid(row=3, column=2, sticky='e')

        self.strength = ttk.Label(panel, text='人声模糊  0%')
        self.strength.grid(row=4, column=0, columnspan=3, sticky='w', pady=(10, 4))
        self.amount = tk.DoubleVar()
        ttk.Scale(panel, to=100, variable=self.amount, command=self.set_amount).grid(
            row=5, column=0, columnspan=3, sticky='ew'
        )
        ttk.Label(panel, text='原声').grid(row=6, column=0, sticky='w')
        ttk.Label(panel, text='最强弱化').grid(row=6, column=2, sticky='e')
        self.status = ttk.Label(panel, text='支持 MP3、MP4、M4A、WAV、FLAC、OGG', wraplength=415)
        self.status.grid(row=7, column=0, columnspan=3, sticky='w', pady=(12, 0))
        root.after(75, self.tick)

    def set_amount(self, value):
        amount = float(value)
        self.strength.configure(text=f'人声模糊  {amount:.0f}%')
        if self.playback is not None:
            self.playback.amount = amount / 100

    def open_song(self):
        path = filedialog.askopenfilename(parent=self.root, title='打开本地歌曲', filetypes=[
            ('歌曲和视频', '*.mp3 *.mp4 *.m4a *.wav *.flac *.ogg'), ('所有文件', '*.*'),
        ])
        if not path:
            return
        self.cancel_seek()
        self.close_stream()
        self.open_button.configure(state='disabled')
        self.play_button.configure(state='disabled')
        self.seek.configure(state='disabled')
        self.status.configure(text='正在读取音轨并处理，长文件需要多等一会儿…')
        Thread(target=self.load, args=(Path(path),), daemon=True).start()

    def load(self, path):
        # 在后台读取和预处理，避免卡住窗口。
        try:
            self.loaded.put((path.name, load_track(path), None))
        except (RuntimeError, OSError, ValueError) as exc:
            self.loaded.put((path.name, None, str(exc)))

    def finish_load(self, name, track, error):
        self.open_button.configure(state='normal')
        if error is None:
            self.playback = Playback(track, self.amount.get() / 100)
            self.title.configure(text=name)
            self.seek.configure(to=len(track.samples) / track.rate)
        if self.playback is not None:
            self.play_button.configure(state='normal')
            self.seek.configure(state='normal')
            self.show_position()
        if error is not None:
            self.status.configure(text='未能打开所选文件。')
            messagebox.showerror('无法打开歌曲', error, parent=self.root)
        elif track.mono:
            self.status.configure(text='单声道：滑块会削弱人声所在频段，也会影响乐器。')
        else:
            self.status.configure(text='立体声：滑块会削弱中央的人声频段。')

    def close_stream(self):
        if self.stream is not None:
            self.stream.abort()
            self.stream.close()
            self.stream = None

    def start(self):
        track = self.playback.track
        try:
            if self.stream is None:
                self.stream = sd.OutputStream(
                    samplerate=track.rate, channels=2, dtype='float32', callback=self.playback.callback
                )
            if not self.stream.stopped:
                self.stream.stop(ignore_errors=False)
            self.stream.start()
        except sd.PortAudioError as exc:
            self.close_stream()
            messagebox.showerror('无法播放', f'请检查 Windows 默认输出设备：{exc}', parent=self.root)

    def toggle(self):
        if self.playback is None or self.open_button.instate(['disabled']):
            return
        if self.seek_job is not None:
            self.apply_seek()
        if self.stream is not None and self.stream.active:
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
        self.cancel_seek()
        track = self.playback.track
        self.elapsed.configure(text=f'{clock(float(value))} / {clock(len(track.samples) / track.rate)}')
        self.seek_job = self.root.after(120, self.apply_seek)

    def apply_seek(self):
        self.cancel_seek()
        track = self.playback.track
        requested = self.progress.get()
        active = self.stream is not None and self.stream.active
        if active:
            self.stream.abort()
        self.playback.position = min(int(requested * track.rate), len(track.samples))
        if active and self.playback.position < len(track.samples):
            self.start()
        self.show_position()

    def show_position(self):
        track = self.playback.track
        if self.seek_job is None:
            current = self.playback.position / track.rate
            self.progress.set(current)
            self.elapsed.configure(text=f'{clock(current)} / {clock(len(track.samples) / track.rate)}')
        active = self.stream is not None and self.stream.active
        self.play_button.configure(text='暂停' if active else '播放')

    def tick(self):
        try:
            result = self.loaded.get_nowait()
        except Empty:
            pass
        else:
            self.finish_load(*result)
        if self.playback is not None and not self.open_button.instate(['disabled']):
            self.show_position()
        self.root.after(75, self.tick)

    def close(self):
        self.cancel_seek()
        self.close_stream()
        self.root.destroy()


if __name__ == '__main__':
    root = tk.Tk()
    Player(root)
    root.mainloop()
