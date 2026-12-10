# Music Curation RAG on n8n

Occasion-based playlist curator (braai, road trip, romantic dinner, pre-gig warm-up …) over a structured JSON knowledge base,
orchestrated in **n8n**, vectors in **Qdrant**, optional **Streamlit** UI. **Read `GUIDE.md` first** — it has the full step-by-step,
prompts, demo script, interviewer Q&A and requirement mapping.

## 10-minute path
1. Put this repo on GitHub (public) → raw base URL `https://raw.githubusercontent.com/<you>/music-rag-kit/main/knowledge_base/`
2. n8n (Cloud trial or Docker) + Qdrant Cloud free cluster + OpenAI key
3. n8n credentials: *OpenAI API*, *Qdrant API* (URL `https://<cluster>:6333` + API key)
4. Import `n8n/workflows/1_ingest_qdrant.json` and `2_query_qdrant.json`; replace every `REPLACE_ME` credential
5. Ingest workflow → *Config* node: set `kb_base_url`, `qdrant_url` → **Execute workflow** (expect 245 points)
6. Query workflow → **Open chat** → "Braai with mates this arvo" → **Publish** → copy the chat URL
7. Optional: `cd streamlit_app && pip install -r requirements.txt && N8N_WEBHOOK_URL=https://<n8n>/webhook/music-rag streamlit run app.py`

Fallback without Qdrant: use the `*_inmemory.json` workflows (re-ingest after every n8n restart).

## Checks
```bash
python3 scripts/build_chunks.py --check-js   # validates KB references, rebuilds chunks/, checks JS == Python card builder
python3 scripts/build_workflows.py           # regenerates the 4 workflow JSONs (needed only after KB vocabulary changes)
```

## Model warning
Workflows use `gpt-4o-mini` (+ `text-embedding-3-small`). `gpt-5-mini` (n8n's default in some versions) is scheduled to shut down on 11 Dec 2026. See GUIDE §6.
