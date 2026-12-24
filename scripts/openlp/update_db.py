#!/usr/bin/env python3
"""Update a copy of OpenLP's songs.sqlite from the site, without touching anything else.

    node scripts/openlp/dump_site.mjs > site.json
    python3 scripts/openlp/update_db.py IN.sqlite OUT.sqlite --site site.json --report REPORT.md \
        [--import SONG.xml ...] [--entry SONG_ID=N ...] [--hymn SONG_ID=N ...] [--retitle SONG_ID=TITLE ...]
        [--remove SONG_ID ...] [--english] [--themes DIR] [--rename-theme OLD=NEW ...] [--theme SONG_ID=THEME ...]
        [--prepositions] [--no-chords] [--no-songbook] [--no-rename]

IN is never written. OUT is a copy of IN with:

  chords     Chords from the site (Песни, Рождество, Песнарка; not Нови) put into OpenLP's own text, before the
             same letter as on the site. A verse gets chords only if its letters (case, punctuation, digits and line
             breaks aside) appear in the matched site song exactly; otherwise if they differ by a few letters (fuzzy_chords);
             otherwise if 3/4 of its words match a stretch of the site song, word by word (word_chords: В/ВЪВ, МОЯ/МОЯТ,
             a changed word; guesses are in the report); otherwise single lines of 12+ letters whose
             every occurrence there has the same chords. Everything else is listed in the report. Songs that already have chords are
             left alone. Only "[X]" is ever inserted: with the chords taken out, every verse is the original.
  import     New songs from OpenLyrics files (scripts/openlp/export_song.mjs), skipped if the title exists.
  songbook   A "Песни" songbook entry with the song's Песни number, for songs matched to a Песни song.
  rename     Песнарка songs titled by name get their 3-digit number as title, the old title as alternate title.
  Песнарка   A "Песнарка" songbook entry for songs titled by their hymn number whose text is that hymn (and --hymn).
  english    (--english) Bulgarian/English songs ("en_..." or "..._en"): titled "en_" + the title of the Bulgarian
             song with the same Песни number, English lines in yellow ({y}...{/y}), and an "Английски текст"
             songbook entry with the Песни number; songs without English lose that songbook.
  prepositions (--prepositions) Песни 1-240: OpenLP's В/С become ВЪВ/СЪС where the site (the handwritten sheets,
             what is sung) has the long form, and the other way round; done before the chords. Only these words change.
  themes     --rename-theme OLD=NEW: songs with theme OLD get NEW (rename the folder with rename_themes.py and give
             that folder as --themes); --theme SONG_ID=THEME: this song gets THEME. Both must be in --themes.

Every change is checked (see verify()) before OUT is kept, and listed in REPORT.
"""
import argparse, datetime, difflib, json, os, random, re, shutil, sqlite3, sys
import xml.etree.ElementTree as ET
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import olpdb  # noqa: E402

LOOKALIKE = str.maketrans('ABCEHKMOPTXYЁЍ', 'АВСЕНКМОРТХУЕИ')
TOKEN = re.compile(r'\[---\]|\[--\}\{--\]|\{/?[a-z]+\}|\[(?!-)[^\]\n]*\]')
SOURCE_BOOKS = ('pesni', 'rozhdestvo', 'pesnarka', 'extra')  # 'extra': .cho files given to dump_site.mjs
MIN_VERSE, MIN_LINE = 8, 12


def norm(ch):
    """A letter as compared between OpenLP and the site: upper case, Latin look-alikes as Cyrillic. Digits do not
    count (OpenLP verses often start with "2.", and "/4" repeat marks are not always on both sides)."""
    u = ch.upper().translate(LOOKALIKE)
    return u if u.isalpha() else None


def words(text):
    return re.sub(r'[^0-9A-ZА-Я]+', ' ', text.upper().translate(LOOKALIKE)).split()


def shingles(text, n=4):
    w = words(text)
    return {' '.join(w[i:i + n]) for i in range(max(1, len(w) - n + 1))}


def sim(a, b):
    return len(a & b) / min(len(a), len(b)) if a and b else 0.0


# --- the site --------------------------------------------------------------------------------------------

class SiteSong:
    def __init__(self, d):
        self.book, self.number, self.file, self.title = d['book'], d['number'], d['file'], d['title']
        self.letters = []   # normalised letters of all lyric lines, in file order
        self.chords = []    # (kind, letter index, extra, chord): 'before' letter i (extra = non-letters before it
        #                     at a line start), or 'after' letter i (extra = the non-letters between it and the chord)
        self.words = []     # (first letter, end letter, starts a line) of every run of letters
        plain = []
        for sec in d['sections']:
            if sec.get('repeat'):
                continue
            for line in sec['lines']:
                if not isinstance(line, list):
                    continue
                text, marks = '', []
                for chord, part in line:
                    if chord:
                        marks.append((len(text), chord))
                    text += part
                if not any(norm(c) for c in text):
                    continue  # a chord-only row (intro, ||: ... :||): not for OpenLP
                plain.append(text)
                start = len(self.letters)
                before = []
                prev = False
                for c in text:
                    before.append(len(self.letters))
                    n = norm(c)
                    if n:
                        if not prev:
                            self.words.append([len(self.letters), None, len(self.letters) == start])
                        self.letters.append(n)
                        self.words[-1][1] = len(self.letters)
                    prev = bool(n)
                before.append(len(self.letters))
                for p, chord in marks:
                    li = before[p]
                    rest = text[p:]
                    if li == start:   # nothing sung before it on this line: it belongs to the next letter
                        lead = re.match(r'[^A-Za-zА-Яа-яЁёЍѝ]*', rest).group(0)
                        self.chords.append(('before', li, lead, chord))
                    elif rest and norm(rest[0]):
                        self.chords.append(('before', li, '', chord))
                    else:
                        last = max(i for i in range(p) if norm(text[i]))
                        self.chords.append(('after', li - 1, text[last + 1:p], chord))
        self.stream = ''.join(self.letters)
        self.shingles = shingles('\n'.join(plain))
        self.has_chords = bool(self.chords)


def chords_in(site, k, n):
    """The site song's chords that fall on letters k..k+n-1, with letter indexes relative to k."""
    out = []
    for kind, li, extra, chord in site.chords:
        if k <= li < k + n:
            out.append((kind, li - k, extra, chord))
    return out


def occurrences(stream, part):
    found, i = [], stream.find(part)
    while i >= 0:
        found.append(i)
        i = stream.find(part, i + 1)
    return found


# --- OpenLP verses ---------------------------------------------------------------------------------------

def letter_positions(text):
    """Positions in an OpenLP verse of its letters, skipping slide splits, formatting tags and chords."""
    pos, i = [], 0
    while i < len(text):
        m = TOKEN.match(text, i)
        if m:
            i = m.end()
            continue
        if norm(text[i]):
            pos.append(i)
        i += 1
    return pos


def place(text, pos, chords):
    """Insert [chord]s into an OpenLP text whose letters are at pos. Returns the new text."""
    inserts = {}
    order = 0
    for kind, j, extra, chord in chords:
        if kind == 'before':
            p = pos[j]
            if extra and text[max(0, p - len(extra)):p] == extra and '\n' not in extra:
                p -= len(extra)
        else:
            p = pos[j] + 1
            for c in extra:
                if p < len(text) and text[p] == c and c != '\n':
                    p += 1
                else:
                    break
        inserts.setdefault(p, []).append((order, chord))
        order += 1
    out = text
    for p in sorted(inserts, reverse=True):
        out = out[:p] + ''.join(f'[{c}]' for _, c in sorted(inserts[p])) + out[p:]
    return out


def fuzzy_chords(verse, site, min_ratio=0.9, min_run=4):
    """Chords for a verse that differs a little from the site text (a word, a few letters). Every site chord in the
    matched stretch must sit inside a run of min_run+ identical letters, or nothing is returned."""
    sm = difflib.SequenceMatcher(None, verse, site.stream, autojunk=False)
    m = sm.find_longest_match(0, len(verse), 0, len(site.stream))
    if m.size < min_run:
        return None
    lo = max(0, m.b - m.a - len(verse) // 5)
    window = site.stream[lo:m.b - m.a + len(verse) + len(verse) // 5]
    sm = difflib.SequenceMatcher(None, verse, window, autojunk=False)
    blocks = [b for b in sm.get_matching_blocks() if b.size]
    if not blocks or sm.ratio() < min_ratio:
        return None
    first, last = lo + blocks[0].b, lo + blocks[-1].b + blocks[-1].size - 1
    to_verse = {}
    for b in blocks:
        if b.size >= min_run:
            for i in range(b.size):
                to_verse[lo + b.b + i] = b.a + i
    out = []
    for kind, li, extra, chord in site.chords:
        if first <= li <= last:
            if li not in to_verse:
                return None
            out.append((kind, to_verse[li], extra, chord))
    return out or None


def verse_words(text, pos):
    """(first letter, end letter) of every word of an OpenLP verse, in letter indexes (see letter_positions)."""
    out = []
    for j, p in enumerate(pos):
        if j and not TOKEN.sub('', text[pos[j - 1] + 1:p]):
            out[-1][1] = j + 1
        else:
            out.append([j, j + 1])
    return out


def align_words(verse, vwords, site, min_ratio=0.75):
    """The stretch of the site song whose words face an OpenLP verse's: 3/4 of the verse's words must match, 3/5 in runs
    of 2+. Returns (V, W, st, ops, a_lo, a_hi, ratio): the verse's and the site's words, the site word the window starts
    at, difflib opcodes (site window -> verse), and the window words that face the verse; or None."""
    V = [verse[s:e] for s, e in vwords]
    W = [site.stream[s:e] for s, e, _ in site.words]
    if len(V) < 3:
        return None
    best = None
    for st, (_, _, line_start) in enumerate(site.words):
        if not line_start:
            continue
        win = W[st:st + int(len(V) * 1.4) + 3]
        sm = difflib.SequenceMatcher(None, win, V, autojunk=False)
        mb = sm.get_matching_blocks()
        same, runs = sum(b.size for b in mb), sum(b.size for b in mb if b.size >= 2)
        if same >= min_ratio * len(V) and runs >= 0.6 * len(V) and (best is None or (same, sm.ratio()) > best[:2]):
            best = (same, sm.ratio(), st, sm)
    if best is None:
        return None
    _, ratio, st, sm = best
    ops = sm.get_opcodes()
    blocks = [b for b in sm.get_matching_blocks() if b.size]
    a_lo, a_hi = blocks[0].a, blocks[-1].a + blocks[-1].size   # site words that face the verse

    def alike(a1, a2, b1, b2):
        x, y = ''.join(W[st + a1:st + a2]), ''.join(V[b1:b2])
        return difflib.SequenceMatcher(None, x, y, autojunk=False).ratio() >= 0.6

    # A changed first or last word of the verse (ДЕНЯ → ДЕНЯТ) faces as many site words as it has, if they look alike.
    for n, (op, a1, a2, b1, b2) in enumerate(ops):
        k = b2 - b1
        if op == 'replace' and a1 == a_hi and b2 == len(V) and alike(a1, a1 + k, b1, b2):
            ops[n], a_hi = (op, a1, a1 + k, b1, b2), a1 + k
        elif op == 'replace' and a2 == a_lo and b1 == 0 and a2 - k >= 0 and alike(a2 - k, a2, b1, b2):
            ops[n], a_lo = (op, a2 - k, a2, b1, b2), a2 - k
    return V, W, st, ops, a_lo, a_hi, ratio


def word_chords(verse, vwords, site, min_ratio=0.75):
    """Chords for a verse whose words differ from the site's in places (В/ВЪВ, МОЯ/МОЯТ, a changed word): the words
    are aligned (3/4 of the verse's words must match the site's, 3/5 in runs of 2+), a chord on an equal word keeps its
    letter, a chord on a changed word goes to the same letter if the two words share it, else, when as many words
    were replaced as took their place, to the start of the word in its place (a chord inside it: the same letter or
    its last; listed as a guess). If a chord has no place (the site has words OpenLP has not, or a line written once
    with "/2"), nothing is returned. Returns (chords, ratio, notes) or None."""
    found = align_words(verse, vwords, site, min_ratio)
    if found is None:
        return None
    V, W, st, ops, a_lo, a_hi, ratio = found
    word_of = {}
    for wi in range(a_lo, a_hi):
        s, e, _ = site.words[st + wi]
        for li in range(s, e):
            word_of[li] = wi
    out = []
    notes = ['site → OpenLP: ' + ' / '.join(
        f'{" ".join(W[st + a1:st + a2]) or "-"} → {" ".join(V[b1:b2]) or "-"}' for op, a1, a2, b1, b2 in ops
        if (op == 'insert' and a_lo <= a1 <= a_hi) or (op != 'equal' and a1 < a_hi and a2 > a_lo))]
    for kind, li, extra, chord in site.chords:
        wi = word_of.get(li)
        if wi is None:
            continue
        op, a1, a2, b1, b2 = next(o for o in ops if o[1] <= wi < o[2])
        s0 = site.words[st + wi][0]
        if op == 'equal':
            out.append((kind, vwords[b1 + wi - a1][0] + li - s0, extra, chord))
            continue
        said = ' '.join(W[st + a1:st + a2]) + ' → ' + (' '.join(V[b1:b2]) or '(nothing)')
        if op == 'delete':
            return None
        # replace: align the letters of the two stretches.
        sl = [i for w in range(a1, a2) for i in range(*site.words[st + w][:2])]
        vl = [j for w in range(b1, b2) for j in range(*vwords[w])]
        lsm = difflib.SequenceMatcher(None, [site.stream[i] for i in sl], [verse[j] for j in vl], autojunk=False)
        to_v = {sl[b.a + k]: vl[b.b + k] for b in lsm.get_matching_blocks() for k in range(b.size)}
        if li == s0 and a2 - a1 == b2 - b1:
            j = vwords[b1 + wi - a1][0]   # a chord at the start of a word: the start of the word in its place
        elif li in to_v:
            j = to_v[li]
        elif a2 - a1 == b2 - b1:
            vs, ve = vwords[b1 + wi - a1]
            j = min(vs + li - s0, ve - 1)
            notes.append(f'[{chord}] placed by guess: {said}')
        else:
            return None
        out.append((kind, j, extra, chord))
    return (out, ratio, notes) if out else None


PREPOSITIONS = {('ВЪВ', 'В'), ('В', 'ВЪВ'), ('СЪС', 'С'), ('С', 'СЪС')}


def prepositions(text, site):
    """OpenLP's В/С made ВЪВ/СЪС where the site song (the handwritten sheets) has the long form, and the other way
    round: what is sung. Returns (new_text, [(old, new, next word)]) or (text, [])."""
    pos = letter_positions(text)
    verse = ''.join(norm(text[p]) for p in pos)
    vwords = verse_words(text, pos)
    found = align_words(verse, vwords, site)
    if found is None:
        return line_prepositions(text, pos, verse, vwords, site)
    V, W, st, ops, a_lo, a_hi, _ = found
    edits = []
    for op, a1, a2, b1, b2 in ops:
        if op != 'replace' or a2 - a1 != 1 or b2 - b1 != 1 or a1 < a_lo or a2 > a_hi:
            continue  # only where the preposition is the one word that differs (not ДАЛЕЧЕ В / ДАЛЕЧ ВЪВ)
        for k in range(1):
            sw, vw = W[st + a1 + k], V[b1 + k]
            if (sw, vw) not in PREPOSITIONS:
                continue
            s, e = vwords[b1 + k]
            p0, p1 = pos[s], pos[e - 1] + 1
            old = text[p0:p1]
            if any(c in old for c in '[]{}'):
                continue
            new = case_like(text, p0, p1, sw)
            nxt = V[b1 + k + 1] if b1 + k + 1 < len(V) else ''
            edits.append((p0, p1, new, old, nxt))
    return apply_edits(text, edits)


def apply_edits(text, edits):
    out = text
    for p0, p1, new, _, _ in sorted(edits, reverse=True):
        out = out[:p0] + new + out[p1:]
    return out, [(old, new, nxt) for _, _, new, old, nxt in edits]


def case_like(text, p0, p1, sw):
    old = text[p0:p1]
    ls, le = text.rfind('\n', 0, p0) + 1, text.find('\n', p1)
    line = text[ls:p0] + text[p1:le if le >= 0 else len(text)]
    if not any(c.islower() for c in TOKEN.sub('', line)) and (line.strip() or old.isupper()):
        return sw   # a line in capitals
    return sw.lower() if old.islower() else sw[0] + sw[1:].lower()


def line_prepositions(text, pos, verse, vwords, site):
    """For a verse that does not match the site as a whole: each line of 3+ words that is, word for word, a stretch
    of the site song except for В/ВЪВ or С/СЪС (the same wherever it occurs there)."""
    W = [site.stream[s:e] for s, e, _ in site.words]
    V = [verse[s:e] for s, e in vwords]
    line_of = [text.count('\n', 0, pos[s]) for s, _ in vwords]
    edits = []
    for ln in sorted(set(line_of)):
        idx = [i for i, l in enumerate(line_of) if l == ln]
        if len(idx) < 3:
            continue
        lw = [V[i] for i in idx]
        hits = set()
        for i in range(len(W) - len(lw) + 1):
            diff = [k for k in range(len(lw)) if W[i + k] != lw[k]]
            if diff and all((W[i + k], lw[k]) in PREPOSITIONS for k in diff):
                hits.add(tuple((k, W[i + k]) for k in diff))
        if len(hits) != 1:
            continue
        for k, sw in hits.pop():
            s, e = vwords[idx[k]]
            p0, p1 = pos[s], pos[e - 1] + 1
            if any(c in text[p0:p1] for c in '[]{}'):
                continue
            nxt = V[idx[k] + 1] if idx[k] + 1 < len(V) else ''
            edits.append((p0, p1, case_like(text, p0, p1, sw), text[p0:p1], nxt))
    return apply_edits(text, edits)


def chord_verse(text, candidates, title_keys):
    """Chords for one OpenLP verse from the candidate site songs. Returns (new_text, how, site) or (None, reason, None)."""
    pos = letter_positions(text)
    verse = ''.join(norm(text[p]) for p in pos)
    lines = [l for l in re.split(r'\n|\[---\]|\[--\}\{--\]', TOKEN.sub(lambda m: m.group(0) if m.group(0).startswith('[--') else '', text)) if l.strip()]
    if len(lines) == 1 and ''.join(filter(None, map(norm, lines[0]))) in title_keys:
        return None, 'title slide', None
    if len(verse) < MIN_VERSE:
        return None, 'too short', None
    for site in candidates:
        hits = occurrences(site.stream, verse)
        if hits:
            best = max(hits, key=lambda k: len(chords_in(site, k, len(verse))))
            chords = chords_in(site, best, len(verse))
            if not chords:
                return None, f'no chords on the site for this text ({site.file})', site
            return place(text, pos, chords), 'verse', site
    # Nearly the same text (a word or a few letters differ).
    for site in candidates:
        chords = fuzzy_chords(verse, site)
        if chords:
            return place(text, pos, chords), 'fuzzy', site
    # Word by word (some words differ).
    vwords = verse_words(text, pos)
    found = [(r, site) for site in candidates for r in [word_chords(verse, vwords, site)] if r]
    if found:
        (chords, ratio, notes), site = max(found, key=lambda x: (x[0][1], len(x[0][0])))
        return place(text, pos, chords), ('words', notes), site
    # Line by line: lines whose every occurrence in a candidate has the same chords.
    new_chords, used, line_start = [], None, 0
    raw_lines = text.split('\n')
    offset = 0
    for raw in raw_lines:
        lp = [p - offset for p in pos if offset <= p < offset + len(raw)]
        idx0 = sum(1 for p in pos if p < offset)
        letters = ''.join(norm(raw[p]) for p in lp)
        if len(letters) >= MIN_LINE:
            for site in candidates:
                placements = {tuple(chords_in(site, k, len(letters))) for k in occurrences(site.stream, letters)}
                placements.discard(())
                if len(placements) == 1:  # every occurrence on the site has the same chords
                    for kind, j, extra, chord in placements.pop():
                        new_chords.append((kind, idx0 + j, extra, chord))
                    used = used or site
                    break
        offset += len(raw) + 1
    if new_chords:
        return place(text, pos, new_chords), 'lines', used
    return None, 'not found on the site' if candidates else 'no matching site song', None


# --- the database ----------------------------------------------------------------------------------------

def now():
    return datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def openlyrics_to_openlp(path):
    """(title, alternate, verse_order, verses, songbooks) from an OpenLyrics file written by export_song.mjs."""
    ns = '{http://openlyrics.info/namespace/2009/song}'
    root = ET.parse(path).getroot()
    titles = root.findall(f'{ns}properties/{ns}titles/{ns}title')
    title = titles[0].text
    alternate = next((t.text for t in titles[1:]), '') or ''
    order = (root.findtext(f'{ns}properties/{ns}verseOrder') or '').split()
    verses = []
    for v in root.iter(f'{ns}verse'):
        m = re.match(r'([a-z])(\d+)', v.get('name'))
        blocks = []
        for lines in v.findall(f'{ns}lines'):
            text = lines.text or ''
            for el in lines:
                if el.tag == f'{ns}chord':
                    text += f'[{el.get("name")}]'
                elif el.tag == f'{ns}br':
                    text += '\n'
                text += el.tail or ''
            blocks.append(text)
        verses.append((m.group(1), m.group(2), '\n[---]\n'.join(blocks)))
    books = [(b.get('name'), b.get('entry') or '') for b in root.findall(f'{ns}properties/{ns}songbooks/{ns}songbook')]
    return title, alternate, ' '.join(order), verses, books


LATIN_WORD = re.compile(r'[A-Za-z]{2,}')
CYRILLIC = re.compile(r'[А-Яа-яЁёЍѝ]')


def yellow(text):
    """Put {y}...{/y} around every run of English lines (Latin letters, no Cyrillic) not already in {y}."""
    out, run, inside = [], [], False

    def flush():
        if run:
            out.extend(['{y}' + run[0]] + run[1:-1] + [run[-1] + '{/y}'] if len(run) > 1 else ['{y}' + run[0] + '{/y}'])
            run.clear()
    for line in text.split('\n'):
        plain = olpdb.TAG.sub('', olpdb.strip_chords(line))
        tags = re.findall(r'\{(/?)y\}', line)
        if not inside and not tags and LATIN_WORD.search(plain) and not CYRILLIC.search(plain):
            run.append(line)
            continue
        flush()
        out.append(line)
        for t in tags:
            inside = t == ''
    flush()
    return '\n'.join(out)


def english_songs(con, report):
    pesni, en_book = songbook_id(con, 'Песни'), songbook_id(con, 'Английски текст')
    rows = {r['id']: r for r in con.execute('select id, title, alternate_title, lyrics from songs')}
    entry = dict(con.execute('select song_id, entry from songs_songbooks where songbook_id=?', (pesni,)).fetchall())
    bilingual = [sid for sid, r in rows.items() if re.match(r'en[_-]', r['title']) or r['title'].endswith('_en')]
    bulgarian = {}
    for sid, r in rows.items():
        if sid not in bilingual and sid in entry and re.match(r'\d+-[a-z]', r['title']):
            assert entry[sid] not in bulgarian, (entry[sid], r['title'], bulgarian.get(entry[sid]))
            bulgarian[entry[sid]] = r['title']
    for sid in sorted(bilingual, key=lambda x: rows[x]['title']):
        r = rows[sid]
        n = entry.get(sid)
        if n is None or n not in bulgarian:
            report['notes'].append(f'{sid} "{r["title"]}": no Песни number or no Bulgarian song for it; left alone')
            continue
        title = 'en_' + bulgarian[n]
        if title != r['title']:
            con.execute('update songs set title=?, search_title=?, last_modified=? where id=?',
                        (title, olpdb.search_title(title, r['alternate_title']), now(), sid))
            report['retitled'].append(f'{sid} "{r["title"]}" -> "{title}"')
        verses = olpdb.parse_lyrics(r['lyrics'])
        new = [(t, l, yellow(x)) for t, l, x in verses]
        if new != verses:
            con.execute('update songs set lyrics=?, last_modified=? where id=?', (olpdb.build_lyrics(new), now(), sid))
            lines = sum(x.count('{y}') for _, _, x in new) - sum(x.count('{y}') for _, _, x in verses)
            report['yellow'].append(f'{sid} "{title}": {lines} runs of English lines put in yellow')
        old = con.execute('select entry from songs_songbooks where songbook_id=? and song_id=?', (en_book, sid)).fetchone()
        if old is None:
            con.execute('insert into songs_songbooks (songbook_id, song_id, entry) values (?, ?, ?)', (en_book, sid, n))
        elif old['entry'] != n:
            con.execute('update songs_songbooks set entry=? where songbook_id=? and song_id=?', (n, en_book, sid))
        if old is None or old['entry'] != n:
            report['english'].append(f'{sid} "{title}" -> Английски текст {n}')
    for (sid,) in con.execute('select song_id from songs_songbooks where songbook_id=?', (en_book,)).fetchall():
        if sid not in bilingual:
            con.execute('delete from songs_songbooks where songbook_id=? and song_id=?', (en_book, sid))
            report['english'].append(f'{sid} "{rows[sid]["title"]}": no English text, taken out of Английски текст')


def songbook_id(con, name):
    row = con.execute('select id from song_books where name=?', (name,)).fetchone()
    return row[0] if row else con.execute("insert into song_books (name, publisher) values (?, '')", (name,)).lastrowid


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('src')
    ap.add_argument('dst')
    ap.add_argument('--site', required=True)
    ap.add_argument('--report', required=True)
    ap.add_argument('--import', dest='imports', nargs='*', default=[])
    ap.add_argument('--entry', dest='entries', nargs='*', default=[],
                    help='SONG_ID=N: give this OpenLP song the Песни number N (when matching by lyrics misses it)')
    ap.add_argument('--hymn', dest='hymns', nargs='*', default=[],
                    help='SONG_ID=N: give this OpenLP song the Песнарка number N (when its title is not the number)')
    ap.add_argument('--english', action='store_true', help='tidy the Bulgarian/English songs (see above)')
    ap.add_argument('--themes', help="OpenLP's themes folder, to give imported songs a theme the way the church does")
    ap.add_argument('--rename-theme', dest='rename_themes', nargs='*', default=[],
                    help='OLD=NEW: songs with theme OLD get theme NEW (after rename_themes.py)')
    ap.add_argument('--theme', dest='song_themes', nargs='*', default=[], help='SONG_ID=THEME: give this song THEME')
    ap.add_argument('--retitle', nargs='*', default=[], help='SONG_ID=TITLE: give this song a new title')
    ap.add_argument('--remove', nargs='*', default=[], type=int,
                    help='SONG_ID: remove this song (a duplicate); its row and links are saved next to the report')
    ap.add_argument('--prepositions', action='store_true',
                    help='Песни 1-240: В/ВЪВ and С/СЪС as on the site (the handwritten sheets), before the chords')
    ap.add_argument('--no-chords', action='store_true')
    ap.add_argument('--no-songbook', action='store_true')
    ap.add_argument('--no-rename', action='store_true')
    a = ap.parse_args()
    if os.path.abspath(a.src) == os.path.abspath(a.dst):
        sys.exit('OUT must be a different file from IN')
    shutil.copy2(a.src, a.dst)
    con = sqlite3.connect(a.dst)
    con.row_factory = sqlite3.Row
    before = {r['id']: dict(r) for r in con.execute('select * from songs')}
    report = {'chords': [], 'skipped': [], 'imported': [], 'songbook': [], 'renamed': [], 'retitled': [], 'removed': [],
              'pesnarka': [], 'english': [], 'yellow': [], 'themes': [], 'prepositions': [], 'notes': []}

    site = [SiteSong(d) for d in json.load(open(a.site, encoding='utf-8'))]
    by_book = {}
    for s in site:
        by_book.setdefault(s.book, {})[s.number] = s
    sources = [s for s in site if s.book in SOURCE_BOOKS]

    # Match every OpenLP song to site songs by lyrics (and the number in its title).
    matches = {}
    for sid, row in before.items():
        verses = olpdb.parse_lyrics(row['lyrics'])
        sh = shingles('\n'.join(olpdb.verse_plain(t) for _, _, t in verses))
        ranked = sorted(((sim(sh, s.shingles), s) for s in sources), key=lambda x: -x[0])
        cands = [s for sc, s in ranked if sc >= 0.5][:4]
        m = re.match(r'^(?:en[_-])?(\d{1,3})(?:[-_.]|$)', row['title'])
        if m:
            n = int(m.group(1))
            book = 'pesnarka' if re.fullmatch(r'\d{3}', row['title']) else 'pesni'
            s = by_book.get(book, {}).get(n)
            if s and s not in cands:
                cands.insert(0, s)
        matches[sid] = (cands, ranked[:3], sh)

    # 0. Prepositions: В/ВЪВ, С/СЪС as on the handwritten sheets (Песни 1-240).
    lyrics_now = {}
    if a.prepositions:
        for sid, row in before.items():
            sheets = [s for s in matches[sid][0] if s.book == 'pesni' and s.number <= 240]
            if not sheets:
                continue
            verses, changed = olpdb.parse_lyrics(row['lyrics']), []
            for i, (vtype, label, text) in enumerate(verses):
                new, edits = prepositions(text, sheets[0])
                if edits:
                    verses[i] = (vtype, label, new)
                    changed += [f'{vtype}{label} {o} {nx} → {n} {nx}' for o, n, nx in edits]
            if changed:
                lyrics_now[sid] = olpdb.build_lyrics(verses)
                con.execute('update songs set lyrics=?, search_lyrics=?, last_modified=? where id=?',
                            (lyrics_now[sid], olpdb.search_lyrics(verses), now(), sid))
                report['prepositions'].append(f'{sid} {row["title"]} (Песни {sheets[0].number}): ' + '; '.join(changed))

    # 1. Chords.
    if not a.no_chords:
        for sid, row in before.items():
            verses = olpdb.parse_lyrics(lyrics_now.get(sid, row['lyrics']))
            if any(olpdb.CHORD_IN_TEXT.search(t) for _, _, t in verses):
                report['notes'].append(f'{sid} {row["title"]}: already has chords, left alone')
                continue
            cands = [s for s in matches[sid][0] if s.has_chords]
            if not cands:
                continue
            title_keys = {''.join(filter(None, map(norm, x))) for x in (row['title'], row['alternate_title'] or '')}
            letters = [''.join(norm(t[p]) for p in letter_positions(t)) for _, _, t in verses]
            new, done, used = [], 0, set()
            for i, (vtype, label, text) in enumerate(verses):
                one_line = len([l for l in text.split('\n') if l.strip()]) == 1
                nxt = letters[i + 1] if i + 1 < len(verses) else ''
                if one_line and (vtype == 'i' or letters[i] in title_keys or (nxt and nxt.startswith(letters[i]))
                                 or (i == 0 and len(verses) > 1)):
                    new.append((vtype, label, text))  # the title slide: no chords
                    continue
                out, how, s = chord_verse(text, cands, title_keys)
                if out is None:
                    if how not in ('title slide', 'too short'):
                        report['skipped'].append(f'{sid} {row["title"]} {vtype}{label}: {how}')
                    new.append((vtype, label, text))
                else:
                    done += 1
                    used.add(s.file)
                    if how == 'lines':
                        report['notes'].append(f'{sid} {row["title"]} {vtype}{label}: chords on single lines only')
                    elif how == 'fuzzy':
                        report['notes'].append(f'{sid} {row["title"]} {vtype}{label}: text differs a little from {s.file}; check')
                    elif how[0] == 'words':
                        report['notes'].append(f'{sid} {row["title"]} {vtype}{label}: words differ from {s.file}, chords'
                                               ' placed word by word' + ''.join(f'; {n}' for n in how[1]))
                    new.append((vtype, label, out))
            if done:
                con.execute('update songs set lyrics=?, last_modified=? where id=?',
                            (olpdb.build_lyrics(new), now(), sid))
                report['chords'].append(f'{sid} {row["title"]}: {done}/{len(verses)} verses, from {", ".join(sorted(used))}')

    # 2. Import new songs.
    unknown = con.execute("select id from authors where display_name='Author Unknown'").fetchone()
    themes = []
    if a.themes and os.path.isdir(a.themes):
        themes = sorted(t for t in os.listdir(a.themes) if os.path.isdir(os.path.join(a.themes, t))
                        and not t.startswith('zzz') and t not in ('thumbnails', 'temp', 'pictures'))
    rng = random.Random(20261220)
    for path in a.imports:
        title, alternate, order, verses, books = openlyrics_to_openlp(path)
        if con.execute('select 1 from songs where title=?', (title,)).fetchone():
            report['notes'].append(f'import {os.path.basename(path)}: "{title}" already in OpenLP, skipped')
            continue
        theme = rng.choice(themes) if themes else None
        cur = con.execute(
            'insert into songs (title, alternate_title, lyrics, verse_order, copyright, comments, ccli_number, theme_name,'
            ' search_title, search_lyrics, create_date, last_modified, "temporary") values (?,?,?,?,?,?,?,?,?,?,?,?,0)',
            (title, alternate, olpdb.build_lyrics(verses), order, '', '', '', theme,
             olpdb.search_title(title, alternate), olpdb.search_lyrics(verses), now(), now()))
        if unknown:
            con.execute("insert into authors_songs (author_id, song_id, author_type) values (?, ?, '')", (unknown[0], cur.lastrowid))
        for name, entry in books:
            if not a.no_songbook:
                con.execute('insert into songs_songbooks (songbook_id, song_id, entry) values (?, ?, ?)',
                            (songbook_id(con, name), cur.lastrowid, entry))
        report['imported'].append(f'{cur.lastrowid} {title} ({alternate}), theme {theme}, order {order}'
                                  + ''.join(f', {name} {entry}' for name, entry in books if not a.no_songbook))

    # 3. Песни songbook entries.
    if not a.no_songbook:
        book_id = songbook_id(con, 'Песни')
        overrides = {int(k): int(v) for k, v in (e.split('=') for e in a.entries)}
        for sid, row in before.items():
            cands, ranked, sh = matches[sid]
            top = ranked[0] if ranked else (0, None)
            m = re.match(r'^(\d{1,3})-[a-z]', row['title'])
            number = None
            if m and int(m.group(1)) in by_book['pesni'] and \
                    sim(sh, by_book['pesni'][int(m.group(1))].shingles) >= 0.3:
                number = int(m.group(1))
            elif top[1] is not None and top[1].book == 'pesni' and top[0] >= (0.5 if re.match(r'en[_-]', row['title']) else 0.8):
                number = top[1].number
            if sid in overrides:
                number = overrides[sid]
                assert number in by_book['pesni'], number
            if number is None:
                continue
            if con.execute('select 1 from songs_songbooks where songbook_id=? and song_id=?', (book_id, sid)).fetchone():
                continue
            con.execute('insert into songs_songbooks (songbook_id, song_id, entry) values (?, ?, ?)', (book_id, sid, str(number)))
            report['songbook'].append(f'{sid} {row["title"]} -> Песни {number} ({by_book["pesni"][number].title})')

    # 4. Песнарка songs titled by name -> their number.
    if not a.no_rename:
        for sid, row in before.items():
            if re.fullmatch(r'\d{3}', row['title']):
                continue
            cands, ranked, sh = matches[sid]
            top = ranked[0] if ranked else (0, None)
            pes = [(sc, s) for sc, s in ranked if s.book == 'pesnarka']
            if not pes or pes[0][0] < 0.8 or (top[1].book == 'pesni' and top[0] > pes[0][0]):
                continue
            n = pes[0][1].number
            title = f'{n:03d}'
            alternate = row['alternate_title'] or row['title']
            con.execute('update songs set title=?, alternate_title=?, search_title=?, last_modified=? where id=?',
                        (title, alternate, olpdb.search_title(title, alternate), now(), sid))
            report['renamed'].append(f'{sid} "{row["title"]}" -> "{title}" (Песнарка {n}: {pes[0][1].title}; similarity {pes[0][0]:.2f})')

    # 4b. Песнарка songbook entries: songs titled by their hymn number whose text is that hymn.
    if not a.no_songbook:
        book_id = songbook_id(con, 'Песнарка')
        hymns = by_book.get('pesnarka', {})
        overrides = {int(k): int(v) for k, v in (e.split('=') for e in a.hymns)}
        for sid in before:
            title = con.execute('select title from songs where id=?', (sid,)).fetchone()['title']
            sh = matches[sid][2]
            if sid in overrides:
                number = overrides[sid]
            elif re.fullmatch(r'\d{3}', title):
                number = int(title)
            else:
                continue
            score = sim(sh, hymns[number].shingles) if number in hymns else 0
            if score < 0.5 and sid not in overrides:
                best = max(((sim(sh, s.shingles), s) for s in hymns.values()), key=lambda x: x[0])
                report['notes'].append(f'{sid} "{title}": text is not Песнарка {number} (similarity {score:.2f}); closest is '
                                       f'{best[1].number} {best[1].title} ({best[0]:.2f}); no Песнарка entry')
                continue
            old = con.execute('select entry from songs_songbooks where songbook_id=? and song_id=?', (book_id, sid)).fetchone()
            if old is not None and old['entry'] == str(number):
                continue
            if old is None:
                con.execute('insert into songs_songbooks (songbook_id, song_id, entry) values (?, ?, ?)', (book_id, sid, str(number)))
            elif old['entry'] == '':
                con.execute('update songs_songbooks set entry=? where songbook_id=? and song_id=?', (str(number), book_id, sid))
            else:
                report['notes'].append(f'{sid} "{title}": Песнарка entry {old["entry"]} kept (text is {number})')
                continue
            report['pesnarka'].append(f'{sid} "{title}" -> Песнарка {number} ({hymns[number].title}; similarity {score:.2f})')

    # 5. Titles and duplicates the church asked for.
    for item in a.retitle:
        sid, title = item.split('=', 1)
        row = con.execute('select title, alternate_title from songs where id=?', (int(sid),)).fetchone()
        con.execute('update songs set title=?, search_title=?, last_modified=? where id=?',
                    (title, olpdb.search_title(title, row['alternate_title']), now(), int(sid)))
        report['retitled'].append(f'{sid} "{row["title"]}" -> "{title}"')
    removed = {}
    for sid in a.remove:
        row = con.execute('select * from songs where id=?', (sid,)).fetchone()
        assert row is not None, sid
        links = {t: [dict(r) for r in con.execute(f'select * from {t} where song_id=?', (sid,))]
                 for t in ('authors_songs', 'songs_songbooks', 'songs_topics', 'media_files')}
        removed[sid] = {'song': dict(row), **links}
        for t in links:
            con.execute(f'delete from {t} where song_id=?', (sid,))
        con.execute('delete from songs where id=?', (sid,))
        report['removed'].append(f'{sid} "{row["title"]}" (created {row["create_date"]})')
    if removed:
        with open(os.path.splitext(a.report)[0] + '-removed.json', 'w', encoding='utf-8') as f:
            json.dump(removed, f, ensure_ascii=False, indent=1, default=str)

    # 6. Bulgarian/English songs.
    if a.english:
        english_songs(con, report)

    # 7. Themes.
    if a.rename_themes or a.song_themes:
        have = set(themes) | {t for t in (os.listdir(a.themes) if a.themes else []) if t.startswith('zzz')}
        for item in a.rename_themes:
            old, new = item.split('=', 1)
            if new not in have:
                sys.exit(f'--rename-theme: no theme "{new}" in --themes')
            for r in con.execute('select id, title from songs where theme_name=? order by id', (old,)).fetchall():
                con.execute('update songs set theme_name=?, last_modified=? where id=?', (new, now(), r['id']))
                report['themes'].append(f'{r["id"]} "{r["title"]}": {old} -> {new}')
        for item in a.song_themes:
            sid, new = item.split('=', 1)
            if new not in have:
                sys.exit(f'--theme: no theme "{new}" in --themes')
            r = con.execute('select title, theme_name from songs where id=?', (int(sid),)).fetchone()
            assert r is not None, sid
            con.execute('update songs set theme_name=?, last_modified=? where id=?', (new, now(), int(sid)))
            report['themes'] = [x for x in report['themes'] if not x.startswith(f'{sid} ')]
            report['themes'].append(f'{sid} "{r["title"]}": {before[int(sid)]["theme_name"]} -> {new}')

    con.commit()
    problems = verify(con, before, report)
    con.close()
    write_report(a.report, report, problems)
    if problems:
        os.replace(a.dst, a.dst + '.FAILED')
        sys.exit(f'{len(problems)} problems, see {a.report}; output kept as {a.dst}.FAILED')
    print(f'{len(report["chords"])} songs got chords ({len(report["skipped"])} verses skipped), '
          f'{len(report["imported"])} imported, {len(report["songbook"])} Песни and {len(report["pesnarka"])} Песнарка entries, '
          f'{len(report["renamed"])} renamed, {len(report["retitled"])} retitled, {len(report["yellow"])} yellowed. '
          f'Report: {a.report}')


def verify(con, before, report):
    problems = []
    if con.execute('pragma integrity_check').fetchone()[0] != 'ok':
        problems.append('integrity_check failed')
    after = {r['id']: dict(r) for r in con.execute('select * from songs')}
    renamed = {int(x.split()[0]) for x in report['renamed'] + report['retitled']}
    yellowed = {int(x.split()[0]) for x in report['yellow']}
    removed = {int(x.split()[0]) for x in report['removed']}
    themed = {int(x.split()[0]) for x in report['themes']}
    prepped = {int(x.split()[0]) for x in report['prepositions']}

    def only_prepositions(o, n):
        a, b = re.split(r'([^\W\d_]+)', o), re.split(r'([^\W\d_]+)', n)
        return len(a) == len(b) and all(x == y if i % 2 == 0 else x == y or (
            x.upper().translate(LOOKALIKE), y.upper().translate(LOOKALIKE)) in PREPOSITIONS
            for i, (x, y) in enumerate(zip(a, b)))
    for sid, old in before.items():
        new = after.get(sid)
        if sid in removed:
            if new is not None:
                problems.append(f'{sid}: should have been removed')
            continue
        if new is None:
            problems.append(f'{sid}: song disappeared')
            continue
        try:
            ov, nv = olpdb.parse_lyrics(old['lyrics']), olpdb.parse_lyrics(new['lyrics'])
        except ET.ParseError as e:
            problems.append(f'{sid}: lyrics do not parse: {e}')
            continue
        if [(t, l) for t, l, _ in ov] != [(t, l) for t, l, _ in nv]:
            problems.append(f'{sid}: verse names changed')
        for (_, _, o), (_, _, n) in zip(ov, nv):
            if sid in yellowed:
                if re.sub(r'\{y\}[^{}]*?\{/y\}', '', n).count('y}'):
                    problems.append(f'{sid}: {{y}} tags do not pair up')
                o, n = re.sub(r'\{/?y\}', '', o), re.sub(r'\{/?y\}', '', n)
            if olpdb.strip_chords(n) != olpdb.strip_chords(o) and not (
                    sid in prepped and only_prepositions(olpdb.strip_chords(o), olpdb.strip_chords(n))):
                problems.append(f'{sid}: text changed beyond chords' + (' and prepositions' if sid in prepped else ''))
        if sid in prepped and new['search_lyrics'] != olpdb.search_lyrics(nv):
            problems.append(f'{sid}: search_lyrics not updated')
        for col in ('verse_order', 'theme_name', 'copyright', 'comments', 'ccli_number', 'search_lyrics', 'create_date', 'temporary'):
            if old[col] != new[col] and not (col == 'theme_name' and sid in themed) and not (
                    col == 'search_lyrics' and sid in prepped):
                problems.append(f'{sid}: {col} changed')
        if sid not in renamed:
            for col in ('title', 'alternate_title', 'search_title'):
                if old[col] != new[col]:
                    problems.append(f'{sid}: {col} changed')
    for sid in set(after) - set(before):
        olpdb.parse_lyrics(after[sid]['lyrics'])
    return problems


def write_report(path, r, problems):
    with open(path, 'w', encoding='utf-8') as f:
        f.write(f'# OpenLP update ({now()})\n\n')
        if problems:
            f.write('## PROBLEMS (output not kept)\n\n' + '\n'.join(f'- {p}' for p in problems) + '\n\n')
        for key, head in (('chords', 'Chords added'), ('imported', 'Imported'), ('songbook', 'Песни songbook entries'),
                          ('renamed', 'Renamed to the Песнарка number'), ('pesnarka', 'Песнарка songbook entries'),
                          ('retitled', 'Retitled'), ('english', 'Английски текст songbook'),
                          ('yellow', 'English lines put in yellow'), ('themes', 'Themes'),
                          ('prepositions', 'В/ВЪВ, С/СЪС as on the handwritten sheets'),
                          ('removed', 'Removed (saved in the -removed.json next to this report)'), ('skipped', 'Verses without chords (check by hand)'),
                          ('notes', 'Notes')):
            f.write(f'## {head} ({len(r[key])})\n\n' + ''.join(f'- {x}\n' for x in r[key]) + '\n')


if __name__ == '__main__':
    main()
