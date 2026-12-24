#!/usr/bin/env python3
"""Build an offline OpenLP Bible (.sqlite) from a funbible JSON text.

    python3 scripts/openlp/build_bible.py BIBLE.json TEMPLATE.sqlite OUT.sqlite NAME [COPYRIGHT]

BIBLE.json: funbible's format, a list of 66 books {"abbrev", "book", "chapters": [[verse, ...], ...]} in the
standard order (e.g. ~/project/funbible/resources/bg_bbd.json, corrected in funbible commit a04cc51).
TEMPLATE.sqlite: any OpenLP Bible; only its table layout is copied (e.g. the church's 1940.sqlite).
Line breaks inside a verse (poetry) become spaces, as in the church's other Bibles.
"""
import json, os, re, sqlite3, sys


def main():
    src, template, out, name = sys.argv[1:5]
    copyright = sys.argv[5] if len(sys.argv) > 5 else ''
    if os.path.exists(out):
        raise SystemExit(f'{out} exists')
    bible = json.load(open(src, encoding='utf-8'))
    assert len(bible) == 66
    schema = [sql for (sql,) in sqlite3.connect(template).execute(
        "select sql from sqlite_master where sql is not null and name not like 'sqlite_%' order by type desc")]
    db = sqlite3.connect(out)
    for sql in schema:
        db.execute(sql)
    meta = {'version': '2', 'language_id': '19', 'name': name, 'copyright': copyright,
            'permissions': '', 'full_license': '', 'book_name_language': 'None'}
    db.executemany('insert into metadata values (?,?)', meta.items())
    n = 0
    for ref, book in enumerate(bible, 1):
        db.execute('insert into book values (?,?,?,?)', (ref, ref, 1 if ref <= 39 else 2, book['book']))
        for ch, verses in enumerate(book['chapters'], 1):
            for v, text in enumerate(verses, 1):
                text = re.sub(r'\s+', ' ', text).strip()
                assert text, (book['abbrev'], ch, v)
                n += 1
                db.execute('insert into verse values (?,?,?,?,?)', (n, ref, ch, v, text))
    db.commit()
    assert db.execute('pragma integrity_check').fetchone()[0] == 'ok'
    db.execute('vacuum')
    db.close()
    print(f'{out}: 66 books, {n} verses')


if __name__ == '__main__':
    main()
