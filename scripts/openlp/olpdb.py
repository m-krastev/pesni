"""Shared helpers for reading and writing OpenLP 3 song databases (songs.sqlite) the way OpenLP itself does."""
import re
import xml.etree.ElementTree as ET

APOSTROPHE = re.compile(r"['`’ʻ′]")
NON_WORD = re.compile(r'[\W_]+')
CHORD = re.compile(r'\[[^\]\n]*\]')
TAG = re.compile(r'\{/?[^}]*\}')
SPLIT = re.compile(r'\[---\]|\[--\}\{--\]')
# A chord in OpenLP's text: [G], [F#m7], [C/G], [Bsus4]. Not the [---] and [--}{--] slide splits.
CHORD_IN_TEXT = re.compile(r'\[(?!-)[^\]\n]*\]')


def clean_string(text):
    return NON_WORD.sub(' ', APOSTROPHE.sub('', text)).lower()


def strip_chords(text):
    return CHORD_IN_TEXT.sub('', text)


def search_title(title, alternate):
    return clean_string(title) + '@' + clean_string(alternate or '')


def verse_plain(text):
    """Verse text as OpenLP indexes it: no formatting tags, no chords, no slide splits."""
    return SPLIT.sub('', strip_chords(TAG.sub('', text)))


def search_lyrics(verses):
    return ' '.join(clean_string(verse_plain(t)) for _, _, t in verses)


def parse_lyrics(xml):
    """[(type, label, text), ...] from OpenLP's lyrics XML."""
    root = ET.fromstring(xml.encode('utf-8'))
    return [(v.get('type'), v.get('label'), v.text or '') for v in root.iter('verse')]


def build_lyrics(verses):
    """OpenLP's own serialisation (SongXML): <song version="1.0"><lyrics><verse ...><![CDATA[...]]></verse>..."""
    parts = ["<?xml version='1.0' encoding='UTF-8'?>\n<song version=\"1.0\"><lyrics>"]
    for vtype, label, text in verses:
        if ']]>' in text:
            raise ValueError('verse text contains ]]>')
        parts.append(f'<verse type="{vtype}" label="{label}"><![CDATA[{text}]]></verse>')
    parts.append('</lyrics></song>')
    return ''.join(parts)
