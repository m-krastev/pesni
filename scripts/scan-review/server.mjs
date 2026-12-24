#!/usr/bin/env node
// A local page for checking every Песни song against the scanned handwritten originals and fixing it.
//
//   node scripts/scan-review/server.mjs [--port 5178] [--dir outputs/2026-12-21_scan-review]
//
// DIR holds scans/pages/*.jpg, scans/pages.json (the song number read at the top of each page) and
// state.json (the pages pinned to each song, which songs are checked, notes), which this server writes.
// Saving a song writes songs/NNN-*.cho, but only if the site's parser accepts it; a change to the lyrics
// (anything but chords) needs a second confirmation. After a save the song is built
// (node scripts/build-songs.mjs NNN). Listens on 127.0.0.1 only.
// POST /api/sing turns lyric lines and their guessed notes into sung audio in a real voice (sing.mjs),
// cached in ~/Library/Caches/pesni-sing.
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import {execFile} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import os from 'node:os';
import {SongError, parseSong} from '../songs/lib.mjs';
import {VOICES, createSinger, octaveFor, speakable, speakingMidi} from './sing.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const arg = (name, dflt) => {
    const i = process.argv.indexOf(name);
    return i > 0 ? process.argv[i + 1] : dflt;
};
const PORT = Number(arg('--port', 5178));
const DIR = path.resolve(ROOT, arg('--dir', 'outputs/2026-12-21_scan-review'));
const SONGS = path.join(ROOT, 'songs');
const THUMBS = path.join(ROOT, 'static', 'chord-thumbnails');
const STATE = path.join(DIR, 'state.json');
const INDEX = JSON.parse(fs.readFileSync(path.join(DIR, 'scans', 'pages.json'), 'utf8'));
const PAGES = INDEX.pages;
const FIXED = INDEX.songs || {};

const readState = () => (fs.existsSync(STATE) ? JSON.parse(fs.readFileSync(STATE, 'utf8')) : {pages: {}, checked: {}, notes: {}});
const writeState = (s) => {
    fs.writeFileSync(STATE + '.tmp', JSON.stringify(s, null, 1) + '\n');
    fs.renameSync(STATE + '.tmp', STATE);
};

// Sung lines in a real voice (sing.mjs); the audio is a cache that can always be made again.
const SING_CACHE = path.join(os.homedir(), 'Library', 'Caches', 'pesni-sing');
const singer = createSinger(SING_CACHE);

async function singLines(body) {
    const voice = VOICES[body.voice] ? body.voice : 'gergana';
    const lines = (body.lines || []).slice(0, 200).map((l) => ({key: l.key, text: speakable(String(l.text || '')), notes: l.notes || []}));
    const spoken = await singer.speak([...new Set(lines.map((l) => l.text).filter(Boolean))], voice);
    const byText = new Map();
    [...new Set(lines.map((l) => l.text).filter(Boolean))].forEach((t, i) => byText.set(t, spoken[i]));
    // one octave for the whole song, from this voice's speaking pitch
    const first = spoken.find(Boolean);
    const octave = first ? octaveFor(speakingMidi(first.wav), lines.flatMap((l) => l.notes.map((n) => +n.midi))) : 0;
    const out = [];
    for (const l of lines) {
        const sp = byText.get(l.text);
        if (!sp) { out.push({key: l.key, error: 'the engine did not read this line'}); continue; }
        try {
            const {file, preroll} = await singer.sing(sp, l.notes.map((n) => ({t: +n.t, d: +n.d, midi: +n.midi})), {octave});
            out.push({key: l.key, url: '/sung/' + path.basename(file), preroll});
        } catch (e) {
            out.push({key: l.key, error: String(e.message || e)});
        }
    }
    return out;
}

const songFiles = () => fs.readdirSync(SONGS).filter((f) => /^\d{3}-.*\.cho$/.test(f)).sort();
const fileFor = (n) => songFiles().find((f) => Number(f.slice(0, 3)) === n);

// Pages that may hold song n: from the last page whose top number is <= n to the page before the next
// page whose top number is > n (pages where no number was read in between are included).
function guessPages(n) {
    if (FIXED[n]) return FIXED[n];
    let start = -1;
    PAGES.forEach((p, i) => {
        if (typeof p.first === 'number' && p.first <= n) start = i;
    });
    if (start < 0) start = PAGES.findIndex((p) => p.first !== 'index');
    if (start < 0) return [];
    let end = start;
    while (end + 1 < PAGES.length && !(typeof PAGES[end + 1].first === 'number' && PAGES[end + 1].first > n)) end += 1;
    // A song whose number is above every scanned page (241+) is not in the scans.
    const last = Math.max(...PAGES.map((p) => (typeof p.first === 'number' ? p.first : 0)));
    if (n > last) return [];
    return PAGES.slice(start, end + 1).map((p) => p.id);
}

const lyricsOnly = (text) => text.split('\n').filter((l) => !/^\s*#/.test(l))
    .map((l) => l.replace(/\[[^\]]*\]/g, '').replace(/\s+/g, ' ').trim());

function thumbsFor(file) {
    const n = String(Number(file.slice(0, 3)));
    return fs.readdirSync(THUMBS).filter((f) => f.startsWith(n + '-') && /_akord-p\d+\.png$/.test(f)).sort();
}

function summary(file, state) {
    const n = Number(file.slice(0, 3));
    const text = fs.readFileSync(path.join(SONGS, file), 'utf8');
    const title = (text.match(/\{title:\s*([^}]*)\}/) || [])[1] || file;
    const lines = text.split('\n').filter((l) => l.trim() && !/^\s*[#{]/.test(l));
    const chorded = lines.filter((l) => /\[[^\]]+\]/.test(l)).length;
    return {n, file, title, lines: lines.length, chorded, unclear: /#\s*unclear/i.test(text),
            pinned: Boolean(state.pages[n]), checked: Boolean(state.checked[n]), note: state.notes[n] || ''};
}

function build(n) {
    return new Promise((resolve) => {
        execFile(process.execPath, [path.join(ROOT, 'scripts', 'build-songs.mjs'), String(n)], {cwd: ROOT, timeout: 300000},
            (err, stdout, stderr) => resolve({ok: !err, output: (stdout + stderr).trim().split('\n').slice(-12).join('\n')}));
    });
}

function parse(text) {
    try {
        const song = parseSong(text);
        return {ok: true, song};
    } catch (e) {
        if (e instanceof SongError) return {ok: false, error: e.message};
        throw e;
    }
}

const send = (res, code, body, type = 'application/json; charset=utf-8') => {
    res.writeHead(code, {'Content-Type': type, 'Cache-Control': 'no-store'});
    res.end(typeof body === 'string' || Buffer.isBuffer(body) ? body : JSON.stringify(body));
};
const readBody = (req) => new Promise((resolve, reject) => {
    let data = '';
    req.on('data', (c) => {
        data += c;
        if (data.length > 2e6) reject(new Error('too large'));
    });
    req.on('end', () => resolve(data ? JSON.parse(data) : {}));
});
const serveFile = (res, dir, name, type) => {
    const full = path.join(dir, path.basename(decodeURIComponent(name)));
    if (!fs.existsSync(full)) return send(res, 404, {error: 'not found'});
    send(res, 200, fs.readFileSync(full), type);
};

const server = http.createServer(async (req, res) => {
    try {
        const url = new URL(req.url, 'http://localhost');
        const p = url.pathname;
        if (p === '/') return send(res, 200, fs.readFileSync(path.join(path.dirname(fileURLToPath(import.meta.url)), 'index.html')), 'text/html; charset=utf-8');
        if (p.startsWith('/scan/')) return serveFile(res, path.join(DIR, 'scans', 'pages'), p.slice(6), 'image/jpeg');
        if (p.startsWith('/thumb/')) return serveFile(res, THUMBS, p.slice(7), 'image/png');
        if (p === '/api/songs') {
            const state = readState();
            return send(res, 200, {songs: songFiles().map((f) => summary(f, state)), pages: PAGES.map((x) => x.id)});
        }
        if (p === '/api/sing/status') return send(res, 200, {ready: singer.ready, voices: Object.keys(VOICES)});
        if (p === '/api/sing' && req.method === 'POST') {
            if (!singer.ready) return send(res, 503, {error: 'The speech engine or its SYNTH_* values in .env are missing.'});
            return send(res, 200, {lines: await singLines(await readBody(req))});
        }
        if (p.startsWith('/sung/')) return serveFile(res, path.join(SING_CACHE, 'sung'), p.slice(6), 'audio/wav');
        if (p === '/api/parse' && req.method === 'POST') return send(res, 200, parse((await readBody(req)).text || ''));
        const m = p.match(/^\/api\/song\/(\d+)$/);
        if (m) {
            const n = Number(m[1]);
            const file = fileFor(n);
            if (!file) return send(res, 404, {error: `no song ${n}`});
            const full = path.join(SONGS, file);
            if (req.method === 'GET') {
                const state = readState();
                const text = fs.readFileSync(full, 'utf8');
                return send(res, 200, {...summary(file, state), text, mtime: fs.statSync(full).mtimeMs,
                    pages: state.pages[n] || guessPages(n), guessed: !state.pages[n], thumbs: thumbsFor(file)});
            }
            if (req.method === 'PUT') {
                const body = await readBody(req);
                const old = fs.readFileSync(full, 'utf8');
                if (body.mtime && Math.abs(fs.statSync(full).mtimeMs - body.mtime) > 1)
                    return send(res, 409, {error: 'The file changed on disk since you opened it. Reload the song first.'});
                const text = body.text.endsWith('\n') ? body.text : body.text + '\n';
                const parsed = parse(text);
                if (!parsed.ok) return send(res, 422, {error: parsed.error});
                const a = lyricsOnly(old), b = lyricsOnly(text);
                const changed = [];
                for (let i = 0; i < Math.max(a.length, b.length); i++) if (a[i] !== b[i]) changed.push({line: i + 1, old: a[i] ?? '', new: b[i] ?? ''});
                if (changed.length && !body.lyricsOk) return send(res, 428, {error: 'lyrics changed', changed: changed.slice(0, 20), count: changed.length});
                if (text === old) return send(res, 200, {saved: false, build: {ok: true, output: 'No changes.'}, mtime: fs.statSync(full).mtimeMs});
                fs.writeFileSync(full, text);
                const result = await build(n);
                return send(res, 200, {saved: true, build: result, mtime: fs.statSync(full).mtimeMs});
            }
        }
        const s = p.match(/^\/api\/state\/(\d+)$/);
        if (s && req.method === 'POST') {
            const n = Number(s[1]);
            const body = await readBody(req);
            const state = readState();
            if ('pages' in body) {
                if (body.pages && body.pages.length) state.pages[n] = body.pages.filter((x) => PAGES.some((pg) => pg.id === x));
                else delete state.pages[n];
            }
            if ('checked' in body) {
                if (body.checked) state.checked[n] = new Date().toISOString();
                else delete state.checked[n];
            }
            if ('note' in body) {
                if (body.note) state.notes[n] = body.note;
                else delete state.notes[n];
            }
            writeState(state);
            return send(res, 200, {ok: true, pages: state.pages[n] || guessPages(n), guessed: !state.pages[n]});
        }
        send(res, 404, {error: 'not found'});
    } catch (e) {
        send(res, 500, {error: String(e && e.message || e)});
    }
});

server.listen(PORT, '127.0.0.1', () => console.log(`Scan review: http://localhost:${PORT}/  (state in ${path.relative(ROOT, STATE)})`));
