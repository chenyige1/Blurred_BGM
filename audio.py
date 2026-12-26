from dataclasses import dataclass
from pathlib import Path

import numpy as np
import sounddevice as sd
import soundfile as sf
from scipy.signal import butter, sosfiltfilt


@dataclass
class Track:
    samples: np.ndarray
    center_band: np.ndarray
    rate: int
    mono: bool

    @property
    def max_reduction(self):
        return 0.70 if self.mono else 0.98


def load_track(path: Path) -> Track:
    samples, rate = sf.read(path, dtype='float32', always_2d=True)
    if len(samples) == 0:
        raise ValueError('文件没有可播放的音频。')
    if samples.shape[1] not in (1, 2):
        raise ValueError('请选择单声道或立体声文件。')
    if rate <= 400:
        raise ValueError('文件的采样率过低。')

    # 左右共有的中置信号通常包含主唱，也可能包含鼓、贝斯等乐器。
    mono = samples.shape[1] == 1 or np.array_equal(samples[:, 0], samples[:, -1])
    center = samples.mean(axis=1, dtype=np.float32)
    high = min(6500, 0.45 * rate)
    low = min(180, high / 2)
    sos = butter(3, (low, high), btype='bandpass', fs=rate, output='sos').astype(np.float32)
    center_band = sosfiltfilt(sos, center, padlen=min(len(samples) - 1, 21))
    return Track(samples, center_band, rate, mono)


class Playback:
    def __init__(self, track: Track, amount: float):
        self.track = track
        self.position = 0
        self.amount = amount
        self._gain = track.max_reduction * amount

    def callback(self, outdata, frames, _time, _status):
        start = self.position
        end = min(start + frames, len(self.track.samples))
        count = end - start
        outdata[:count] = self.track.samples[start:end]
        target = self.track.max_reduction * self.amount
        gain = target
        if count > 1 and target != self._gain:
            # 一块音频内渐变，避免快速拖动时产生突变声。
            gain = np.linspace(self._gain, target, count, dtype=np.float32)
        if count and (target or self._gain):
            reduction = gain * self.track.center_band[start:end]
            outdata[:count] -= reduction[:, None]
        self._gain = target
        np.clip(outdata[:count], -1, 1, out=outdata[:count])
        outdata[count:] = 0
        self.position = end
        if end == len(self.track.samples):
            raise sd.CallbackStop
