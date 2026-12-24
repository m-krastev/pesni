#!/usr/bin/env python3
"""Re-place chords in songs/NNN-*.cho exactly where the original chord PDF has them.

The original chord sheets (static/old_chords/N-slug_akord.pdf, made in Word)
are text PDFs: every chord row sits above its lyric line, so the letter under
the left edge of each chord says where the chord belongs. This reads those
positions, matches the PDF lyrics to the .cho lyrics letter by letter (case and
line breaks differ), and rewrites the chords of every .cho line the PDF covers.
Lines the PDF does not cover keep their chords, unless an identical line is
covered (a repeated chorus), in which case they get the same chords.

    scripts/import_pdf_chords.py 119          # report what would change
    scripts/import_pdf_chords.py --write 119  # rewrite songs/119-*.cho
    scripts/import_pdf_chords.py --all        # report for every song with an original PDF
    scripts/import_pdf_chords.py --only-missing --write 203   # fill only lines that have no chords yet

The old sheets write sharp minors as "Fm#" (F#m) and glue chords together ("EmFm#"); both are read. A row with no
Cyrillic is a chord row; a part of it that is still not a chord is reported ("unreadable") and left out, unless
scripts/pdf_chord_fixes.json says what it is: {"203": {"Fm#C": "F#m C"}} (a space splits it into chords placed
from their own glyphs; "-" drops it).

Needs pdfplumber (pip install pdfplumber).
"""
import argparse
import json
import difflib
import re
import sys
from pathlib import Path

import pdfplumber

ROOT = Path(__file__).resolve().parents[1]
SONGS = ROOT / "songs"
ORIGINALS = ROOT / "static" / "old_chords"

CHORD_TOKEN = re.compile(r"^[A-H](#|b)?(m|maj|min|dim|aug|sus|add|M)?\d*(sus\d*|add\d*|maj\d*)?(/[A-H](#|b)?)?$")
VOWELS = set("АЕИОУЪЮЯЭЫAEIOUY")
LETTER = re.compile(r"[\wА-яЁё]")
LABEL = r"(?i)(пр|припев|куплет|бридж|мост|интро|край|финал)[\s\d.:]*"
CHORD_IN_CHO = re.compile(r"\[[^\]]*\]")


LATIN_LOOKALIKES = str.maketrans("ABCEHKMOPTXY", "АВСЕНКМОРТХУ")


def norm(ch):
    # Some PDFs have Latin look-alikes inside Cyrillic words ("Mир").
    return ch.upper().translate(LATIN_LOOKALIKES)


def rows_of(page, min_size=13):
    """Group characters into visual rows; small superscript-like glyphs ("m") join the row above."""
    chars = sorted(page.chars, key=lambda c: (round(c["top"]), c["x0"]))
    big = [c for c in chars if c["size"] >= min_size]
    small = [c for c in chars if c["size"] < min_size and c["text"].strip()]
    rows = {}
    for c in big:
        rows.setdefault(round(c["top"]), []).append(c)
    tops = sorted(rows)
    for c in small:
        above = [t for t in tops if t <= c["top"] + 1 and c["top"] - t < 12]
        if above:
            rows[above[-1]].append(c)
    return [(t, sorted(rows[t], key=lambda c: c["x0"])) for t in tops]


CHORD_PART = re.compile(r"[A-H](?:#|b)?(?:maj|min|dim|aug|sus|add|m|M)?\d*(?:sus\d*|add\d*|maj\d*)?(?:/[A-H](?:#|b)?)?")


FIXES = ROOT / "scripts" / "pdf_chord_fixes.json"
LOOSE_PART = re.compile(r"\(?" + CHORD_PART.pattern + r"\)?")
CYRILLIC = re.compile(r"[А-Яа-яЁё]")
unreadable = []  # (song, raw text, chord row text) of the last pdf_chords call
fixes = {}       # raw text -> replacement, for the song being read


def normalise(run):
    """The glyphs of a run with the old sheets' "Xm#" (X#m) put in the usual order."""
    run = [dict(c) for c in run]
    for i in range(len(run) - 1):
        if run[i]["text"] == "m" and run[i + 1]["text"] == "#" and i and re.match(r"[A-H]", run[i - 1]["text"]):
            run[i]["text"], run[i + 1]["text"] = "#", "m"
    return run


def runs(row):
    """Runs of touching non-space glyphs: lists of glyphs."""
    out, current = [], []
    for c in row:
        if not c["text"].strip():
            if current:
                out.append(current)
            current = []
            continue
        if current and c["x0"] - current[-1]["x1"] >= 1.5:
            out.append(current)
            current = []
        current.append(c)
    if current:
        out.append(current)
    return out


def split_chords(run):
    """[(chord, x0)] for a glyph run, splitting glued chords such as "G4G"; None if not chords.
    A run that is one sequence on a syllable ("E-Esus4-E", "G4-3", "C,D", "(Am)", "D(D4)") stays one chord."""
    run = normalise(run)
    text = "".join(c["text"] for c in run)
    parts, pos = [], 0
    for m in CHORD_PART.finditer(text):
        if m.start() != pos or not m.group():
            break
        parts.append((m.group(), run[m.start()]["x0"]))
        pos = m.end()
    if parts and pos == len(text):
        return parts
    seq = text.replace(",", "/")
    if re.fullmatch(r"(?:" + LOOSE_PART.pattern + r")(?:[-/]?(?:" + LOOSE_PART.pattern + r"|\d+))*", seq) \
            and seq.count("(") == seq.count(")"):
        return [(seq, run[0]["x0"])]
    return None


def tokens(row, bad=None):
    """Chords of a chord row as (chord, x0), or None when the row is not all chords. With `bad` (a list), a row
    without Cyrillic is a chord row: the runs that are not chords (and have no fix) go into `bad` and are left out."""
    out = []
    for run in runs(row):
        raw = "".join(c["text"] for c in run)
        if raw in fixes:
            fix = fixes[raw]
            if fix == "-":
                continue
            if " " not in fix:
                out.append((fix, run[0]["x0"]))
                continue
            # "Fm#C" -> "F#m C": each chord at the glyph it starts on.
            glyphs, k = normalise(run), 0
            text = "".join(c["text"] for c in glyphs)
            for part in fix.split():
                k = max(text.find(part[0], k), k)
                out.append((part, glyphs[min(k, len(glyphs) - 1)]["x0"]))
                k += 1
            continue
        if raw in ("-", "–", ","):
            continue  # "D - Em", "G,  C": separators between chords
        if raw == "m" and out and re.fullmatch(r"[A-H][#b]?", out[-1][0]):
            out[-1] = (out[-1][0] + "m", out[-1][1])  # "G m": the "m" set apart from its chord
            continue
        parts = split_chords(run)
        if parts is None and raw.strip(",") != raw and raw.strip(","):
            parts = split_chords([c for c in run if c["text"] != ","])  # "G," "A2,"
        if parts is None:
            if bad is None:
                return None
            bad.append(raw)
            continue
        out.extend(parts)
    return out


def is_chord_row(row):
    return bool(tokens(row))


def chord_row(row):
    """Tokens of a chord row (see tokens()), or None for a lyric row."""
    t = tokens(row)
    if t:
        return t
    text = "".join(c["text"] for c in row).strip()
    if not text or CYRILLIC.search(text) or not re.search(r"[A-H]", text) or re.fullmatch(r"\d+\.?", text):
        return None
    bad = []
    t = tokens(row, bad)
    if len(t) < len(bad):
        return None  # mostly not chords: an English line, a label, a credit
    unreadable.extend((raw, text) for raw in bad)
    return t


def pdf_chords(source, verse_numbers=False, min_size=13, keep_order=False):
    """Lyric text of the PDF as one letter stream, and chords anchored to it.

    `source` is a PDF path or a list of pdfplumber pages (or crops of pages).
    Returns (letters, anchors): letters is a list of uppercase letters/digits,
    anchors a list of (chord, index, after) where the chord goes before
    letters[index], or after it when `after` is true (chord past the line end).
    With `verse_numbers`, lines may start with a verse number ("1. ") that is
    not part of the lyrics; otherwise such a line is the song's title. Glyphs
    smaller than `min_size` are superscripts of the chords ("m"), not lyrics.
    A second chord on a syllable goes after the word; with `keep_order`, it stays
    on the syllable ("D/Em") when moving it would put it after a later chord."""
    if isinstance(source, (str, Path)):
        with pdfplumber.open(source) as pdf:
            return pdf_chords(pdf.pages, verse_numbers, min_size, keep_order)
    letters, anchors = [], []
    for page in source:
        pending = None
        for _, row in rows_of(page, min_size):
            chords = chord_row(row)
            if chords is not None:
                pending = chords or None
                continue
            text = "".join(c["text"] for c in row).strip()
            if verse_numbers and not text:
                continue  # rows of spaces (the hymnal's empty paragraphs) sit between chords and lyrics
            # The title row ("119. Ако жадува...") and bare labels ("Пр.:") are not lyrics.
            if (not verse_numbers and re.match(r"^\d+\.\s", text)) or re.fullmatch(LABEL, text):
                pending = None
                continue
            if verse_numbers:
                number = re.match(r"^\s*\d+\.\s*", "".join(c["text"] for c in row))
                row = row[len(number.group()):] if number else row
            line = []  # (char, x0, x1, letter index or None)
            for c in (c for c in row if c["size"] >= min_size):
                if LETTER.match(c["text"]):
                    line.append((c["text"], c["x0"], c["x1"], len(letters)))
                    letters.append(norm(c["text"]))
                else:
                    line.append((c["text"], c["x0"], c["x1"], None))
            if pending and any(i is not None for *_, i in line):
                raw = [(chord.replace("H", "B"), *anchor_at(line, x)) for chord, x in pending]
                placed = []  # [chord, letter index, after]
                for k, (chord, idx, after) in enumerate(raw):
                    first = next((p for p in placed if p[1] == idx and not p[2]), None)
                    if not after and first:
                        end = end_of_word(line, idx)
                        if keep_order and any(not a and i <= end for _, i, a in raw[k + 1:]):
                            first[0] += "/" + chord
                            continue
                        idx, after = end, True
                    placed.append([chord, idx, after])
                anchors.extend((chord, idx, after, text) for chord, idx, after in placed)
            pending = None
    return letters, anchors


def is_vowel(ch):
    return ch.upper() in VOWELS


def syllable_start(word, i):
    """Index in `word` (a string of letters) where the syllable containing word[i] starts.

    Bulgarian rules of thumb: a word-initial consonant cluster belongs to the first
    syllable (гре-, взе); inside a word a single consonant starts the next syllable
    (лю-бов) and a longer cluster splits after its first consonant (ис-тин-ска,
    раз-пнат); word-final consonants close the last syllable."""
    vowels = [k for k, ch in enumerate(word) if is_vowel(ch)]
    if not vowels:
        return 0
    nucleus = i if is_vowel(word[i]) else None
    if nucleus is None:
        after = [k for k in vowels if k > i]
        before = [k for k in vowels if k < i]
        if not before:
            return 0
        if not after:
            nucleus = before[-1]
        else:
            # consonant between two vowels: which syllable does it belong to?
            cluster_start = before[-1] + 1
            cluster_len = after[0] - cluster_start
            belongs_next = cluster_len == 1 or i > cluster_start
            nucleus = after[0] if belongs_next else before[-1]
    previous = [k for k in vowels if k < nucleus]
    if not previous:
        return 0
    cluster_start = previous[-1] + 1
    cluster_len = nucleus - cluster_start
    return nucleus - cluster_len + (1 if cluster_len >= 2 else 0)


def end_of_word(line, idx):
    """Letter index of the last letter of the word containing letter `idx`."""
    k = next(k for k, (*_, i) in enumerate(line) if i == idx)
    while k + 1 < len(line) and line[k + 1][3] is not None:
        k += 1
    return line[k][3]


def anchor_at(line, x):
    """(letter index, after) for a chord whose left edge is at x over `line`."""
    lettered = [k for k, (*_, idx) in enumerate(line) if idx is not None]
    last = lettered[-1]
    if x >= line[last][2] - 1:
        return line[last][3], True
    # The glyph the chord starts over (2pt tolerance to the left), else the next glyph.
    hit = next((k for k, (_, x0, x1, _) in enumerate(line) if x0 - 2 <= x < x1), None)
    if hit is None or line[hit][3] is None:
        hit = next((k for k in lettered if line[k][1] >= x - 2), last)
    # The word around it and the syllable start inside that word.
    lo = hit
    while lo > 0 and line[lo - 1][3] is not None:
        lo -= 1
    hi = hit
    while hi + 1 < len(line) and line[hi + 1][3] is not None:
        hi += 1
    word = "".join(ch for ch, *_ in line[lo:hi + 1])
    return line[lo + syllable_start(word, hit - lo)][3], False


def cho_lines(text):
    """(line index, letters with their character offsets) for every lyric line of a .cho file."""
    out = []
    for n, line in enumerate(text.split("\n")):
        if line.startswith(("#", "{")) or not line.strip():
            continue
        # Without its chords, with the gaps they left collapsed.
        plain = re.sub(r"\s+", " ", CHORD_IN_CHO.sub("", line)).strip()
        if not any(LETTER.match(ch) for ch in plain):
            continue  # chord-only row
        offsets = [(i, norm(ch)) for i, ch in enumerate(plain) if LETTER.match(ch)]
        out.append((n, plain, offsets))
    return out


def rebuild(plain, inserts):
    """Insert chords into a chord-free line; inserts are (offset, chord, after)."""
    before, after = {}, []
    for offset, chord, is_after in inserts:
        if is_after:
            after.append((offset, chord))
        else:
            before.setdefault(offset, []).append(chord)
    out = []
    for i, ch in enumerate(plain):
        for chord in before.get(i, []):
            out.append(f"[{chord}]")
        out.append(ch)
    line = "".join(out).rstrip()
    for _, chord in sorted(after, key=lambda a: a[0]):
        line += f" [{chord}]"
    return line


def song_number(path):
    return int(path.name.split("-", 1)[0])


def original_pdf(number, slug):
    pdfs = [p for p in ORIGINALS.glob(f"{number}-*") if p.suffix.lower() == ".pdf"]
    exact = [p for p in pdfs if p.name.lower() == f"{number}-{slug}_akord.pdf"]
    return (exact or pdfs or [None])[0] if len(exact) == 1 or len(pdfs) == 1 else None


def process(cho_path, write, pdf=None, pages=None, note=None, min_size=13, keep_order=False, only_missing=False):
    """Places the chords of the song's original PDF (or of `pages`, crops of a
    larger PDF) into its .cho file; `note` is the editor note written above it.
    With `only_missing`, only lines that have no chords yet are written."""
    global fixes
    all_fixes = json.loads(FIXES.read_text()) if FIXES.exists() else {}
    fixes = all_fixes.get(str(song_number(cho_path)), {})
    unreadable.clear()
    if pages is None:
        pdf = pdf or original_pdf(song_number(cho_path), cho_path.stem[4:])
        if not pdf:
            return None
    letters, anchors = pdf_chords(pages if pages is not None else pdf, verse_numbers=pages is not None,
                                  min_size=min_size, keep_order=keep_order)
    if not anchors:
        return None
    text = cho_path.read_text()
    lines = cho_lines(text)
    stream = [(li, off, ch) for li, (_, _, offsets) in enumerate(lines) for off, ch in offsets]
    matcher = difflib.SequenceMatcher(None, letters, [ch for _, _, ch in stream], autojunk=False)
    to_cho = {}
    for a, b, size in matcher.get_matching_blocks():
        for k in range(size):
            to_cho[a + k] = b + k

    covered = set(to_cho[i] for i in to_cho)
    inserts = {}
    lost = []
    for chord, idx, after, pdf_line in anchors:
        j = to_cho.get(idx)
        if j is None:
            lost.append((chord, pdf_line))
            continue
        li, off, _ = stream[j]
        if after:
            # Past the end of the PDF line: after the word that ends there.
            plain = lines[li][1]
            end = off
            while end + 1 < len(plain) and not plain[end + 1].isspace():
                end += 1
            inserts.setdefault(li, []).append((end + 1 if end + 1 < len(plain) else end, chord, end + 1 >= len(plain)))
        else:
            inserts.setdefault(li, []).append((off, chord, False))

    # A .cho line is "covered" when most of its letters came from the PDF.
    covered_lines = set()
    for li, (_, _, offsets) in enumerate(lines):
        idxs = [k for k, (l2, _, _) in enumerate(stream) if l2 == li]
        if idxs and sum(k in covered for k in idxs) >= 0.8 * len(idxs):
            covered_lines.add(li)

    src = text.split("\n")
    new_by_text = {}
    changes = []
    for li in sorted(covered_lines):
        n, plain, _ = lines[li]
        new = rebuild(plain, sorted(inserts.get(li, []), key=lambda ins: ins[0]))
        new_by_text.setdefault(re.sub(r"\s+", " ", plain.strip()), new)
        if new != src[n] and not (only_missing and CHORD_IN_CHO.search(src[n])):
            changes.append((n, src[n], new))
            src[n] = new
    for li, (n, plain, _) in enumerate(lines):
        if li in covered_lines:
            continue
        twin = new_by_text.get(re.sub(r"\s+", " ", plain.strip()))
        if twin and twin != src[n] and not (only_missing and CHORD_IN_CHO.search(src[n])):
            changes.append((n, src[n], twin))
            src[n] = twin

    if write and changes:
        new_text = "\n".join(src)
        note = note or f"# Акорди: местата са взети от оригиналния PDF static/old_chords/{pdf.name}"
        if note not in new_text.split("\n", 1)[0]:
            new_text = note + "\n" + new_text
        cho_path.write_text(new_text)
    uncovered = [lines[li][1] for li in range(len(lines)) if li not in covered_lines]
    return {"pdf": pdf.name if pdf else None, "chords": len(anchors), "lost": lost, "changes": changes, "uncovered": uncovered,
            "unreadable": list(unreadable)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("numbers", nargs="*", type=int)
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--skip", type=int, nargs="*", default=[], help="song numbers to leave alone")
    parser.add_argument("-v", "--verbose", action="store_true")
    parser.add_argument("--lost", action="store_true", help="list PDF lines whose chords found no place")
    parser.add_argument("--only-missing", action="store_true", help="change only lines that have no chords yet")
    args = parser.parse_args()
    files = sorted(SONGS.glob("*.cho"))
    if not args.all:
        files = [f for f in files if song_number(f) in args.numbers]
    for f in files:
        if song_number(f) in args.skip:
            continue
        result = process(f, args.write, only_missing=args.only_missing)
        if not result:
            continue
        print(f"{song_number(f)}: {len(result['changes'])} lines changed, {result['chords']} chords in {result['pdf']}"
              + (f", {len(result['lost'])} not placed" if result["lost"] else "")
              + (f", {len(result['uncovered'])} lines not in the PDF" if result["uncovered"] else "")
              + (f", {len(result['unreadable'])} unreadable" if result["unreadable"] else ""))
        for raw, row in result["unreadable"]:
            print(f"    unreadable: {raw!r} in chord row {row!r}")
        if args.verbose or args.lost:
            for line in dict.fromkeys(l for _, l in result["lost"]):
                print(f"    not in the song: {line}  {[c for c, l in result['lost'] if l == line]}")
        if args.verbose:
            for _, old, new in result["changes"]:
                print(f"    - {old}\n    + {new}")


if __name__ == "__main__":
    main()
