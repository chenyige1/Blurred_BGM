import json
import os
import sys
from dataclasses import asdict, fields
from pathlib import Path

from audio import Mix

if getattr(sys, 'frozen', False):
    appdata = Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData' / 'Local')
    PRESET_PATH = appdata / 'Blurred_BGM' / 'presets.json'
else:
    PRESET_PATH = Path(__file__).with_name('presets.json')


def read_presets(path=PRESET_PATH):
    try:
        records = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}
    if not isinstance(records, dict):
        raise ValueError('预设文件的格式不正确。')
    presets = {}
    for name, values in records.items():
        if not name.strip() or not isinstance(values, dict):
            continue
        clean = {}
        for field in fields(Mix):
            key = field.name
            value = values.get(key, 0)
            lower = -1 if key == 'balance' else 0
            if type(value) not in (int, float) or not lower <= value <= 1:
                break
            clean[key] = value
        else:
            presets[name] = Mix(**clean)
    return presets


def write_presets(presets, path=PRESET_PATH):
    records = {name: asdict(mix) for name, mix in presets.items()}
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(records, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(path)
