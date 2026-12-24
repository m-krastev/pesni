#!/usr/bin/env node
// Export one ChordPro song (a site song or one kept outside the site) for OpenLP and Planning Center:
//
//   node scripts/openlp/export_song.mjs SONG.cho OUTDIR [--number N] [--songbook Песни]
//
// writes OUTDIR/<name>.xml (OpenLyrics with chords, for OpenLP's import wizard: Song Import, OpenLyrics)
// and OUTDIR/<name>.pco.json ({title, key, chord_chart, sequence} for a Planning Center arrangement).
// Without --number the song gets no songbook entry. Chord-only rows go into the chord chart but not OpenLP.
import fs from 'node:fs';
import path from 'node:path';
import {parseSong, openLyrics, isChordOnly} from '../songs/lib.mjs';

const args = process.argv.slice(2);
const opt = (name) => {
    const i = args.indexOf(name);
    if (i < 0) return null;
    const [, value] = args.splice(i, 2);
    return value;
};
const number = opt('--number');
const songbook = opt('--songbook') || 'Песни';
const [file, outDir] = args;
if (!file || !outDir) {
    console.error('usage: export_song.mjs SONG.cho OUTDIR [--number N] [--songbook NAME]');
    process.exit(2);
}

const song = parseSong(fs.readFileSync(file, 'utf8'));
const name = path.basename(file, '.cho');
fs.mkdirSync(outDir, {recursive: true});

let xml = openLyrics(number ? Number(number) : 0, song, songbook);
if (!number) xml = xml.replace(/ {4}<songbooks>\n.*\n {4}<\/songbooks>\n/, '');
fs.writeFileSync(path.join(outDir, `${name}.xml`), xml);

// Planning Center section names (its chord chart headings and arrangement sequence are in English).
const PCO = [
    [/^куплет\s*(\d*)/i, (m) => `Verse${m[1] ? ' ' + m[1] : ''}`],
    [/^предприпев/i, () => 'Pre-Chorus'],
    [/^припев\s*(\d*)/i, (m) => `Chorus${m[1] ? ' ' + m[1] : ''}`],
    [/^(мост|бридж)\s*(\d*)/i, (m) => `Bridge${m[2] ? ' ' + m[2] : ''}`],
    [/^интро/i, () => 'Intro'],
    [/^(инструментал|интерлюдия)/i, () => 'Instrumental'],
    [/^(край|финал|аутро)/i, () => 'Ending'],
];
const pcoName = (title) => {
    for (const [re, fn] of PCO) {
        const m = title.match(re);
        if (m) return fn(m);
    }
    return title || 'Verse';
};

const chart = [];
const sequence = [];
for (const section of song.sections) {
    const heading = pcoName(section.title);
    sequence.push(heading);
    if (section.repeat) continue;
    const lines = [heading.toUpperCase()];
    for (const line of section.lines) {
        if (line === null) lines.push('');
        else if (line.comment) lines.push(`(${line.comment})`);
        else {
            const text = line.map(([chord, t]) => (chord ? `[${chord}]` : '') + t).join('');
            lines.push(isChordOnly(line) ? text.replace(/\s+$/, '') : text.trimEnd());
        }
    }
    chart.push(lines.join('\n'));
}
const pco = {
    title: song.title.toUpperCase(),
    key: song.meta.key || null,
    original: song.meta.original || null,
    chord_chart: chart.join('\n\n') + '\n',
    sequence,
};
fs.writeFileSync(path.join(outDir, `${name}.pco.json`), JSON.stringify(pco, null, 1) + '\n');
console.log(`${name}: ${outDir}/${name}.xml, ${name}.pco.json (sequence ${sequence.join(', ')})`);
