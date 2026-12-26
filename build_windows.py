import os
import platform
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path


def main():
    if sys.platform != 'win32' or platform.machine().upper() not in {'AMD64', 'X86_64'} or sys.maxsize <= 2**32:
        raise SystemExit('请使用 Windows x64 和 64 位 Python 打包。')
    root = Path(__file__).resolve().parent
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    out = root / 'dist' / stamp
    out.mkdir(parents=True)
    name = 'Blurred_BGM'
    subprocess.run([
        sys.executable, '-m', 'PyInstaller', '--onedir', '--windowed', '--name', name,
        '--distpath', str(out), '--workpath', str(root / 'build' / stamp),
        '--specpath', str(root / 'build' / stamp), '--paths', str(root),
        '--collect-data', 'imageio_ffmpeg', '--collect-data', '_sounddevice_data',
        str(root / 'player.py'),
    ], cwd=root, check=True)
    # 从另一个工作目录启动，确认运行时资源不依赖源码目录。
    env = os.environ.copy()
    system_root = Path(env.get('SystemRoot', r'C:\Windows'))
    env['PATH'] = os.pathsep.join(str(path) for path in (system_root / 'System32', system_root))
    for key in ('PYTHONHOME', 'PYTHONPATH', 'TCL_LIBRARY', 'TK_LIBRARY', 'IMAGEIO_FFMPEG_EXE'):
        env.pop(key, None)
    subprocess.run([str(out / name / f'{name}.exe'), '--smoke-test'],
                   cwd=out, env=env, check=True, timeout=30)
    archive = shutil.make_archive(str(out / f'{name}-Windows-x64'), 'zip', out, name)
    print(f'打包完成：{archive}')


if __name__ == '__main__':
    main()
