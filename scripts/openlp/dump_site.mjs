#!/usr/bin/env node
// Print every site song (all books) as JSON with its parsed sections, for scripts/openlp/update_db.py.
// Extra .cho files given as arguments (songs kept outside the site) come last, as book "extra".
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {parseSong} from '../songs/lib.mjs';
import {BOOKS} from '../songs/books.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const out = [];
for (const book of BOOKS) {
    const dir = path.join(ROOT, book.songs);
    for (const file of fs.readdirSync(dir).filter((f) => /^\d+-.*\.cho$/.test(f)).sort()) {
        const song = parseSong(fs.readFileSync(path.join(dir, file), 'utf8'));
        out.push({book: book.id, number: parseInt(file, 10), file: path.join(book.songs, file), title: song.title, sections: song.sections});
    }
}
for (const file of process.argv.slice(2)) {
    const song = parseSong(fs.readFileSync(file, 'utf8'));
    out.push({book: 'extra', number: 0, file: path.relative(ROOT, path.resolve(file)), title: song.title, sections: song.sections});
}
process.stdout.write(JSON.stringify(out));
