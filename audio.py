from dataclasses import dataclass
from pathlib import Path
import os
import subprocess

import numpy as np
import sounddevice as sd
import soundfile as sf
from scipy.signal import butter, sosfiltfilt


@dataclass
class Track:
    samples: np.ndarray
    center_bands: np.ndarray
    rate: int
    mono: bool

    @property
    def max_reduction(self):
        return 0.70 if self.mono else 0.98


def decode_with_ffmpeg(path: Path):
    try:
        from imageio_ffmpeg import get_ffmpeg_exe

        executable = get_ffmpeg_exe()
    except (ImportError, RuntimeError) as exc:
        raise ValueError('缺少 MP4 解码组件，请运行 python -m pip install -r requirements.txt。') from exc

    # 只读本地文件的第一条音轨，并统一成常见的输出采样率。
    rate = 48000
    result = subprocess.run(
        [executable, '-nostdin', '-hide_banner', '-loglevel', 'error',
         '-protocol_whitelist', 'file,pipe', '-i', str(path.resolve()), '-map', '0:a:0',
         '-vn', '-sn', '-dn', '-ac', '2', '-ar', str(rate), '-f', 'f32le', 'pipe:1'],
        capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
    )
    if result.returncode or not result.stdout:
        detail = result.stderr.decode('utf-8', errors='replace')
        if 'matches no streams' in detail or (not result.returncode and not result.stdout):
            raise ValueError('文件没有可播放的音轨。')
        raise ValueError('无法解码音轨，文件可能已损坏或格式不受支持。')
    return np.frombuffer(result.stdout, dtype='<f4').reshape(-1, 2), rate


def read_audio(path: Path):
    with path.open('rb') as source:
        signature = source.read(12)
    if path.suffix.lower() in {'.mp4', '.m4a'} or signature[4:8] == b'ftyp':
        return decode_with_ffmpeg(path)
    try:
        samples, rate = sf.read(path, dtype='float32', always_2d=True)
        if samples.shape[1] <= 2:
            return samples, rate
    except sf.LibsndfileError:
        pass
    return decode_with_ffmpeg(path)


def load_track(path: Path) -> Track:
    samples, rate = read_audio(path)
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
    pad = min(len(samples) - 1, 21)
    voice_band = sosfiltfilt(sos, center, padlen=pad)

    def lowpass(cutoff):
        sections = butter(3, cutoff, fs=rate, output='sos').astype(np.float32)
        return sosfiltfilt(sections, voice_band, padlen=pad)

    # 三段相加等于原有的人声频段，总强度滑块保持原有的处理方式。
    lower = lowpass(min(750, high / 3))
    lower_middle = lowpass(min(2500, 2 * high / 3))
    bands = np.array([lower, lower_middle - lower, voice_band - lower_middle], dtype=np.float32)
    return Track(samples, bands, rate, mono)


@dataclass(frozen=True)
class Mix:
    amount: float = 0
    low: float = 0
    mid: float = 0
    high: float = 0
    side: float = 0
    balance: float = 0

    def gains(self, max_reduction):
        remaining = 1 - self.amount
        center = [(self.amount + remaining * v) * max_reduction
                  for v in (self.low, self.mid, self.high)]
        return (*center, self.side, 1 - max(0, self.balance), 1 + min(0, self.balance))


class Playback:
    def __init__(self, track: Track, mix: Mix):
        self.track = track
        self.position = 0
        self.mix = mix
        self._gains = mix.gains(track.max_reduction)

    def callback(self, outdata, frames, _time, _status):
        start = self.position
        end = min(start + frames, len(self.track.samples))
        count = end - start
        out = outdata[:count]
        out[:] = self.track.samples[start:end]
        target = self.mix.gains(self.track.max_reduction)

        def gain(index):
            old, new = self._gains[index], target[index]
            if count > 1 and old != new:
                # 滑动时在一个音频块内渐变，避免突然改变增益。
                return np.linspace(old, new, count, dtype=np.float32)
            return new

        if count:
            if not self.track.mono and (self._gains[3] or target[3]):
                side = (out[:, 0] - out[:, 1]) * (0.5 * gain(3))
                out[:, 0] -= side
                out[:, 1] += side
            for i in range(3):
                if self._gains[i] or target[i]:
                    reduction = gain(i) * self.track.center_bands[i, start:end]
                    out -= reduction[:, None]
            for channel in range(2):
                if self._gains[channel + 4] != 1 or target[channel + 4] != 1:
                    out[:, channel] *= gain(channel + 4)
            np.clip(out, -1, 1, out=out)
        self._gains = target
        outdata[count:] = 0
        self.position = end
        if end == len(self.track.samples):
            raise sd.CallbackStop
