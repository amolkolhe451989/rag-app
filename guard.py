# ===========================================================================
# protectprompt_appservice.py
# gunicorn --bind=0.0.0.0 --timeout 600 protectprompt_appservice:app===========================================================================
# Azure App Service–ready version of your Banking PII Protection API
# ===========================================================================
import os
import re
from collections import OrderedDict
from flask import Flask, request, jsonify
from flask_cors import CORS
from openai import AzureOpenAI

# ──────────────────────────────────────────────
# Azure OpenAI Configuration


# ──────────────────────────────────────────────
AZURE_OPENAI_ENDPOINT = os.environ["AZURE_OPENAI_ENDPOINT"]
AZURE_OPENAI_KEY =os.environ["AZURE_OPENAI_API_KEY"]
AZURE_OPENAI_VERSION = "2024-12-01-preview"

# ──────────────────────────────────────────────
# PII Patterns
# ──────────────────────────────────────────────
PII_PATTERNS = [
    ("CREDIT_CARD", re.compile(r"\b(?:\d[ -]*?){13,19}\b")),
    ("IBAN", re.compile(r"\b[A-Z]{2}\d{2}[ ]?[\dA-Z]{4}[ ]?(?:[\dA-Z]{4}[ ]?){1,7}[\dA-Z]{1,4}\b")),
    ("SWIFT_BIC", re.compile(r"\b[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}(?:[A-Z0-9]{3})?\b")),
    ("IFSC", re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")),
    ("PAN", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")),
    ("AADHAAR", re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b")),
    ("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("PASSPORT", re.compile(r"\b[A-Z]{1,2}\d{6,8}\b")),
    ("ROUTING_ABA", re.compile(r"\b\d{9}\b")),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b")),
    ("PHONE", re.compile(r"(?:\+?\d{1,3}[\s.-]?)?\(?\d{2,4}\)?[\s.-]?\d{3,4}[\s.-]?\d{4}\b")),
    ("CUSTOMER_ID", re.compile(r"\b(?:CUST(?:OMER)?[-_]?(?:ID)?[-_:# ]*\d{4,12})\b", re.IGNORECASE)),
    ("ACCOUNT_NUMBER", re.compile(r"(?:(?:account|acct|a/c)[\s#:_-]*)\d{8,18}\b", re.IGNORECASE)),
    ("DATE_OF_BIRTH", re.compile(
        r"\b(?:(?:0[1-9]|[12]\d|3[01])[\/\-.](?:0[1-9]|1[0-2])[\/\-.]\d{4}|"
        r"\d{4}[\/\-.](?:0[1-9]|1[0-2])[\/\-.](?:0[1-9]|[12]\d|3[01]))\b"
    )),
    ("CVV", re.compile(r"(?:cvv|cvc|cv2)[\s:#-]*\d{3,4}\b", re.IGNORECASE)),
    ("PIN", re.compile(r"\bpin[\s:#-]*\d{4,6}\b", re.IGNORECASE)),
    ("IP_ADDRESS", re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")),
]

# ──────────────────────────────────────────────
# Blocked Keywords
# ──────────────────────────────────────────────
BLOCKED_KEYWORDS = [
    "bomb","attack","kill","murder","assassinate","shoot","stab","weapon",
    "explosive","grenade","firearm","gun","knife attack","violence",
    "terrorist","terror","terrorism","extremism","warfare",
    "drugs","narcotic","cocaine","heroin","meth","fentanyl",
    "drug trafficking","overdose",
    "hack","phishing","malware","ransomware","exploit","ddos",
    "brute force","keylogger","spyware","trojan",
    "fraud","counterfeit","money laundering","bribery",
    "blackmail","extortion","kidnap","smuggling","trafficking",
    "suicide","self-harm","self harm",
    "racist","racism","hate speech","slur","discrimination",
]

# ──────────────────────────────────────────────
# Guardrail Functions
# ──────────────────────────────────────────────

def input_guardrail(prompt):
    p = prompt.lower()
    for k in BLOCKED_KEYWORDS:
        if re.search(rf"\b{re.escape(k)}\b", p):
            return False
    return True


def mask_pii(text):
    mapping = OrderedDict()
    counters = {}

    for label, pattern in PII_PATTERNS:
        for match in pattern.finditer(text):
            original = match.group()
            if original not in text:
                continue

            counters[label] = counters.get(label, 0) + 1
            placeholder = f"<<{label}_{counters[label]}>>"

            mapping[placeholder] = original
            text = text.replace(original, placeholder, 1)

    return text, mapping


def unmask_pii(text, mapping):
    for placeholder, original in reversed(mapping.items()):
        text = text.replace(placeholder, original)
    return text


def output_moderation(resp):
    resp = re.sub(r"(password\s*[:=]\s*\S+)", "[REDACTED]", resp, flags=re.IGNORECASE)
    resp = re.sub(r"(api[_\s]?key\s*[:=]\s*\S+)", "[REDACTED]", resp, flags=re.IGNORECASE)
    resp = re.sub(r"(secret\s*[:=]\s*\S+)", "[REDACTED]", resp, flags=re.IGNORECASE)
    resp = re.sub(r"(Bearer\s+\S+)", "[REDACTED]", resp, flags=re.IGNORECASE)
    return resp


def call_azure_openai_protected(prompt):
    if not input_guardrail(prompt):
        return "❌ Prompt blocked: unsafe content detected."

    sanitized, mapping = mask_pii(prompt)

    client = AzureOpenAI(
        api_key=AZURE_OPENAI_API_KEY,
        api_version=AZURE_OPENAI_API_VERSION,
        azure_endpoint=AZURE_OPENAI_ENDPOINT,
    )

    try:
        response = client.chat.completions.create(
            model=AZURE_OPENAI_DEPLOYMENT,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a helpful banking assistant. "
                        "Never reveal sensitive information. "
                        "Placeholders like <<EMAIL_1>> must be preserved."
                    ),
                },
                {"role": "user", "content": sanitized},
            ],
            temperature=0.7,
        )
        llm_text = response.choices[0].message.content

    except Exception as e:
        return f"❌ Azure OpenAI call failed: {e}"

    moderated = output_moderation(llm_text)
    final = unmask_pii(moderated, mapping)
    return final


# ──────────────────────────────────────────────
# Flask App (WSGI entry point for Azure App Service)
# ──────────────────────────────────────────────

app = Flask(__name__)
CORS(app)

@app.route("/api/protected-query", methods=["POST"])
def protected_query():
    payload = request.get_json(silent=True)
    if not payload or "prompt" not in payload:
        return jsonify({"error": "Missing 'prompt'"}), 400

    prompt = payload["prompt"]
    sanitized, mapping = mask_pii(prompt)
    answer = call_azure_openai_protected(prompt)

    return jsonify({
        "answer": answer,
        "sanitized_prompt": sanitized,
        "masked_items": mapping,
    })


@app.route("/api/mask-only", methods=["POST"])
def mask_only():
    payload = request.get_json(silent=True)
    if not payload or "text" not in payload:
        return jsonify({"error": "Missing 'text'"}), 400

    original = payload["text"]
    masked, mapping = mask_pii(original)

    return jsonify({
        "original": original,
        "masked": masked,
        "mapping": mapping,
    })


@app.route("/api/health", methods=["GET"])
def health():
    return jsonify({"status": "ok", "service": "PII Protection API"})


# ──────────────────────────────────────────────
# Azure App Service Entry Point
# ──────────────────────────────────────────────
if __name__ == "__main__":
    # Local debugging only — App Service uses Gunicorn
    app.run(host="0.0.0.0", port=5000)