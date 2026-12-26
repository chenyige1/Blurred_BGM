# 模糊化 BGM

想听歌当背景，又总被歌词带跑？可以用这个 Windows 小工具压低人声，边放边调。它能播本地文件，也能接网易云音乐的声音。

## 免安装版

拿到 `Blurred_BGM-Windows-x64.zip` 后，右键选「全部解压缩」，双击解压目录里的 `Blurred_BGM.exe`。不用装 Python 或 Conda。请把 `.exe` 和旁边的 `_internal` 文件夹放在一起，整个目录可以移动。

只听本地歌曲，打开就能用。要接网易云，先看下面的虚拟声卡设置。

## 播放本地歌曲

![本地文件界面：播放列表、进度条和声音调节](docs/images/local-player.png)

点「添加歌曲…」可一次选多首，双击列表里的歌开始播放。拖动进度条可以跳转，右上角可选顺序播放、列表循环或单曲循环。

支持 MP3、MP4、M4A、WAV、FLAC 和 OGG。MP4 只播音轨。

## 接入网易云音乐

![实时输入界面：虚拟声卡、耳机和输入电平](docs/images/live-input.png)

1. 从 [VB-Audio 官网](https://vb-audio.com/Cable/) 下载 Windows 版 VB-CABLE，解压后按官方说明安装，完成后重启 Windows。免安装包不含这项驱动。
2. 先让网易云播放一首歌。在工具里切到「实时输入」，点「音量混合器」，把 **网易云的输出** 改成 `CABLE Input`。Windows 的默认输出留在耳机或扬声器。
3. 在工具里把 **输入** 选为 `CABLE Output`，**输出** 选为耳机或扬声器。同名设备出现多次时，输入和输出要选同一种接口。可以先试 `WASAPI`，连不上再试截图里的 `MME`。
4. 点「开始监听」。电平条跳动后，可以拖右边的滑块试听。切歌还在网易云里操作。

电平不动时，先看网易云是否在播放，以及它的输出是否真的是 `CABLE Input`。刚装完驱动却找不到设备，可以重开工具；如果听到两份声音，检查 Windows 是否给 `CABLE Output` 开启了「侦听此设备」。想恢复网易云直出，在音量混合器里把网易云的输出改回默认设备，再停止监听。

## 滑块怎么调

先把「人声总弱化」拉到 30%～50%。歌词还清楚，就先拉高「中段」。听到的主要是两边的和声或混响，再试一点「两侧声音弱化」。

| 滑块 | 听起来有什么变化 |
| --- | --- |
| 人声总弱化 | 把中央的低、中、高三个频段一起压低。 |
| 低段 · 厚度（180–750 Hz） | 减弱偏低的歌声，鼓和贝斯也可能变轻。 |
| 中段 · 字音（750–2500 Hz） | 压低居中的字音，可以从这条开始细调。 |
| 高段 · 齿音（2500–6500 Hz） | 减弱齿音和辅音，也可能让乐器没那么亮。 |
| 两侧声音弱化 | 压低左右不同的声音，和声可能变轻，伴奏也会听起来更窄。 |
| 左右声道平衡 | 向左拖会压低右声道，向右拖会压低左声道。 |

三个频段可以单独调，也可以叠加在总弱化上。总弱化到 100% 时，三个频段已压到最大。不同歌曲的混音差别很大，有些歌词仍会听得见；这套处理也会影响落在相同位置和频段的乐器。

调好后点「保存为…」给六个滑块存一套预设。下次选名字点「加载」即可；点「恢复原声」会把滑块复位。免安装版的预设存在 `%LOCALAPPDATA%\Blurred_BGM\presets.json`，更换软件目录也能继续用。源码运行时，预设仍保存在项目目录。

## 从源码运行

先从 [Python 官网](https://www.python.org/downloads/windows/) 安装 64 位 Windows 版 Python（建议 3.14）。从 GitHub 仓库点 **Code → Download ZIP** 并解压；已有项目文件就跳过。打开能看到 `player.py` 的文件夹，在资源管理器地址栏输入 `powershell` 并回车，依次运行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe player.py
```

如果提示找不到 `python`，但 `py --version` 有结果，把第一条换成 `py -m venv .venv`。以后直接运行最后一条即可，不用激活环境。

## 改完代码怎么重新打包

在 Windows x64 上按上面的方式创建 `.venv`，然后在项目目录运行：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe build_windows.py
```

脚本用 PyInstaller 打包，检查生成的程序能加载窗口、音频设备接口和 FFmpeg，再生成 `dist/<打包时间>/Blurred_BGM-Windows-x64.zip`。修改代码后重跑第二条就会生成新目录；旧包不会被覆盖。发给别人前，最好把新 ZIP 解压到别处，双击 EXE，分别试播一首本地歌和一段 MP4。

如果你已有能跑项目的 Python 环境，可以用那个环境的 Python 来执行这两条命令。`build/` 和 `dist/` 都不会提交到 Git。
