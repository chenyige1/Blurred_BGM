# 模糊化 BGM

一个 Windows 本地播放器，打开歌曲后可以边播边调人声弱化程度。不需要模型、FFmpeg 或虚拟声卡。

## 启动

在项目目录的 PowerShell 中运行：

```powershell
conda activate cyg
python -m pip install -r requirements.txt
python player.py
```

依赖只需安装一次。点击「打开歌曲…」选择 MP3、WAV、FLAC 或 OGG，再点击「播放」。上方滑块跳转进度，下方滑块调节模糊程度。声音从 Windows 默认输出设备播放。

## 怎么试

用左右声道有明显差异的普通立体声歌曲，从 `0%` 听到 `60%`、再试 `100%`。这版通过降低两个声道共有的人声频段来弱化歌词，所以居中的乐器也可能变轻，左右分散的和声可能仍能听清。单声道只有频段削弱。`100%` 表示最强弱化，不保证得到纯伴奏。
