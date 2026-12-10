// n8n Code node: "Build cards" (mode: Run Once for All Items)
// Joins artists/songs/genres/occasions into one text "card" per record.
// MUST stay in sync with scripts/build_chunks.py  (run: python3 scripts/build_chunks.py --check-js)

const kb = {
  artists: $('Fetch artists.json').first().json.artists,
  songs: $('Fetch songs.json').first().json.songs,
  genres: $('Fetch genres.json').first().json.genres,
  occasions: $('Fetch occasions.json').first().json.occasions,
};
const MAX_CARD_CHARS = 3000; // keep below the Text Splitter chunk size (3000) so a card is never split

const A = Object.fromEntries(kb.artists.map(a => [a.id, a]));
const G = Object.fromEntries(kb.genres.map(g => [g.id, g]));
const O = Object.fromEntries(kb.occasions.map(o => [o.id, o]));
const join = (xs) => xs.join(', ');

// --- referential integrity: fail loudly rather than ingest broken citations
const errs = [];
for (const s of kb.songs) {
  if (!A[s.artist_id]) errs.push(`${s.id}: unknown artist ${s.artist_id}`);
  for (const g of s.genre_ids) if (!G[g]) errs.push(`${s.id}: unknown genre ${g}`);
  for (const o of s.suitable_occasion_ids) if (!O[o]) errs.push(`${s.id}: unknown occasion ${o}`);
}
for (const a of kb.artists) for (const r of a.related_artist_ids) if (!A[r]) errs.push(`${a.id}: unknown related artist ${r}`);
if (errs.length) throw new Error('KB validation failed: ' + errs.join(' | '));

function ancestors(gid) {
  const out = []; let p = G[gid].parent_genre_id;
  while (p) { out.push(G[p].name); p = G[p].parent_genre_id; }
  return out;
}

const chunks = [];
// ---- songs
for (const s of kb.songs) {
  const a = A[s.artist_id];
  const gnames = s.genre_ids.map(g => G[g].name);
  const parents = [];
  for (const g of s.genre_ids) for (const n of ancestors(g)) if (!parents.includes(n) && !gnames.includes(n)) parents.push(n);
  const lines = [];
  const credit = s.credited_as || a.name;
  lines.push(`SONG: ${s.title} by ${credit}`);
  lines.push(`Artist: ${a.name} (${a.country}).`);
  if (s.album) lines.push(`Album: ${s.album}` + (s.year ? ` (${s.year}).` : '.'));
  else if (s.year) lines.push(`Released: ${s.year}.`);
  if (s.language) lines.push(`Language: ${s.language}.`);
  lines.push(`Genres: ${join(gnames)}.` + (parents.length ? ` (Broader: ${join(parents)}.)` : ''));
  lines.push(`Moods: ${join(s.moods)}.`);
  lines.push(`Curated ratings (1-10, subjective): energy ${s.energy}, danceability ${s.danceability}, tempo feel ${s.tempo_feel}.`);
  lines.push(`Suitable for: ${join(s.suitable_occasion_ids.map(o => O[o].occasion))}.`);
  const rel = a.related_artist_ids.map(r => A[r].name).slice(0, 4);
  if (rel.length) lines.push(`Similar artists: ${join(rel)}.`);
  lines.push('Explicit lyrics: ' + (s.explicit === true ? 'yes' : s.explicit === false ? 'no' : 'unknown') + '.');
  lines.push(`About the artist: ${a.bio}`);
  if (s.notes) lines.push(`Note: ${s.notes}`);
  lines.push(`[song_id=${s.id} artist_id=${a.id} source=songs.json]`);
  const record = Object.assign({}, s, { artist_name: a.name, artist_country: a.country });
  chunks.push({ id: s.id, text: lines.join('\n'), metadata: {
    doc_type: 'song', source_file: 'songs.json', record_id: s.id, song_id: s.id, artist_id: a.id, occasion_id: '',
    title: s.title, artist_name: a.name, energy: s.energy, record } });
}
// ---- artists
const byArtist = {};
for (const s of kb.songs) (byArtist[s.artist_id] = byArtist[s.artist_id] || []).push(s);
for (const a of kb.artists) {
  const ay = a.active_years || {};
  const span = (ay.from && ay.to) ? `${ay.from}-${ay.to}` : ay.from ? `${ay.from}-present` : 'unknown';
  const tr = (byArtist[a.id] || []).map(s => `${s.title} [${s.id}]`);
  const lines = [
    `ARTIST: ${a.name} (${a.country}), active ${span}.`,
    `Genres: ${join(a.genre_ids.map(g => G[g].name))}.`,
    `Related artists: ${join(a.related_artist_ids.map(r => A[r].name)) || 'none listed'}.`,
    `Bio: ${a.bio}`,
    'Tracks in this knowledge base: ' + (join(tr) || 'none') + '.',
    `[artist_id=${a.id} source=artists.json]`];
  chunks.push({ id: a.id, text: lines.join('\n'), metadata: {
    doc_type: 'artist', source_file: 'artists.json', record_id: a.id, song_id: '', artist_id: a.id, occasion_id: '',
    title: '', artist_name: a.name, energy: 0, record: a } });
}
// ---- genres
for (const g of kb.genres) {
  const tr = kb.songs.filter(s => s.genre_ids.includes(g.id));
  const parent = g.parent_genre_id ? G[g.parent_genre_id].name : 'none (top level)';
  const lines = [
    `GENRE: ${g.name}. Parent genre: ${parent}.`,
    `Description: ${g.description}`,
    `Typical moods: ${join(g.typical_moods)}. Typical energy range: ${g.energy_range.min}-${g.energy_range.max} (curated).`,
    `Example tracks in this knowledge base (${tr.length} total): ` + (join(tr.slice(0, 6).map(s => `${s.title} [${s.id}]`)) || 'none') + '.',
    `[genre_id=${g.id} source=genres.json]`];
  chunks.push({ id: g.id, text: lines.join('\n'), metadata: {
    doc_type: 'genre', source_file: 'genres.json', record_id: g.id, song_id: '', artist_id: '', occasion_id: '',
    title: g.name, artist_name: '', energy: 0, record: g } });
}
// ---- occasions (playlist rules)
for (const o of kb.occasions) {
  const el = o.ideal_length;
  const lines = [
    `OCCASION RULE: ${o.occasion}.`,
    `Also known as: ${join(o.aliases)}.`,
    `Description: ${o.description}`,
    `Target moods: ${join(o.target_moods)}. Avoid moods: ${join(o.excluded_moods) || 'none'}.`,
    `Energy range ${o.energy_range.min}-${o.energy_range.max}; target energy curve: ${o.energy_curve.join('-')}; minimum danceability ${o.min_danceability}.`,
    `Preferred genres: ${join(o.preferred_genre_ids.map(g => G[g].name))}.`,
    `Excluded genres: ${join(o.excluded_genre_ids.map(g => G[g].name)) || 'none'}.`,
    `Ideal length: ${el.min_tracks}-${el.max_tracks} tracks (about ${el.approx_minutes_assuming_4min_tracks[0]}-${el.approx_minutes_assuming_4min_tracks[1]} minutes); max ${o.max_tracks_per_artist} tracks per artist.`,
    'Sequencing rules: ' + o.sequencing_rules.join(' '),
    `[occasion_id=${o.id} source=occasions.json]`];
  chunks.push({ id: o.id, text: lines.join('\n'), metadata: {
    doc_type: 'occasion', source_file: 'occasions.json', record_id: o.id, song_id: '', artist_id: '', occasion_id: o.id,
    title: o.occasion, artist_name: '', energy: 0, record: o } });
}
for (const c of chunks) if (c.text.length > MAX_CARD_CHARS) throw new Error(`card ${c.id} too long (${c.text.length})`);

// n8n: one output item per chunk -> Default Data Loader (text = {{ $json.text }}) -> Vector Store
return chunks.map(c => ({ json: c }));
