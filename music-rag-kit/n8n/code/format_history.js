// n8n Code node: "Format history" (Run Once for All Items)
// Input: output of Memory Manager (mode = load, simplified) -> { messages: [ {human: "...", ai: "..."} , ...], messagesCount }
// Output: one item { chatInput, sessionId, history, previousIntentJson }
const base = $('Normalize Input').first().json;
const items = $input.all();
let turns = [];
for (const it of items) {
  const m = it.json.messages;
  if (Array.isArray(m)) turns = turns.concat(m);
  else if (it.json.human || it.json.ai) turns.push(it.json);
}
turns = turns.slice(-4); // last 4 turns is plenty for refinements
let history = '';
let previousIntentJson = '';
turns.forEach((t, i) => {
  const human = typeof t.human === 'string' ? t.human : '';
  const ai = typeof t.ai === 'string' ? t.ai : '';
  if (human) history += `USER (turn ${i + 1}): ${human}\n`;
  if (ai) {
    history += `ASSISTANT (turn ${i + 1}): ${ai.slice(0, 1500)}\n`;
    const mm = ai.match(/INTENT_JSON:\s*(\{.*\})/s);
    if (mm) previousIntentJson = mm[1];
  }
});
return [{ json: { chatInput: base.chatInput, sessionId: base.sessionId, history: history || '(no previous turns)', previousIntentJson: previousIntentJson || '(none)' } }];
