// n8n Code node: "Pick occasion rule" (Run Once for All Items)
// Input: the documents returned by the vector store for the rule lookup (doc_type = occasion).
const prepared = $('Prepare retrieval').first().json;
const wanted = prepared.intent.occasion_id;
const docs = $input.all().map(i => i.json.document).filter(d => d && d.metadata);
const occ = docs.filter(d => d.metadata.doc_type === 'occasion');
let hit = occ.find(d => d.metadata.occasion_id === wanted);
let rule_match = 'exact occasion_id match';
if (!hit && occ.length) { hit = occ[0]; rule_match = 'semantic fallback: closest rule card'; }
if (!hit) throw new Error('No occasion rule found in the vector store - did the ingestion workflow run?');
let rec = hit.metadata.record;
if (typeof rec === 'string') rec = JSON.parse(rec);
return [{ json: Object.assign({}, prepared, { rule: rec, rule_match, rule_source: `occasions.json#${rec.id}` }) }];
