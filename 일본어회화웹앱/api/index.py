"""
Vercel Serverless Function (WSGI Flask app).
Handles all /api/* endpoints for the Japanese-learning web app.
"""
import os
import json
import re
import time
import tempfile
from pathlib import Path

from flask import Flask, request, jsonify
from google import genai
from google.genai import types as genai_types

# ----------------------------------------------------------------------------
# Config
# ----------------------------------------------------------------------------
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
# Vercel hard-caps body at ~4.5MB for serverless. Be conservative.
MAX_UPLOAD_MB = int(os.environ.get("MAX_UPLOAD_MB", "4"))

client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_MB * 1024 * 1024


# ----------------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------------
def _extract_json(text):
    m = re.search(r"```(?:json)?\s*(.*?)```", text, flags=re.DOTALL)
    if m:
        text = m.group(1).strip()
    else:
        candidates = [i for i in (text.find("["), text.find("{")) if i != -1]
        if candidates:
            first = min(candidates)
            last = max(text.rfind("]"), text.rfind("}"))
            if last > first:
                text = text[first:last + 1]
    return json.loads(text)


def gemini_json(prompt, system=None, max_tokens=8192):
    if not client:
        raise RuntimeError("GEMINI_API_KEY is not set on the server.")
    config_kwargs = {
        "temperature": 0.3,
        "max_output_tokens": max_tokens,
        "response_mime_type": "application/json",
    }
    if system:
        config_kwargs["system_instruction"] = system
    config = genai_types.GenerateContentConfig(**config_kwargs)
    resp = client.models.generate_content(model=GEMINI_MODEL, contents=prompt, config=config)
    text = (resp.text or "").strip()
    if not text:
        raise RuntimeError("Gemini returned an empty response.")
    try:
        return _extract_json(text)
    except json.JSONDecodeError as e:
        raise RuntimeError("Gemini did not return valid JSON: " + str(e) + "\n\n" + text[:500])


def _wait_for_file(file_obj, timeout=55):
    start = time.time()
    while True:
        state = getattr(file_obj.state, "name", str(file_obj.state))
        if state == "ACTIVE":
            return file_obj
        if state == "FAILED":
            raise RuntimeError("Gemini Files API: file processing failed")
        if time.time() - start > timeout:
            raise RuntimeError("Gemini Files API: processing timed out")
        time.sleep(1.5)
        file_obj = client.files.get(name=file_obj.name)


# ----------------------------------------------------------------------------
# /api/healthz
# ----------------------------------------------------------------------------
@app.route("/api/healthz")
def healthz():
    return jsonify({
        "ok": True,
        "gemini_key": bool(GEMINI_API_KEY),
        "gemini_model": GEMINI_MODEL,
        "max_upload_mb": MAX_UPLOAD_MB,
    })


# ----------------------------------------------------------------------------
# /api/transcribe
# ----------------------------------------------------------------------------
@app.route("/api/transcribe", methods=["POST"])
def transcribe():
    if not client:
        return jsonify({"error": "GEMINI_API_KEY is not set on the server."}), 500
    if "file" not in request.files:
        return jsonify({"error": "No file attached (form field: file)"}), 400

    f = request.files["file"]
    suffix = Path(f.filename).suffix or ".mp3"

    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        f.save(tmp.name)
        tmp_path = tmp.name

    uploaded = None
    try:
        uploaded = client.files.upload(file=tmp_path)
        uploaded = _wait_for_file(uploaded)

        prompt = (
            "You are processing a Japanese audio or video file.\n"
            "Task: Transcribe the spoken Japanese into Japanese text, then split it into individual sentences.\n"
            "For each sentence, provide an approximate start timestamp in seconds if you can infer it; otherwise null.\n"
            "Return ONLY a JSON object:\n"
            "{\n"
            '  "text": "<full transcript with natural Japanese punctuation>",\n'
            '  "sentences": [\n'
            '     { "text": "<one Japanese sentence>", "start": <number or null>, "end": <number or null> }\n'
            "  ]\n"
            "}\n"
            "Rules: keep original Japanese (kanji + kana), do not translate, no commentary."
        )
        config = genai_types.GenerateContentConfig(
            temperature=0.0,
            max_output_tokens=8192,
            response_mime_type="application/json",
        )
        resp = client.models.generate_content(
            model=GEMINI_MODEL, contents=[uploaded, prompt], config=config,
        )
        raw = (resp.text or "").strip()
        if not raw:
            raise RuntimeError("Empty transcription response from Gemini.")

        try:
            data = _extract_json(raw)
        except json.JSONDecodeError as e:
            raise RuntimeError("Failed to parse transcription JSON: " + str(e) + "\n" + raw[:500])

        full_text = (data.get("text") or "").strip()
        sentences = data.get("sentences") or []
        if not sentences and full_text:
            split = re.split(r"(?<=[。！？!?])", full_text)
            sentences = [{"text": s.strip(), "start": None, "end": None} for s in split if s.strip()]
        clean = []
        for s in sentences:
            t = (s.get("text") or "").strip()
            if not t:
                continue
            clean.append({"text": t, "start": s.get("start"), "end": s.get("end")})
        if not full_text and clean:
            full_text = " ".join(s["text"] for s in clean)

        return jsonify({"text": full_text, "sentences": clean})
    except Exception as e:
        return jsonify({"error": "Transcription failed: " + str(e)}), 500
    finally:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        try:
            if uploaded is not None:
                client.files.delete(name=uploaded.name)
        except Exception:
            pass


# ----------------------------------------------------------------------------
# /api/translate
# ----------------------------------------------------------------------------
@app.route("/api/translate", methods=["POST"])
def translate():
    payload = request.get_json(silent=True) or {}
    sentences = payload.get("sentences") or []
    if not isinstance(sentences, list) or not sentences:
        return jsonify({"error": "sentences (list of strings) required."}), 400

    CHUNK = 25
    out = []
    try:
        for i in range(0, len(sentences), CHUNK):
            chunk = sentences[i:i + CHUNK]
            numbered = "\n".join(str(idx + 1) + ". " + s for idx, s in enumerate(chunk))
            system = (
                "You are a professional Japanese-to-Korean translator for language learners. "
                "Translate each Japanese sentence into natural, conversational Korean. "
                "Preserve nuance and politeness levels."
            )
            prompt = (
                "Translate the Japanese sentences into natural Korean.\n"
                'Return ONLY a JSON array. Each item: {"index": 1-based, "ja": original, "ko": Korean translation}.\n\n'
                + numbered
            )
            data = gemini_json(prompt, system=system, max_tokens=4096)
            if not isinstance(data, list):
                raise RuntimeError("translate: Gemini did not return an array.")
            for item in data:
                out.append({"ja": item.get("ja", ""), "ko": item.get("ko", "")})
        return jsonify({"pairs": out})
    except Exception as e:
        return jsonify({"error": "Translation failed: " + str(e)}), 500


# ----------------------------------------------------------------------------
# /api/vocab
# ----------------------------------------------------------------------------
@app.route("/api/vocab", methods=["POST"])
def vocab():
    payload = request.get_json(silent=True) or {}
    text = (payload.get("text") or "").strip()
    limit = int(payload.get("limit", 25))
    if not text:
        return jsonify({"error": "text (full transcript) required."}), 400

    system = (
        "You are a Japanese vocabulary teacher for Korean learners. "
        "Extract the most useful words for everyday conversation from the transcript. "
        "PRIORITIZE high-frequency everyday words. Skip particles, names, basic words like desu/masu."
    )
    prompt = (
        "Extract the " + str(limit) + " most useful everyday-conversation words from the transcript below.\n"
        "Return ONLY a JSON array. Each item keys:\n"
        '- "word": Japanese word (kanji+kana)\n'
        '- "reading": hiragana/katakana reading\n'
        '- "pos": part of speech in Korean\n'
        '- "meaning_ko": Korean meaning\n'
        '- "example_from_script": sentence from the transcript containing this word, or ""\n'
        '- "frequency_note": short Korean note\n\n'
        "<transcript>\n" + text + "\n</transcript>"
    )
    try:
        data = gemini_json(prompt, system=system, max_tokens=4096)
        if not isinstance(data, list):
            raise RuntimeError("vocab: Gemini did not return an array.")
        return jsonify({"vocab": data})
    except Exception as e:
        return jsonify({"error": "Vocab extraction failed: " + str(e)}), 500


# ----------------------------------------------------------------------------
# /api/examples
# ----------------------------------------------------------------------------
@app.route("/api/examples", methods=["POST"])
def examples():
    payload = request.get_json(silent=True) or {}
    vocab_list = payload.get("vocab") or []
    if not isinstance(vocab_list, list) or not vocab_list:
        return jsonify({"error": "vocab (array) required."}), 400

    words = [(v.get("word") or "").strip() for v in vocab_list if v.get("word")]
    word_str = ", ".join(words)

    system = (
        "You are a Japanese conversation tutor for Korean learners. "
        "Create natural everyday Japanese example sentences using the provided vocabulary."
    )
    prompt = (
        "Create about 10 natural everyday Japanese example sentences using the words below.\n"
        "Return ONLY a JSON array. Each item keys:\n"
        '- "ja": Japanese sentence\n'
        '- "ko": Korean translation\n'
        '- "used_words": array of target words used\n\n'
        "<words>\n" + word_str + "\n</words>"
    )
    try:
        data = gemini_json(prompt, system=system, max_tokens=3000)
        if not isinstance(data, list):
            raise RuntimeError("examples: Gemini did not return an array.")
        return jsonify({"examples": data})
    except Exception as e:
        return jsonify({"error": "Example generation failed: " + str(e)}), 500


# ----------------------------------------------------------------------------
# /api/quiz
# ----------------------------------------------------------------------------
@app.route("/api/quiz", methods=["POST"])
def quiz():
    payload = request.get_json(silent=True) or {}
    text = (payload.get("text") or "").strip()
    vocab_list = payload.get("vocab") or []
    n = int(payload.get("n", 8))
    if not text:
        return jsonify({"error": "text (transcript) required."}), 400

    vocab_hint = ""
    if vocab_list:
        words = [(v.get("word") or "").strip() for v in vocab_list if v.get("word")]
        vocab_hint = "Reference vocab: " + ", ".join(words[:30])

    system = (
        "You are a Japanese quiz designer for Korean learners. "
        "All questions must be solvable directly from the provided transcript. "
        "Mix three question types: meaning, fill_blank, translation. "
        "All MCQs have exactly 4 options."
    )
    prompt = (
        "Create exactly " + str(n) + " quiz questions based on the transcript.\n"
        "Mix the three types (meaning / fill_blank / translation) evenly.\n"
        "Return ONLY a JSON array. Each item keys:\n"
        '- "type": "meaning" | "fill_blank" | "translation"\n'
        '- "question": Korean question text\n'
        '- "options": 4 strings\n'
        '- "answer_index": 0-based index\n'
        '- "explanation": short Korean explanation\n\n'
        "<transcript>\n" + text + "\n</transcript>\n\n" + vocab_hint
    )
    try:
        data = gemini_json(prompt, system=system, max_tokens=4096)
        if not isinstance(data, list):
            raise RuntimeError("quiz: Gemini did not return an array.")
        for q in data:
            try:
                q["answer_index"] = int(q.get("answer_index", 0))
            except (TypeError, ValueError):
                q["answer_index"] = 0
        return jsonify({"quiz": data})
    except Exception as e:
        return jsonify({"error": "Quiz generation failed: " + str(e)}), 500


# Vercel's @vercel/python looks for an `app` (WSGI) export. Done.
