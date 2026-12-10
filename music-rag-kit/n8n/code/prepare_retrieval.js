// n8n Code node: "Prepare retrieval" (Run Once for All Items)
// Validates/normalises the structured intent produced by the Query Transformer and builds
// (a) the semantic query text, (b) metadata filters for the vector store.
// __OCCASIONS__ and __GENRES__ are injected from the knowledge base by scripts/build_workflows.py
const KNOWN_OCCASIONS = __OCCASIONS__;   // [{id, name, aliases[]}]
const KNOWN_GENRES = __GENRES__;         // {id: name}
const prev = $('Format history').first().json;

let raw = $input.first().json;
raw = raw.output ?? raw.text ?? raw.response ?? raw;
if (typeof raw === 'string') { try { raw = JSON.parse(raw); } catch (e) { raw = {}; } }
if (raw && raw.output && typeof raw.output === 'object') raw = raw.output;

const clampE = (n, d) => { n = Number(n); return Number.isFinite(n) && n >= 1 && n <= 10 ? Math.round(n) : d; };
const arr = (x) => Array.isArray(x) ? x.filter(v => typeof v === 'string' && v.trim()).map(v => v.trim()) : [];

const intent = {
  occasion_id: typeof raw.occasion_id === 'string' ? raw.occasion_id : 'custom',
  occasion_label: String(raw.occasion_label || ''),
  is_followup: !!raw.is_followup,
  change_summary: String(raw.change_summary || ''),
  moods: arr(raw.moods),
  energy_min: clampE(raw.energy_min, 0),
  energy_max: clampE(raw.energy_max, 0),
  preferred_genre_ids: arr(raw.preferred_genre_ids).filter(g => KNOWN_GENRES[g]),
  exclude_genre_ids: arr(raw.exclude_genre_ids).filter(g => KNOWN_GENRES[g]),
  exclude_artists: arr(raw.exclude_artists),
  include_artists: arr(raw.include_artists),
  language_preference: String(raw.language_preference || ''),
  family_friendly: !!raw.family_friendly,
  length_tracks: Number.isInteger(raw.length_tracks) && raw.length_tracks > 0 ? Math.min(raw.length_tracks, 40) : 0,
  retrieval_query: String(raw.retrieval_query || ''),
  clarification_needed: String(raw.clarification_needed || ''),
};
// guard: unknown occasion id -> try alias keyword match on the user's words, else "custom"
let valid = KNOWN_OCCASIONS.find(o => o.id === intent.occasion_id);
if (!valid) {
  const text = (prev.chatInput + ' ' + intent.occasion_label).toLowerCase();
  valid = KNOWN_OCCASIONS.find(o => o.aliases.some(a => text.includes(a.toLowerCase())));
  intent.occasion_id = valid ? valid.id : 'custom';
}
if (intent.energy_min && intent.energy_max && intent.energy_min > intent.energy_max) [intent.energy_min, intent.energy_max] = [intent.energy_max, intent.energy_min];

const occName = valid ? valid.name : (intent.occasion_label || 'custom occasion');
const genreNames = intent.preferred_genre_ids.map(g => KNOWN_GENRES[g]);
const retrievalQuery = [
  intent.retrieval_query || prev.chatInput,
  `Occasion: ${occName}.`,
  intent.moods.length ? `Moods: ${intent.moods.join(', ')}.` : '',
  genreNames.length ? `Genres: ${genreNames.join(', ')}.` : '',
  intent.energy_min && intent.energy_max ? `Energy ${intent.energy_min}-${intent.energy_max}.` : '',
].filter(Boolean).join(' ');

// metadata filters (Qdrant filter syntax; ignored by the In-Memory variant, which post-filters in code)
const must = [{ key: 'metadata.doc_type', match: { value: 'occasion' } }];
if (valid) must.push({ key: 'metadata.occasion_id', match: { value: valid.id } });
const ruleFilter = JSON.stringify({ must });
const songFilter = JSON.stringify({ must: [{ key: 'metadata.doc_type', match: { value: 'song' } }] });

return [{ json: {
  chatInput: prev.chatInput, sessionId: prev.sessionId, history: prev.history,
  intent, occasionName: occName, retrievalQuery, ruleQuery: `OCCASION RULE: ${occName}. ${intent.retrieval_query}`.trim(),
  ruleFilter, songFilter, needs_clarification: !!intent.clarification_needed && intent.occasion_id === 'custom' && !intent.retrieval_query,
} }];
