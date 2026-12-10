// n8n Code node: "Filter, rerank & assemble context" (Run Once for All Items)
// Input: song documents from the vector store (ordered by semantic similarity).
// 1) hard filters from intent + occasion rules  2) rule-based rerank  3) per-artist cap  4) build grounded context
const p = $('Pick occasion rule').first().json;
const { intent, rule } = p;
const hits = $input.all().map(i => i.json).filter(j => j.document && j.document.metadata && j.document.metadata.doc_type === 'song');
const parse = (r) => typeof r === 'string' ? JSON.parse(r) : r;
const songs = hits.map((h, rank) => ({ rank, sim: typeof h.score === 'number' ? Math.round(h.score * 1000) / 1000 : null, rec: parse(h.document.metadata.record) }));
const N = songs.length;

const eMin = intent.energy_min || rule.energy_range.min;
const eMax = intent.energy_max || rule.energy_range.max;
const targetLen = intent.length_tracks || Math.round((rule.ideal_length.min_tracks + rule.ideal_length.max_tracks) / 2);
const want = Math.min(45, Math.max(targetLen * 2, 20));            // candidates offered to the LLM
const excludedGenres = new Set([...(rule.excluded_genre_ids || []), ...intent.exclude_genre_ids]);
const preferredGenres = new Set([...(rule.preferred_genre_ids || []), ...intent.preferred_genre_ids]);
const moodsWanted = new Set([...(rule.target_moods || []), ...intent.moods]);
const moodsAvoid = new Set(rule.excluded_moods || []);
const lc = (s) => String(s || '').toLowerCase();
const exA = intent.exclude_artists.map(lc);
const incA = intent.include_artists.map(lc);
const userGenres = new Set(intent.preferred_genre_ids);
const nameHit = (list, rec) => list.some(n => lc(rec.artist_name).includes(n) || n.includes(lc(rec.artist_name)) || lc(rec.title).includes(n));

const LANG_NAMES = { en: 'english', fr: 'french', it: 'italian', pt: 'portuguese', xh: 'xhosa', zu: 'zulu', es: 'spanish' };
const langPref = lc(intent.language_preference);
const langHit = (r) => {
  if (!langPref) return false;
  const ln = LANG_NAMES[r.language] || '';
  const country = lc(r.artist_country);
  return (ln && langPref.includes(ln)) || (country && (langPref.includes(country) || country.includes(langPref)));
};

function passes(rec, relax) {
  if (nameHit(exA, rec)) return false;                                   // never relaxed: explicit user exclusion
  if (intent.exclude_genre_ids.some(g => rec.genre_ids.includes(g))) return false; // never relaxed
  if (intent.family_friendly && rec.explicit !== false) return false;     // never relaxed
  const forced = nameHit(incA, rec);
  if (forced) return true;
  const widen = relax >= 1 ? 2 : 0;
  if (rec.energy < eMin - 1 - widen || rec.energy > eMax + 1 + widen) return false;
  if (relax < 2) {
    if ((rule.excluded_genre_ids || []).some(g => rec.genre_ids.includes(g)) && !rec.genre_ids.some(g => userGenres.has(g))) return false;
    if (rec.danceability < (rule.min_danceability || 1) - 2) return false;
  }
  return true;
}
let relax = 0, pool = [];
const relaxed = [];
for (; relax <= 2; relax++) {
  pool = songs.filter(s => passes(s.rec, relax));
  if (pool.length >= Math.max(targetLen, 12) || relax === 2) break;
}
if (relax >= 1) relaxed.push('energy window widened by 2');
if (relax >= 2) relaxed.push('genre/danceability rule exclusions relaxed');

const idealE = rule.energy_curve.reduce((a, b) => a + b, 0) / rule.energy_curve.length;
function score(s) {
  const r = s.rec; let sc = 3 * (1 - s.rank / Math.max(N, 1));                 // semantic rank (0..3)
  if (r.suitable_occasion_ids.includes(rule.id)) sc += 2;
  sc += Math.min(3, r.moods.filter(m => moodsWanted.has(m)).length * 0.7);
  sc -= r.moods.filter(m => moodsAvoid.has(m)).length * 1.5;
  if (r.genre_ids.some(g => preferredGenres.has(g))) sc += 1;
  if (r.genre_ids.some(g => userGenres.has(g))) sc += 1;
  if ((rule.excluded_genre_ids || []).some(g => r.genre_ids.includes(g))) sc -= 3;
  sc += Math.max(0, 1 - Math.abs(r.energy - idealE) / 5);
  if (nameHit(incA, r)) sc += 3;
  if (langHit(r)) sc += 3;                                                   // user asked for a language / country (e.g. 'French', 'South African')
  return Math.round(sc * 100) / 100;
}
const ranked = pool.map(s => Object.assign({}, s, { score: score(s) })).sort((a, b) => b.score - a.score);
const perArtist = {}, chosen = [];
const cap = rule.max_tracks_per_artist || 2;
for (const s of ranked) {
  const k = s.rec.artist_id; perArtist[k] = (perArtist[k] || 0) + 1;
  if (perArtist[k] > cap + 1) continue;           // allow a little slack above the playlist cap; the curator/validator enforces the cap
  chosen.push(s); if (chosen.length >= want) break;
}
const candidates = chosen.map(s => Object.assign({}, s.rec, { _score: s.score, _rank: s.rank + 1, _sim: s.sim }));
const lineFor = (c) => `[${c.id}] "${c.title}" - ${c.artist_name}${c.credited_as ? ' (credited: ' + c.credited_as + ')' : ''} | ${c.album ? c.album : 'single/unknown album'}${c.year ? ' (' + c.year + ')' : ''} | genres: ${c.genre_ids.map(g => g.replace(/^g_/, '')).join('/')} | moods: ${c.moods.join('/')} | energy ${c.energy}, danceability ${c.danceability}, tempo ${c.tempo_feel} | occasions: ${c.suitable_occasion_ids.map(o => o.replace(/^o_/, '')).join('/')} | explicit: ${c.explicit === true ? 'yes' : c.explicit === false ? 'no' : 'unknown'}${c.language ? ' | lang: ' + c.language : ''}${c.notes ? ' | note: ' + c.notes : ''} | similarity: ${c._sim === null ? 'n/a' : c._sim} | source: songs.json#${c.id}`;
const context = candidates.map(lineFor).join('\n');
const ruleText = `RULE ${rule.id} (${rule.occasion}) [source occasions.json#${rule.id}; matched: ${p.rule_match}]\n` +
  `Description: ${rule.description}\nTarget moods: ${rule.target_moods.join(', ')}. Avoid moods: ${(rule.excluded_moods || []).join(', ') || 'none'}.\n` +
  `Energy window for this request: ${eMin}-${eMax}. Rule energy curve (spread across the playlist): ${rule.energy_curve.join(' > ')}.\n` +
  `Length: ${targetLen} tracks. Max ${cap} tracks per artist.\nSequencing rules: ${rule.sequencing_rules.join(' ')}`;
return [{ json: Object.assign({}, p, {
  rule_text: ruleText, target_length: targetLen, energy_window: [eMin, eMax], candidates, context, relaxed,
  stats: { retrieved_songs: N, after_filters: pool.length, offered_to_llm: candidates.length },
  intent_json: JSON.stringify(intent),
}) }];
