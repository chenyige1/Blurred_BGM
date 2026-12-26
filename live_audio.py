from dataclasses import dataclass
import re

import numpy as np
import sounddevice as sd

from audio import Mix

HOP = 512


@dataclass(frozen=True)
class Device:
    index: int
    name: str
    host: int
    host_name: str
    inputs: int
    outputs: int
    rate: int
    default_output: bool

    @property
    def label(self):
        return f'{self.name} · {self.host_name} [{self.index}]'

    @property
    def cable_endpoint(self):
        return re.match(r'^\s*CABLE(?:[- ]\w+)?\s+(input|output)\b', self.name, re.IGNORECASE)

    @property
    def cable_input(self):
        # 「CABLE Output」是本程序用来读声音的输入端。
        endpoint = self.cable_endpoint
        return endpoint is not None and endpoint[1].lower() == 'output'

    @property
    def monitor_output(self):
        return self.outputs >= 2 and self.cable_endpoint is None


def list_devices():
    hosts = sd.query_hostapis()
    return [Device(i, d['name'], d['hostapi'], hosts[d['hostapi']]['name'],
                   d['max_input_channels'], d['max_output_channels'], int(d['default_samplerate']),
                   i == hosts[d['hostapi']]['default_output_device'])
            for i, d in enumerate(sd.query_devices())]


class LiveProcessor:
    def __init__(self, rate, mix: Mix, input_channels=2):
        self.mix = mix
        self.peak = 0.0
        self.interruptions = 0
        self._max_reduction = 0.70 if input_channels == 1 else 0.98
        self._gains = mix.gains(self._max_reduction)
        self._previous = np.zeros((HOP, 2), dtype=np.float32)
        self._frame = np.zeros(2 * HOP, dtype=np.float32)
        self._tail = np.zeros(HOP, dtype=np.float32)
        # 用半帧重叠的窗平滑地改变频谱，处理后的中置信号能与原声对齐。
        self._window = np.sqrt(np.hanning(2 * HOP + 1)[:-1]).astype(np.float32)
        frequencies = np.fft.rfftfreq(2 * HOP, 1 / rate)

        def lowpass(cutoff):
            return 1 / (1 + (frequencies / cutoff) ** 6)

        voice = (1 - lowpass(180)) * lowpass(6500)
        lower, middle = lowpass(750), lowpass(2500)
        self._bands = voice * np.array([lower, middle - lower, 1 - middle])

    def callback(self, indata, outdata, frames, _time, status):
        if status:
            self.interruptions += 1
        if frames != HOP:
            outdata.fill(0)
            self.interruptions += 1
            return
        self.peak = max(float(np.max(np.abs(indata))), 0.85 * self.peak)
        gains = self.mix.gains(self._max_reduction)
        outdata[:] = self._previous
        reduction = self._tail.copy()
        if any(gains[:3]):
            self._frame[:HOP] = self._previous.mean(axis=1)
            self._frame[HOP:] = indata.mean(axis=1)
            mask = gains[0] * self._bands[0] + gains[1] * self._bands[1] + gains[2] * self._bands[2]
            filtered = np.fft.irfft(np.fft.rfft(self._frame * self._window) * mask) * self._window
            reduction += filtered[:HOP]
            self._tail[:] = filtered[HOP:]
        else:
            self._tail.fill(0)

        def ramp(index):
            old, new = self._gains[index], gains[index]
            if old == new:
                return new
            return np.linspace(old, new, HOP, dtype=np.float32)

        if self._gains[3] or gains[3]:
            side = (outdata[:, 0] - outdata[:, 1]) * (0.5 * ramp(3))
            outdata[:, 0] -= side
            outdata[:, 1] += side
        outdata -= reduction[:, None]
        outdata[:, 0] *= ramp(4)
        outdata[:, 1] *= ramp(5)
        np.clip(outdata, -1, 1, out=outdata)
        self._previous[:] = indata
        self._gains = gains


class LiveMonitor:
    def __init__(self, source: Device, sink: Device, mix: Mix):
        if not source.inputs or not sink.monitor_output or source.host != sink.host:
            raise ValueError('请选择同一音频接口下的输入设备和耳机或扬声器。')
        channels = min(source.inputs, 2)
        last_error = None
        for rate in dict.fromkeys((48000, 44100, source.rate, sink.rate)):
            if rate <= 0:
                continue
            processor = LiveProcessor(rate, mix, channels)
            stream = None
            try:
                stream = sd.Stream(device=(source.index, sink.index), samplerate=rate,
                                   channels=(channels, 2), dtype='float32', blocksize=HOP,
                                   latency='low', callback=processor.callback)
                stream.start()
            except sd.PortAudioError as exc:
                last_error = exc
                if stream is not None:
                    stream.close()
                continue
            self.stream = stream
            self.processor = processor
            self.rate = rate
            return
        raise ValueError('输入和输出没有成功连接。可切换到同为 WASAPI 或 MME 的另一组设备。') from last_error

    def close(self):
        self.stream.abort()
        self.stream.close()
