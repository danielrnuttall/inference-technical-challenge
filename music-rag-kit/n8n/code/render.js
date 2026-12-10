// n8n Code node: "Validate & render" (Run Once for All Items)
// Grounding guard: every track the LLM returns is re-looked-up in the retrieved candidates by song_id.
// Unknown ids are rejected (and reported); title/artist/album/source are always taken from the KB record, never from LLM text.
const p = $('Filter, rerank & assemble').first().json;
let raw = $input.first().json;
raw = raw.output ?? raw.text ?? raw.response ?? raw;
if (typeof raw === 'string') { try { raw = JSON.parse(raw); } catch (e) { raw = {}; } }
if (raw && raw.output && typeof raw.output === 'object') raw = raw.output;

const byId = Object.fromEntries(p.candidates.map(c => [c.id, c]));
const cap = p.rule.max_tracks_per_artist || 2;
const picked = [], rejected = [], perArtist = {}, seen = new Set();
for (const t of (Array.isArray(raw.tracks) ? raw.tracks : [])) {
  const id = String(t.song_id || '').trim();
  const rec = byId[id];
  if (!rec) { rejected.push({ song_id: id, reason: 'id not in retrieved candidates (hallucination guard)' }); continue; }
  if (seen.has(id)) continue;
  perArtist[rec.artist_id] = (perArtist[rec.artist_id] || 0) + 1;
  if (perArtist[rec.artist_id] > cap) { rejected.push({ song_id: id, reason: `artist cap (${cap}) exceeded` }); continue; }
  seen.add(id);
  picked.push({ rec, reason: String(t.reason || '').replace(/\|/g, '/').slice(0, 220), role: String(t.energy_role || '') });
}
let fallback = false;
if (picked.length === 0) {           // deterministic fallback: top-scored candidates
  fallback = true;
  for (const c of p.candidates.slice(0, p.target_length)) {
    perArtist[c.artist_id] = (perArtist[c.artist_id] || 0) + 1;
    if (perArtist[c.artist_id] > cap) continue;
    picked.push({ rec: c, reason: 'Top-ranked candidate for this occasion (fallback ordering).', role: '' });
  }
}
const esc = (s) => String(s).replace(/\|/g, '/');
const rows = picked.map((x, i) => `| ${i + 1} | ${esc(x.rec.title)} | ${esc(x.rec.credited_as || x.rec.artist_name)} | ${x.rec.album ? esc(x.rec.album) : '-'}${x.rec.year ? ' (' + x.rec.year + ')' : ''} | ${x.rec.energy} | ${esc(x.reason)} | \`songs.json#${x.rec.id}\`${x.rec._sim !== null && x.rec._sim !== undefined ? ' (sim ' + x.rec._sim + ')' : ''} |`);
const it = p.intent;
const interp = `occasion **${p.rule.occasion}**` + ` · energy ${p.energy_window[0]}-${p.energy_window[1]}` + (it.moods.length ? ` · moods: ${it.moods.join(', ')}` : '') +
  (it.exclude_artists.length ? ` · excluding: ${it.exclude_artists.join(', ')}` : '') + (it.family_friendly ? ' · family-friendly only' : '') + (it.is_followup ? ` · follow-up (${it.change_summary || 'refinement'})` : '');
const md = [
  `### 🎧 ${raw.playlist_title || p.rule.occasion + ' playlist'}`,
  raw.summary ? `_${raw.summary}_` : '',
  '',
  `**Interpreted as:** ${interp}`,
  `**Rule used:** \`${p.rule_source}\` (${p.rule_match})`,
  '',
  '| # | Track | Artist | Album (year) | Energy | Why it fits | Source |',
  '|---|---|---|---|---|---|---|',
  ...rows,
  '',
  raw.sequencing_notes ? `**Sequencing:** ${raw.sequencing_notes}` : '',
  `**Grounding check:** ${picked.length} tracks verified against retrieved records; ${rejected.length} rejected id(s)${fallback ? '; fallback ordering used' : ''}. ` +
    `Retrieved ${p.stats.retrieved_songs} → ${p.stats.after_filters} after filters → ${p.stats.offered_to_llm} candidates.` + (p.relaxed.length ? ` Relaxed: ${p.relaxed.join('; ')}.` : ''),
  Array.isArray(raw.follow_up_suggestions) && raw.follow_up_suggestions.length ? `**Try next:** ${raw.follow_up_suggestions.slice(0, 3).map(s => '"' + s + '"').join(' · ')}` : '',
].filter(l => l !== undefined).join('\n');

const playlist = {
  title: raw.playlist_title || '', occasion_id: p.rule.id, intent: it,
  rule: { id: p.rule.id, source: p.rule_source, match: p.rule_match },
  tracks: picked.map((x, i) => ({ position: i + 1, song_id: x.rec.id, title: x.rec.title, artist: x.rec.credited_as || x.rec.artist_name, artist_id: x.rec.artist_id,
    album: x.rec.album || null, year: x.rec.year || null, energy: x.rec.energy, reason: x.reason, source: `songs.json#${x.rec.id}`, similarity: x.rec._sim ?? null })),
  grounding: { verified: picked.length, rejected, fallback, stats: p.stats, relaxed: p.relaxed },
};
const memory_summary = `Playlist "${playlist.title}" for ${p.rule.id} with ${picked.length} tracks: ` +
  picked.map(x => `${x.rec.id} ${x.rec.title} - ${x.rec.artist_name}`).join('; ') + `.\nINTENT_JSON: ${p.intent_json}`;
return [{ json: { output: md, playlist, memory_summary } }];
