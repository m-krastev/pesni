#!/usr/bin/env python3
"""Fix the church's two OpenLP Bibles (copies only; the input files are never written).

    python3 scripts/openlp/fix_bibles.py BPB.sqlite 1940.sqlite ZEC_JSON_DIR CHECK.sqlite OUT_DIR

BPB.sqlite, 1940.sqlite: the files from the church PC (data/bibles). ZEC_JSON_DIR: Захария 1-14 in the 1940 text,
one JSON per chapter from https://biblia.propovedi.org/bg_1940/38/N. CHECK.sqlite: a complete Bible of the same
translation as BPB (РИ ББД), used only to check the Psalm 116 numbering.

Both Bibles: Римляни, Евреи and Яков get their right book numbers (45, 58, 59; they had each other's), so a
reference like "Римляни 8" opens Romans.
BPB (a BibleGateway web Bible): verses stored twice are kept once, and Psalm 116:10, 11, 14-19, stored as
"(1)" ... "(10)", get their numbers.
1940: Захария 4-14 (missing) are added; chapters 1-3 must match the JSON (footnotes in {...} aside).
"""
import difflib, json, os, re, shutil, sqlite3, sys

REFS = {'Римляни': 45, 'Евреи': 58, 'Яков': 59}
PS116 = {'(1)': 10, '(2)': 11, '(5)': 14, '(6)': 15, '(7)': 16, '(8)': 17, '(9)': 18, '(10)': 19}


def letters(t):
    return re.sub(r'[^А-Яа-яЁёЍѝ]', '', re.sub(r'\{[^}]*\}|\(По слав\.[^)]*\)', '', t)).lower()


def fix_refs(c):
    for name, ref in REFS.items():
        n = c.execute('update book set book_reference_id=? where name=?', (ref, name)).rowcount
        assert n == 1, name


def fix_bpb(path, check):
    c = sqlite3.connect(path)
    ref = sqlite3.connect(check)
    ps = c.execute('select id from book where book_reference_id=19').fetchone()[0]
    want = {v: t for v, t in ref.execute('select verse,text from verse join book b on b.id=book_id '
                                         'where b.book_reference_id=19 and chapter=116')}
    for old, new in PS116.items():
        (vid, text), = c.execute('select id,text from verse where book_id=? and chapter=116 and verse=?', (ps, old))
        r = difflib.SequenceMatcher(None, letters(text), letters(want[new])).ratio()
        assert r > 0.9, (old, new, r, text, want[new])
        c.execute('update verse set verse=? where id=?', (new, vid))
    dups = c.execute('select count(*) from verse where id not in (select min(id) from verse group by book_id,chapter,verse)').fetchone()[0]
    differ = c.execute('select count(*) from (select 1 from verse group by book_id,chapter,verse having count(distinct text)>1)').fetchone()[0]
    assert differ == 0, f'{differ} verses stored twice with different text'
    c.execute('delete from verse where id not in (select min(id) from verse group by book_id,chapter,verse)')
    fix_refs(c)
    c.commit()
    c.execute('vacuum')
    c.close()
    return dups


def fix_1940(path, zec_dir):
    c = sqlite3.connect(path)
    zec = c.execute('select id from book where book_reference_id=38').fetchone()[0]
    have = {(ch, v): t for ch, v, t in c.execute('select chapter,verse,text from verse where book_id=?', (zec,))}
    assert {k[0] for k in have} == {1, 2, 3}, sorted({k[0] for k in have})
    added = 0
    for ch in range(1, 15):
        d = json.load(open(os.path.join(zec_dir, f'{ch}.json'), encoding='utf-8'))
        assert d['book']['number'] == 38 and d['version'] == 'bg_1940'
        for v in d['verses']:
            assert v['chapter'] == ch
            if ch <= 3:
                assert letters(have[(ch, v['verse'])]) == letters(v['text']), (ch, v['verse'])
                continue
            c.execute('insert into verse (book_id,chapter,verse,text) values (?,?,?,?)',
                      (zec, ch, v['verse'], re.sub(r'\s+', ' ', v['text']).strip()))
            added += 1
    fix_refs(c)
    c.commit()
    c.execute('vacuum')
    c.close()
    return added


def verify(path):
    c = sqlite3.connect(path)
    assert c.execute('pragma integrity_check').fetchone()[0] == 'ok'
    books = dict(c.execute('select name,book_reference_id from book'))
    assert all(books[n] == r for n, r in REFS.items())
    assert len(set(books.values())) == 66
    assert c.execute('select count(*) from (select 1 from verse group by book_id,chapter,verse having count(*)>1)').fetchone()[0] == 0
    assert c.execute("select count(*) from verse where typeof(verse)!='integer'").fetchone()[0] == 0
    return c.execute('select count(*) from verse').fetchone()[0]


def main():
    bpb, b1940, zec_dir, check, out = sys.argv[1:6]
    os.makedirs(out, exist_ok=True)
    ob, o40 = os.path.join(out, os.path.basename(bpb)), os.path.join(out, os.path.basename(b1940))
    for src, dst in ((bpb, ob), (b1940, o40)):
        assert os.path.abspath(src) != os.path.abspath(dst)
        shutil.copyfile(src, dst)
    dups = fix_bpb(ob, check)
    added = fix_1940(o40, zec_dir)
    print(f'BPB: {dups} duplicate verses removed, Psalm 116 renumbered, {verify(ob)} verses')
    print(f'1940: Захария 4-14 added ({added} verses), {verify(o40)} verses')


if __name__ == '__main__':
    main()
