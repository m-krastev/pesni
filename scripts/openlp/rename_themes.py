#!/usr/bin/env python3
"""Copy OpenLP's themes folder with some themes renamed.

    python3 scripts/openlp/rename_themes.py IN_THEMES OUT_THEMES OLD=NEW [OLD=NEW ...]

IN_THEMES is never written. In OUT_THEMES each OLD theme is NEW: its folder, NEW/NEW.json (theme_name and the
background's path inside it), the preview NEW.png and thumbnails/NEW.png. Every other file is copied as it is.
Give update_db.py the same OLD=NEW pairs as --rename-theme so the songs follow.
"""
import json, os, shutil, sys


def rename_paths(value, old, new):
    """OpenLP stores the background as {"parts": [theme, file], "json_meta": {"class": "Path"}}."""
    if isinstance(value, dict):
        if value.get('json_meta', {}).get('class') == 'Path' and value.get('parts', [None])[0] == old:
            value['parts'][0] = new
        for v in value.values():
            rename_paths(v, old, new)
    return value


def main():
    if len(sys.argv) < 4:
        sys.exit(__doc__)
    src, dst, pairs = sys.argv[1], sys.argv[2], dict(p.split('=', 1) for p in sys.argv[3:])
    if os.path.exists(dst):
        sys.exit(f'{dst} exists')
    for old, new in pairs.items():
        if not os.path.isfile(os.path.join(src, old, old + '.json')):
            sys.exit(f'no theme "{old}" in {src}')
        if os.path.exists(os.path.join(src, new)) or list(pairs.values()).count(new) > 1:
            sys.exit(f'theme "{new}" already exists')
    shutil.copytree(src, dst)
    for old, new in pairs.items():
        os.rename(os.path.join(dst, old), os.path.join(dst, new))
        os.rename(os.path.join(dst, new, old + '.json'), os.path.join(dst, new, new + '.json'))
        for png in (os.path.join(dst, '{}.png'), os.path.join(dst, 'thumbnails', '{}.png')):
            if os.path.exists(png.format(old)):
                os.rename(png.format(old), png.format(new))
        path = os.path.join(dst, new, new + '.json')
        with open(path, encoding='utf-8') as f:
            theme = json.load(f)
        theme['theme_name'] = new
        rename_paths(theme, old, new)
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(theme, f, ensure_ascii=False)
        # Check: the background the theme points at is there.
        for key in ('background_filename', 'background_source'):
            parts = (theme.get(key) or {}).get('parts')
            if parts and not os.path.isfile(os.path.join(dst, *parts)):
                sys.exit(f'{new}: {key} {parts} missing')
        print(f'{old} -> {new}')


if __name__ == '__main__':
    main()
