"""
Streamlit front end for the Music RAG playlist curator.

It talks to the n8n query workflow through its REST webhook (POST /webhook/music-rag), sending
{"chatInput": "...", "sessionId": "..."} and receiving {"output": "<markdown>", "playlist": {...structured JSON...}}.
The same session id is re-used for the whole conversation, so n8n's memory gives context retention
("make it mellower", "swap out Sabbath").

Run locally:      N8N_WEBHOOK_URL=https://YOUR-N8N/webhook/music-rag streamlit run app.py
Streamlit Cloud:  put N8N_WEBHOOK_URL in the app's Secrets (TOML):  N8N_WEBHOOK_URL = "https://..."
"""
import json
import os
import uuid

import requests
import streamlit as st

st.set_page_config(page_title="Playlist Curator (RAG on n8n)", page_icon="🎸", layout="wide")


def default_url() -> str:
    try:
        if "N8N_WEBHOOK_URL" in st.secrets:
            return st.secrets["N8N_WEBHOOK_URL"]
    except Exception:
        pass
    return os.environ.get("N8N_WEBHOOK_URL", "http://localhost:5678/webhook/music-rag")


if "session_id" not in st.session_state:
    st.session_state.session_id = str(uuid.uuid4())
if "messages" not in st.session_state:
    st.session_state.messages = []   # {"role", "content", "playlist"?}

with st.sidebar:
    st.header("Settings")
    url = st.text_input("n8n webhook URL (production)", value=default_url(), help="Workflow must be ACTIVE. Test URLs (/webhook-test/) only work while the editor is listening.")
    st.caption(f"Session id: `{st.session_state.session_id[:8]}…` (kept for context retention)")
    if st.button("🔄 New conversation"):
        st.session_state.session_id = str(uuid.uuid4())
        st.session_state.messages = []
        st.rerun()
    st.markdown("---")
    st.markdown("**Try:**")
    examples = ["Braai with mates this arvo", "Road trip from Cape Town to Plett", "Romantic dinner for two, something French or Italian",
                "Pre-gig warm-up, heavy and hypnotic", "Make it mellower", "Swap out Black Sabbath", "More South African"]
    for ex in examples:
        if st.button(ex, use_container_width=True):
            st.session_state.pending = ex

st.title("🎸 Playlist Curator")
st.caption("RAG over artists, songs, genres and occasion rules · n8n orchestration · every track cites its source record")


def ask(text: str):
    st.session_state.messages.append({"role": "user", "content": text})
    with st.chat_message("user"):
        st.markdown(text)
    with st.chat_message("assistant"):
        with st.spinner("Transforming query → retrieving → curating…"):
            try:
                r = requests.post(url, json={"chatInput": text, "sessionId": st.session_state.session_id}, timeout=180)
                r.raise_for_status()
                data = r.json()
            except Exception as exc:  # noqa: BLE001 - show any failure to the user
                msg = f"⚠️ Could not get an answer from n8n: `{exc}`"
                st.error(msg)
                st.session_state.messages.append({"role": "assistant", "content": msg})
                return
        if isinstance(data, list):
            data = data[0] if data else {}
        out = data.get("output") or json.dumps(data, indent=2)
        st.markdown(out)
        pl = data.get("playlist")
        if pl:
            with st.expander("Structured playlist (JSON) + grounding"):
                st.json(pl)
                st.download_button("Download playlist JSON", json.dumps(pl, indent=2, ensure_ascii=False), file_name="playlist.json", mime="application/json")
        st.session_state.messages.append({"role": "assistant", "content": out, "playlist": pl})


for m in st.session_state.messages:
    with st.chat_message(m["role"]):
        st.markdown(m["content"])
        if m.get("playlist"):
            with st.expander("Structured playlist (JSON) + grounding"):
                st.json(m["playlist"])

pending = st.session_state.pop("pending", None)
prompt = st.chat_input("What's the occasion? e.g. “braai with mates this arvo”") or pending
if prompt:
    ask(prompt)
