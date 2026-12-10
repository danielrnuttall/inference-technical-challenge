// Helper for `build_chunks.py --check-js`: runs n8n/code/build_cards.js outside n8n with a stubbed $().
const fs = require('fs'), path = require('path');
const [,, jsFile, kbDir] = process.argv;
const read = f => JSON.parse(fs.readFileSync(path.join(kbDir, f), 'utf8'));
const docs = { 'Fetch artists.json': read('artists.json'), 'Fetch songs.json': read('songs.json'),
               'Fetch genres.json': read('genres.json'), 'Fetch occasions.json': read('occasions.json') };
const $ = (name) => ({ first: () => ({ json: docs[name] }) });
const fn = new Function('$', fs.readFileSync(jsFile, 'utf8'));
process.stdout.write(JSON.stringify(fn($).map(x => x.json)));
