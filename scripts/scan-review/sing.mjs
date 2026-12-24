// Sung lines in a real Bulgarian voice for the review page's player.
//
// 1. speak: the Larus Synth engine (a Linux x86-64 binary, run offline in an amd64 container) reads
//    each lyric line aloud and logs every phoneme with its length in milliseconds.
// 2. sing: rubberband retunes each syllable to its note (pitch map, formants kept), then stretches
//    the vowels onto the beats (time map), consonants keeping about their spoken length.
//
// The engine and its activation are not in this repository: SYNTH_ENGINE_DIR (default
// ~/project/synth-copy/engine), SYNTH_EGN, SYNTH_ACTIVATION and SYNTH_CONFIGURATION come from .env.
// Results are cached by content hash, so a line is spoken once and sung once per tune.
//
//   node scripts/scan-review/sing.mjs test     # writes and plays one sung test line
import {execFile} from 'node:child_process';
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {promisify} from 'node:util';

const run = promisify(execFile);
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');

function readEnv() {
    const env = {};
    const file = path.join(ROOT, '.env');
    if (!fs.existsSync(file)) return env;
    for (const line of fs.readFileSync(file, 'utf8').split('\n')) {
        const m = /^\s*(SYNTH_[A-Z_]+)\s*=\s*(.*?)\s*$/.exec(line);
        if (m) env[m[1]] = m[2].replace(/^(['"])(.*)\1$/, '$2');
    }
    return env;
}

export const VOICES = {gergana: 'gergana.nvce', sasho: 'sasho.nvce', hrisi: 'hrisi.nvce', hrisiRF: 'hrisiRF.nvce'};
// Engine phoneme codes of the vowels (unstressed and stressed): а 8/2, ъ 33/5, о 22/4, у 27/6, е 13/3, и 16/7.
const VOWEL_IDS = new Set([8, 2, 33, 5, 22, 4, 27, 6, 13, 3, 16, 7]);
const PAUSE = 0;

/** Text the engine should read: letters and punctuation only (no "/2", "x2", chord rows). */
export function speakable(text) {
    return text.replace(/\s\/\s*\d+.*$/, '').replace(/[^\p{L}\s,.!?;:—–-]/gu, ' ').replace(/\s+/g, ' ').trim();
}

const hash = (x) => crypto.createHash('sha256').update(JSON.stringify(x)).digest('hex').slice(0, 20);

export function createSinger(cacheDir) {
    const env = readEnv();
    const engineDir = env.SYNTH_ENGINE_DIR || path.join(os.homedir(), 'project/synth-copy/engine');
    const spokenDir = path.join(cacheDir, 'spoken'), sungDir = path.join(cacheDir, 'sung');
    fs.mkdirSync(spokenDir, {recursive: true});
    fs.mkdirSync(sungDir, {recursive: true});
    const ready = Boolean(env.SYNTH_EGN && env.SYNTH_ACTIVATION && env.SYNTH_CONFIGURATION && fs.existsSync(path.join(engineDir, 'speak')));
    let queue = Promise.resolve();

    // Reads lines aloud (one container for all of them); returns {wav, phones} per line.
    async function speak(texts, voice, speedTenths = 8) {
        const spf = Math.round(256 * 10 / speedTenths);
        const jobs = texts.map((text) => {
            const id = hash(['speak', 1, text, voice, spf]);
            return {text, id, wav: path.join(spokenDir, id + '.wav'), json: path.join(spokenDir, id + '.json')};
        });
        const todo = jobs.filter((j) => !fs.existsSync(j.json));
        if (todo.length) {
            const work = fs.mkdtempSync(path.join(spokenDir, 'job-'));
            todo.forEach((j, i) => fs.writeFileSync(path.join(work, `${i}.txt`), j.text + '\n'));
            const script = todo.map((j, i) =>
                `./speak --EGN "$SYNTH_EGN" --activation "$SYNTH_ACTIVATION" --configuration "$SYNTH_CONFIGURATION" ` +
                `--samples-per-frame ${spf} --voice ${VOICES[voice]} /work/${i}.txt /work/${i}.wav > /work/${i}.log 2>&1`).join('; ');
            // the engine runs with no network; credentials are passed by name from this process's environment
            await (queue = queue.then(() => run('docker', ['run', '--rm', '--platform', 'linux/amd64', '--network', 'none',
                '-v', `${engineDir}:/opt/synth-engine:ro`, '-v', `${work}:/work`, '-w', '/opt/synth-engine',
                '-e', 'SYNTH_EGN', '-e', 'SYNTH_ACTIVATION', '-e', 'SYNTH_CONFIGURATION',
                'debian:bookworm-slim', 'sh', '-c', script],
            {env: {...process.env, SYNTH_EGN: env.SYNTH_EGN, SYNTH_ACTIVATION: env.SYNTH_ACTIVATION,
                SYNTH_CONFIGURATION: env.SYNTH_CONFIGURATION}, timeout: 120000}).catch((e) => e)));
            todo.forEach((j, i) => {
                const log = fs.existsSync(path.join(work, `${i}.log`)) ? fs.readFileSync(path.join(work, `${i}.log`), 'utf8') : '';
                const phones = [...log.matchAll(/^Phon=(\d+), len=(\d+)/gm)].map((m) => ({id: Number(m[1]), ms: Number(m[2])}));
                const out = path.join(work, `${i}.wav`);
                if (phones.length && fs.existsSync(out)) {
                    fs.renameSync(out, j.wav);
                    fs.writeFileSync(j.json, JSON.stringify({text: j.text, voice, spf, phones}));
                }
            });
            fs.rmSync(work, {recursive: true, force: true}); // our own temporary job folder
        }
        return jobs.map((j) => (fs.existsSync(j.json) ? {wav: j.wav, ...JSON.parse(fs.readFileSync(j.json, 'utf8'))} : null));
    }

    /**
     * notes: [{t, d, midi}] per syllable, seconds from the first syllable. Returns {file, preroll}:
     * the sung WAV starts `preroll` seconds before the first syllable.
     */
    async function sing(spoken, notes, opts = {}) {
        const preroll = 0.4;
        const id = hash(['sing', 4, spoken.wav, notes, opts]);
        const file = path.join(sungDir, id + '.wav');
        if (fs.existsSync(file)) return {file, preroll};
        const {rate, samples} = readWav(spoken.wav);
        const phones = spoken.phones;
        let acc = 0;
        for (const p of phones) { p.s = Math.round(acc * rate / 1000); acc += p.ms; p.e = Math.round(acc * rate / 1000); }
        const vowels = phones.map((p, i) => (VOWEL_IDS.has(p.id) ? i : -1)).filter((i) => i >= 0);
        if (vowels.length !== notes.length) throw new Error(`${vowels.length} vowels spoken, ${notes.length} notes`);

        // ---- target length of every phone ----
        const tgt = phones.map((p) => p.ms / 1000);
        const squeeze = (from, to, room) => { // phones [from, to) share `room` seconds at most
            for (let i = from; i < to; i++) if (phones[i].id === PAUSE) tgt[i] = Math.min(tgt[i], 0.04);
            let sum = 0; for (let i = from; i < to; i++) sum += tgt[i];
            if (sum > room) for (let i = from; i < to; i++) tgt[i] *= room / sum;
            sum = 0; for (let i = from; i < to; i++) sum += tgt[i];
            return sum;
        };
        squeeze(0, vowels[0], preroll * 0.9);
        let headLen = 0; for (let i = 0; i < vowels[0]; i++) headLen += tgt[i];
        for (let k = 0; k < vowels.length; k++) {
            const v = vowels[k], last = k === vowels.length - 1;
            const gap = last ? notes[k].d : notes[k + 1].t - notes[k].t;
            const next = last ? phones.length : vowels[k + 1];
            const consonants = squeeze(v + 1, next, gap * (last ? 0.35 : 0.45));
            tgt[v] = Math.max(0.03, gap - consonants);
        }
        // timeline: first vowel at preroll + notes[0].t
        const startPad = preroll + notes[0].t - headLen;
        const anchors = [[0, Math.round(startPad * rate)]];
        let tt = startPad;
        phones.forEach((p, i) => { tt += tgt[i]; anchors.push([p.e, Math.round(tt * rate)]); });
        const total = tt + 0.05;

        // ---- TD-PSOLA: one pitch period at a time, laid at the note's period on the beat timeline ----
        const hop = Math.round(rate * 0.005);
        const f0 = yin(samples, rate, hop);
        const marks = pitchMarks(samples, f0, rate, hop);
        // syllable k owns the source from its onset consonant (the one right before its vowel)
        const ownerAt = (s) => {
            let k = 0;
            while (k + 1 < vowels.length && s >= phones[Math.max(vowels[k] + 1, vowels[k + 1] - 1)].s) k++;
            return k;
        };
        // each syllable's own mean pitch, so a little of the spoken melody survives around the note
        const meanLog = vowels.map((v) => {
            const fs0 = []; for (let f = Math.floor(phones[v].s / hop); f < phones[v].e / hop; f++) if (f0[f] > 0) fs0.push(Math.log2(f0[f]));
            return fs0.length ? fs0.reduce((x, y) => x + y) / fs0.length : null;
        });
        // the octave that puts the tune nearest this voice's speaking pitch (the key stays the chords')
        const octave = Number.isFinite(opts.octave) ? opts.octave : octaveFor(speakingMidi(spoken.wav), notes.map((n) => n.midi));
        const invmap = (t) => { // target sample -> source sample
            let lo = 0, hi = anchors.length - 1;
            if (t <= anchors[0][1]) return 0;
            if (t >= anchors[hi][1]) return anchors[hi][0];
            while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (anchors[mid][1] <= t) lo = mid; else hi = mid; }
            const [s0, t0] = anchors[lo], [s1, t1] = anchors[hi];
            return t1 === t0 ? s1 : s0 + ((t - t0) / (t1 - t0)) * (s1 - s0);
        };
        const N = Math.ceil(total * rate);
        const out = new Float32Array(N), wsum = new Float32Array(N);
        let t = 0, logF = null, mi = 0;
        while (t < N) {
            const s = invmap(t);
            while (mi + 1 < marks.length && Math.abs(marks[mi + 1].pos - s) <= Math.abs(marks[mi].pos - s)) mi++;
            while (mi > 0 && Math.abs(marks[mi - 1].pos - s) < Math.abs(marks[mi].pos - s)) mi--;
            const m = marks[mi];
            let step;
            if (m.voiced) {
                const k = ownerAt(s), n = notes[k], into = t / rate - (preroll + n.t);
                let cents = 0;
                if (n.d > 0.4 && into > 0.18) cents = 28 * Math.sin(2 * Math.PI * 5.4 * (into - 0.18)) * Math.min(1, (into - 0.18) / 0.25);
                const f = Math.floor(s / hop), nat = f0[f] > 0 && meanLog[k] !== null ? Math.log2(f0[f]) - meanLog[k] : 0;
                const want = Math.log2(440) + (n.midi + octave - 69) / 12 + cents / 1200 + 0.12 * nat;
                logF = logF === null ? want : logF + (want - logF) * Math.min(1, (m.T / rate) / 0.03); // ~30 ms glide
                step = rate / 2 ** logF;
            } else step = hop;
            const L = m.T, gain = m.voiced && step > L ? step / L : 1;
            for (let j = -L; j <= L; j++) {
                const o = Math.round(t) + j, src = m.pos + j;
                if (o < 0 || o >= N || src < 0 || src >= samples.length) continue;
                const w = 0.5 + 0.5 * Math.cos(Math.PI * j / L);
                out[o] += w * gain * samples[src]; wsum[o] += w;
            }
            t += step;
        }
        let peak = 0;
        for (let i = 0; i < N; i++) { out[i] /= Math.max(wsum[i], 1); peak = Math.max(peak, Math.abs(out[i])); }
        const fade = Math.round(rate * 0.03);
        for (let i = 0; i < fade && i < N; i++) out[N - 1 - i] *= i / fade;
        const scale = peak ? Math.min(1, 26000 / peak) : 1;
        writeWav(file + '.part', rate, Int16Array.from(out, (x) => Math.round(x * scale)));
        fs.renameSync(file + '.part', file);
        return {file, preroll};
    }

    return {ready, engineDir, speak, sing};
}

// ---- WAV and pitch helpers ----
export function readWav(file) {
    const b = fs.readFileSync(file);
    let off = 12, rate = 24000, data = null, bits = 16, channels = 1;
    while (off + 8 <= b.length) {
        const id = b.toString('ascii', off, off + 4), size = b.readUInt32LE(off + 4);
        if (id === 'fmt ') { channels = b.readUInt16LE(off + 10); rate = b.readUInt32LE(off + 12); bits = b.readUInt16LE(off + 22); }
        if (id === 'data') { data = b.subarray(off + 8, off + 8 + size); break; }
        off += 8 + size + (size & 1);
    }
    if (!data) throw new Error('no WAV data in ' + file);
    let samples;
    if (bits === 16) samples = new Int16Array(data.buffer.slice(data.byteOffset, data.byteOffset + data.length - (data.length % 2)));
    else if (bits === 32) { // rubberband may write float
        const f = new Float32Array(data.buffer.slice(data.byteOffset, data.byteOffset + data.length - (data.length % 4)));
        samples = Int16Array.from(f, (x) => Math.max(-32768, Math.min(32767, Math.round(x * 32767))));
    } else throw new Error(`unsupported WAV (${bits} bit)`);
    if (channels > 1) samples = samples.filter((_, i) => i % channels === 0);
    return {rate, samples};
}
export function writeWav(file, rate, samples) {
    const h = Buffer.alloc(44);
    h.write('RIFF', 0); h.writeUInt32LE(36 + samples.length * 2, 4); h.write('WAVEfmt ', 8);
    h.writeUInt32LE(16, 16); h.writeUInt16LE(1, 20); h.writeUInt16LE(1, 22); h.writeUInt32LE(rate, 24);
    h.writeUInt32LE(rate * 2, 28); h.writeUInt16LE(2, 32); h.writeUInt16LE(16, 34); h.write('data', 36);
    h.writeUInt32LE(samples.length * 2, 40);
    fs.writeFileSync(file, Buffer.concat([h, Buffer.from(samples.buffer, samples.byteOffset, samples.length * 2)]));
}
// The voice's speaking pitch (median, as a MIDI number), and the octave that puts a tune nearest it
// (a little above, as singing is); shifting by whole octaves keeps the tune in the chords' key.
export function speakingMidi(wav) {
    const {rate, samples} = readWav(wav), f0 = yin(samples, rate, Math.round(rate * 0.005));
    const v = [...f0].filter((x) => x > 0).sort((a, b) => a - b);
    return v.length ? 69 + 12 * Math.log2(v[v.length >> 1] / 440) : 55;
}
export const octaveFor = (speakMidi, midis) => 12 * Math.round((speakMidi + 4 - midis.reduce((a, b) => a + b, 0) / Math.max(1, midis.length)) / 12);

// Pitch marks: one per period on the waveform's peaks where voiced, every `hop` where not.
export function pitchMarks(samples, f0, rate, hop) {
    const lp = new Float32Array(samples.length);
    let y = 0; for (let i = 0; i < samples.length; i++) { y += 0.2 * (samples[i] - y); lp[i] = y; }
    const marks = [];
    let pos = 0, prevVoiced = false;
    while (pos < samples.length) {
        const f = Math.min(f0.length - 1, Math.floor(pos / hop));
        if (f0[f] > 0) {
            const T = Math.round(rate / f0[f]);
            let from, to;
            if (!prevVoiced) { from = pos; to = pos + T; } else { from = pos + Math.round(T * 0.75); to = pos + Math.round(T * 1.25); }
            let best = Math.min(from, samples.length - 1);
            for (let i = from; i < to && i < samples.length; i++) if (lp[i] > lp[best]) best = i;
            if (best <= pos && prevVoiced) best = pos + T;
            marks.push({pos: best, T, voiced: true});
            pos = best; prevVoiced = true;
            if (!prevVoiced) pos += 1;
        } else {
            marks.push({pos, T: hop, voiced: false});
            pos += hop; prevVoiced = false;
        }
    }
    return marks;
}

// YIN pitch tracker: f0 in Hz per hop, 0 where unvoiced.
export function yin(samples, rate, hop, lo = 70, hi = 500) {
    const W = Math.round(rate * 0.025), minLag = Math.floor(rate / hi), maxLag = Math.ceil(rate / lo);
    const x = Float32Array.from(samples, (v) => v / 32768);
    const out = new Float32Array(Math.ceil(samples.length / hop));
    const d = new Float32Array(maxLag + 2);
    for (let f = 0; f < out.length; f++) {
        const s = f * hop;
        if (s + W + maxLag >= x.length) break;
        let energy = 0; for (let i = 0; i < W; i++) energy += x[s + i] * x[s + i];
        if (energy / W < 1e-5) continue;
        let run = 0, best = -1;
        d[0] = 1;
        for (let tau = 1; tau <= maxLag; tau++) {
            let sum = 0;
            for (let i = 0; i < W; i++) { const q = x[s + i] - x[s + i + tau]; sum += q * q; }
            run += sum;
            d[tau] = run ? (sum * tau) / run : 1;
            if (tau >= minLag && best < 0 && d[tau] < 0.15) {
                while (tau + 1 <= maxLag) { // walk to the local minimum
                    let s2 = 0; for (let i = 0; i < W; i++) { const q = x[s + i] - x[s + i + tau + 1]; s2 += q * q; }
                    const r2 = run + s2, dn = (s2 * (tau + 1)) / r2;
                    if (dn >= d[tau]) break;
                    tau++; run = r2; d[tau] = dn;
                }
                best = tau; break;
            }
        }
        if (best > 0) {
            const a = d[best - 1] ?? d[best], b = d[best], c = d[best + 1] ?? d[best];
            const den = a - 2 * b + c, shift = den ? 0.5 * (a - c) / den : 0;
            out[f] = rate / (best + (Math.abs(shift) < 1 ? shift : 0));
        }
    }
    for (let f = 1; f + 1 < out.length; f++) { // drop single-frame octave slips
        const [p, c, n] = [out[f - 1], out[f], out[f + 1]];
        if (c && p && n && Math.abs(Math.log2(c / ((p + n) / 2))) > 0.6) out[f] = (p + n) / 2;
    }
    return out;
}

if (process.argv[2] === 'test') {
    const singer = createSinger(process.argv[3] || path.join(os.tmpdir(), 'pesni-sing-test'));
    if (!singer.ready) { console.error('engine or SYNTH_* values missing'); process.exit(1); }
    const text = 'Мир като река, любов като планина.';
    const [spoken] = await singer.speak([text], 'gergana');
    // the review page's guessed tune for this line, one syllable per eighth at 72 bpm
    const midis = [62, 64, 66, 67, 66, 69, 67, 66, 69, 69, 67, 66], e = 30 / 72;
    const notes = midis.map((m, i) => ({t: i * e, d: i === midis.length - 1 ? 3 * e : e, midi: m}));
    const {file} = await singer.sing(spoken, notes);
    console.log(file);
    await run('afplay', [file]);
}
