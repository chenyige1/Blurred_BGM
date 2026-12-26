import math
import os
from tkinter import ttk

import sounddevice as sd

from live_audio import LiveMonitor, list_devices


class LivePanel(ttk.Frame):
    def __init__(self, parent, get_mix):
        super().__init__(parent, padding=(10, 12))
        self.get_mix = get_mix
        self.monitor = None
        self.devices = {}
        self.sinks = {}
        self.columnconfigure(0, weight=1)

        ttk.Label(self, text='网易云实时输入').grid(sticky='w')
        ttk.Label(self, text='网易云输出 → CABLE Input\nCABLE Output → 本工具 → 耳机',
                  justify='left').grid(sticky='w', pady=(4, 12))

        ttk.Label(self, text='输入设备（选择 CABLE Output）').grid(sticky='w')
        self.source = ttk.Combobox(self, state='readonly', width=28)
        self.source.grid(sticky='ew', pady=(3, 9))
        self.source.bind('<<ComboboxSelected>>', self.select_input)
        ttk.Label(self, text='输出设备（选择耳机或扬声器）').grid(sticky='w')
        self.sink = ttk.Combobox(self, state='readonly', width=28)
        self.sink.grid(sticky='ew', pady=(3, 9))
        self.sink.bind('<<ComboboxSelected>>', self.select_output)

        toolbar = ttk.Frame(self)
        toolbar.grid(sticky='ew', pady=(0, 14))
        self.toggle = ttk.Button(toolbar, text='开始监听', command=self.toggle_monitor)
        self.toggle.pack(side='left')
        self.refresh = ttk.Button(toolbar, text='刷新设备', command=self.refresh_devices)
        self.refresh.pack(side='left', padx=8)
        if os.name == 'nt':
            ttk.Button(toolbar, text='音量混合器', command=self.open_volume_mixer).pack(side='left')
        ttk.Label(self, text='输入电平').grid(sticky='w')
        self.level = ttk.Progressbar(self, maximum=60, mode='determinate')
        self.level.grid(sticky='ew', pady=(4, 5))
        self.meter_label = ttk.Label(self, text='未开始')
        self.meter_label.grid(sticky='w')
        self.info = ttk.Label(self, wraplength=300, justify='left')
        self.info.grid(sticky='w', pady=(10, 0))
        self.refresh_devices()

    def open_volume_mixer(self):
        try:
            os.startfile('ms-settings:apps-volume')
        except OSError:
            self.info.configure(text='请在 Windows 设置 → 系统 → 声音中打开音量混合器。')

    def refresh_devices(self):
        if self.monitor is not None:
            return
        old = self.source.get()
        try:
            devices = list_devices()
        except sd.PortAudioError as exc:
            self.info.configure(text=f'无法读取音频设备：{exc}')
            return
        inputs = [dev for dev in devices if dev.inputs]
        inputs.sort(key=lambda dev: (not dev.cable_input, 'WASAPI' not in dev.host_name, dev.index))
        self.devices = {dev.label: dev for dev in inputs}
        self.sinks = {dev.label: dev for dev in devices if dev.monitor_output}
        self.source.configure(values=tuple(self.devices))
        first_cable = next((dev.label for dev in inputs if dev.cable_input), '')
        self.source.set(old if old in self.devices else first_cable)
        self.select_input()

    def select_input(self, _event=None):
        source = self.devices.get(self.source.get())
        outputs = [dev for dev in self.sinks.values() if source is not None and dev.host == source.host]
        outputs.sort(key=lambda dev: (not dev.default_output, dev.index))
        options = tuple(dev.label for dev in outputs)
        old = self.sink.get()
        self.sink.configure(values=options)
        self.sink.set(old if old in options else (options[0] if options else ''))
        if source is None:
            text = '未选输入。接入网易云时，请先安装虚拟声卡，再选择 CABLE Output。'
        elif not outputs:
            text = '此输入没有可配对的输出，请选择另一个名称相同但音频接口不同的设备。'
        elif source.cable_input:
            text = '请确认网易云正在播放，并且它的输出已切到 CABLE Input。'
        else:
            text = '当前输入不是 CABLE Output。如选的是麦克风，请戴耳机试听。'
        self.info.configure(text=text)
        self.select_output()

    def select_output(self, _event=None):
        source = self.devices.get(self.source.get())
        sink = self.sinks.get(self.sink.get())
        enabled = source is not None and sink is not None and source.host == sink.host
        self.toggle.configure(state='normal' if enabled else 'disabled')

    def toggle_monitor(self):
        if self.monitor is not None:
            self.stop()
            return
        source = self.devices.get(self.source.get())
        sink = self.sinks.get(self.sink.get())
        if source is None or sink is None:
            return
        try:
            self.monitor = LiveMonitor(source, sink, self.get_mix())
        except (ValueError, sd.PortAudioError) as exc:
            self.info.configure(text=str(exc))
            return
        self.source.configure(state='disabled')
        self.sink.configure(state='disabled')
        self.refresh.configure(state='disabled')
        self.toggle.configure(text='停止监听')
        self.info.configure(text=f'监听中 · {self.monitor.rate / 1000:g} kHz')

    def set_mix(self, mix):
        if self.monitor is not None:
            self.monitor.processor.mix = mix

    def tick(self):
        monitor = self.monitor
        if monitor is None:
            return
        try:
            active = monitor.stream.active
        except sd.PortAudioError:
            active = False
        if not active:
            self.stop('音频设备已断开。请刷新设备后重新开始。')
            return
        processor = monitor.processor
        db = 20 * math.log10(max(processor.peak, 0.001))
        self.level.configure(value=max(0, min(60, db + 60)))
        text = '等待输入声音…' if db <= -58 else f'{min(0, db):.0f} dBFS'
        if processor.interruptions:
            text += f' · 音频中断 {processor.interruptions} 次'
        self.meter_label.configure(text=text)

    def stop(self, message='已停止实时监听。'):
        if self.monitor is None:
            return
        self.monitor.close()
        self.monitor = None
        self.source.configure(state='readonly')
        self.sink.configure(state='readonly')
        self.refresh.configure(state='normal')
        self.toggle.configure(text='开始监听')
        self.level.configure(value=0)
        self.meter_label.configure(text='未开始')
        self.info.configure(text=message)
