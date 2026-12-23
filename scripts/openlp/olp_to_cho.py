#!/usr/bin/env python3
"""Print one OpenLP song as a ChordPro draft for songs/NNN-slug.cho.

    python3 scripts/openlp/olp_to_cho.py SONG_ID [--title "TITLE"] [--keep-title-slide]

Reads songs.sqlite from OpenLP's data folder (or --db). Sections follow OpenLP's verse
types (v Куплет, c Припев, b Мост, p Предприпев, i Интро, e Край, o Друго); the verse
order becomes {chorus: ...} repeats; [--}{--] optional splits become stanza breaks.
A one-line intro that only repeats the title (OpenLP's title slide) is left out.
Review the draft by hand: the site has no chords for it until a chord source is found.
"""
import argparse, os, re, sqlite3, xml.etree.ElementTree as ET

DEFAULT_DB = os.path.expanduser('~/Library/Application Support/openlp/Data/songs/songs.sqlite')
NAMES = {'v': 'Куплет', 'c': 'Припев', 'b': 'Мост', 'p': 'Предприпев', 'i': 'Интро', 'e': 'Край', 'o': 'Друго'}
KIND = {'c': 'chorus', 'b': 'bridge'}


def clean(text):
    text = text.replace('‍', '').replace('​', '').replace('\r', '')
    text = re.sub(r'\[--\}\{--\]|\[---\]', '\n\n', text)
    text = re.sub(r'\{/?[a-z]+\}', '', text)            # OpenLP formatting tags
    lines = [l.rstrip() for l in text.split('\n')]
    out = []
    for l in lines:
        if l == '' and (not out or out[-1] == ''):
            continue
        out.append(l)
    while out and out[-1] == '':
        out.pop()
    return out


def label(vtype, num, counts):
    name = NAMES.get(vtype, 'Друго')
    if vtype == 'v' or counts[vtype] > 1:
        return f'{name} {num}'
    return name


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('song_id', type=int)
    ap.add_argument('--db', default=DEFAULT_DB)
    ap.add_argument('--title')
    ap.add_argument('--keep-title-slide', action='store_true')
    a = ap.parse_args()
    con = sqlite3.connect(a.db)
    title, alt, lyrics, order = con.execute(
        'select title, alternate_title, lyrics, verse_order from songs where id=?', (a.song_id,)).fetchone()
    root = ET.fromstring(lyrics.encode())
    verses = [(v.get('type', 'v').lower()[:1], v.get('label', '1'), v.text or '') for v in root.iter('verse')]
    # Two verses with the same label (OpenLP shows both, one slide each) become one section with a stanza break.
    byid = {}
    for t, n, txt in verses:
        vid = f'{t}{n}'
        byid[vid] = (t, n, byid[vid][2] + '\n\n' + txt) if vid in byid else (t, n, txt)
    counts = {}
    for t, _, _ in byid.values():
        counts[t] = counts.get(t, 0) + 1
    seq = (order or '').split() or list(byid)
    title = a.title or title
    print(f'# Текст: OpenLP (песен {a.song_id}, "{title}"); акорди няма')
    print(f'{{title: {title}}}')
    if alt and alt.strip().upper() != title.strip().upper():
        print(f'# Алтернативно заглавие в OpenLP: {alt}')
    seen = set()
    for vid in seq:
        if vid not in byid:
            continue
        t, n, txt = byid[vid]
        lines = clean(txt)
        if t == 'i' and not a.keep_title_slide and len(lines) == 1 and \
                re.sub(r'\W', '', lines[0].upper()) == re.sub(r'\W', '', title.upper()):
            continue
        name = label(t, n, counts)
        kind = KIND.get(t, 'verse')
        print()
        if vid in seen:
            print(f'{{chorus: {name}}}' if kind == 'chorus' else f'# повтаря се: {name}')
            continue
        seen.add(vid)
        if lines:
            lines[0] = re.sub(r'^\d+\.\s*', '', lines[0])  # "1. " verse numbers
        print(f'{{start_of_{kind}: {name}}}')
        print('\n'.join(lines))
        print(f'{{end_of_{kind}}}')


if __name__ == '__main__':
    main()
