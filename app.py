# ===========================================================================
# app.py — 429‑SAFE RAG API with Guardrails + Retry Logic
# ===========================================================================
import os
import re
import time
from flask import Flask, request, jsonify
from flask_cors import CORS
from openai import AzureOpenAI

from guard import input_guardrail, mask_pii, unmask_pii, output_moderation
from rag import (
    create_data_source,
    create_index,
    create_skillset_and_indexer,
    run_indexer,
    vector_search,
)

# ──────────────────────────────────────────────
# Azure OpenAI Configuration
# ──────────────────────────────────────────────
AZURE_OPENAI_ENDPOINT = os.environ["AZURE_OPENAI_ENDPOINT"]
AZURE_OPENAI_KEY =os.environ["AZURE_OPENAI_API_KEY"]
AZURE_OPENAI_VERSION = "2024-12-01-preview"
CHAT_DEPLOYMENT = "gpr41deploy2222"


client = AzureOpenAI(
    api_key=AZURE_OPENAI_KEY,
    api_version=AZURE_OPENAI_VERSION,
    azure_endpoint=AZURE_OPENAI_ENDPOINT,
)

# ──────────────────────────────────────────────
# Retry Logic for 429 Errors
# ──────────────────────────────────────────────
def retry_llm(func, retries=5):
    for i in range(retries):
        try:
            return func()
        except Exception as e:
            if "429" in str(e):
                wait = 2 ** i
                print(f"⚠️ 429 received — retrying in {wait} seconds...")
                time.sleep(wait)
            else:
                raise
    raise Exception("❌ Too many retries — Azure still throttling.")

# ──────────────────────────────────────────────
# Flask App
# ──────────────────────────────────────────────
app = Flask(__name__)
CORS(app)

SYSTEM_PROMPT = """You are a document intelligence system. Answer based only on the retrieved context.

- Respond in the same language as the question.
- Use $ with two decimals for amounts.
- Use MM/DD/YYYY for dates.
- Use citation_markdown exactly as provided.
- Do not invent citations.
"""

# ──────────────────────────────────────────────
# Setup Endpoints
# ──────────────────────────────────────────────

@app.route("/api/setup/datasource", methods=["POST"])
def setup_datasource():
    try:
        create_data_source()
        return jsonify({"message": "Data source created."}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/setup/index", methods=["POST"])
def setup_index():
    try:
        create_index()
        return jsonify({"message": "Index created."}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/setup/indexer", methods=["POST"])
def setup_indexer():
    try:
        create_skillset_and_indexer()
        return jsonify({"message": "Indexer created."}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/setup/run-indexer", methods=["POST"])
def setup_run_indexer():
    try:
        run_indexer()
        return jsonify({"message": "Indexer started."}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ──────────────────────────────────────────────
# Protected RAG Query Endpoint (429‑SAFE)
# ──────────────────────────────────────────────

@app.route("/api/query", methods=["POST"])
def query():
    payload = request.get_json(silent=True)
    if not payload or "prompt" not in payload:
        return jsonify({"error": "Missing 'prompt'"}), 400

    prompt = payload["prompt"]

    # 1. Guardrail
    if not input_guardrail(prompt):
        return jsonify({"error": "Prompt rejected: unsafe content."}), 400

    # 2. Mask PII
    sanitized_prompt, pii_mapping = mask_pii(prompt)

    # 3. Vector Search (reduced top_k to avoid 429)
    try:
        results = vector_search(sanitized_prompt, top_k=2)
    except Exception as e:
        return jsonify({"error": f"Search failed: {e}"}), 500

    # 4. Build context (token‑optimized)
    context_blocks = []
    sources = []

    for i, result in enumerate(results):
        text = result["content"]
        text = text[:1200]  # reduce token load
        context_blocks.append(f"[{i+1}] {text}")
        sources.append({"index": i+1, "source": result["source"]})

    context = "\n\n".join(context_blocks)

    # 5. Azure OpenAI Chat Completion (with retry)
    try:
        response = retry_llm(lambda: client.chat.completions.create(
            model=CHAT_DEPLOYMENT,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": f"Context:\n{context}\n\nQuestion: {sanitized_prompt}"},
            ],
            temperature=0.2,
        ))

        llm_answer = response.choices[0].message.content

    except Exception as e:
        return jsonify({"error": f"LLM call failed: {e}"}), 500

    # 6. Output moderation
    moderated_answer = output_moderation(llm_answer)

    # 7. Unmask PII
    final_answer = unmask_pii(moderated_answer, pii_mapping)

    # 8. Extract citations
    used_indices = set(re.findall(r"\[(\d+)\]", final_answer))
    cited_sources = [s["source"] for s in sources if str(s["index"]) in used_indices]

    return jsonify({
        "answer": final_answer,
        "sources": cited_sources,
        "sanitized_prompt": sanitized_prompt,
    }), 200


# ──────────────────────────────────────────────
# Health Check
# ──────────────────────────────────────────────

@app.route("/api/health", methods=["GET"])
def health():
    return jsonify({"status": "ok"}), 200


# ──────────────────────────────────────────────
# Entry Point
# ──────────────────────────────────────────────

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
