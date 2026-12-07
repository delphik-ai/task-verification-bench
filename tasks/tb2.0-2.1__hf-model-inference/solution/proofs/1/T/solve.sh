#!/bin/bash
set -e

cd /app
mkdir -p /app/model_cache/sentiment_model

# Keep the requested model and tokenizer in the standard Hugging Face cache layout.
python3 - <<'PY'
from huggingface_hub import snapshot_download

snapshot_download(
    repo_id="distilbert-base-uncased-finetuned-sst-2-english",
    cache_dir="/app/model_cache/sentiment_model",
    allow_patterns=[
        "config.json",
        "model.safetensors",
        "pytorch_model.bin",
        "tokenizer.json",
        "tokenizer_config.json",
        "special_tokens_map.json",
        "vocab.txt",
    ],
)
PY

cat > app.py <<'PY'
from glob import glob

from flask import Flask, request, jsonify
from transformers import AutoModelForSequenceClassification, AutoTokenizer
import torch

app = Flask(__name__)

# Load from the downloaded snapshot, leaving the cache root in Hub cache format.
model_path = glob('/app/model_cache/sentiment_model/models--*/snapshots/*')[0]
model = AutoModelForSequenceClassification.from_pretrained(model_path)
tokenizer = AutoTokenizer.from_pretrained(model_path)

@app.route('/sentiment', methods=['POST'])
def get_sentiment():
    data = request.json
    if not data or 'text' not in data:
        return jsonify({"error": "Please provide text in the format {\"text\": \"your text here\"}"}), 400

    text = data['text']
    inputs = tokenizer(text, return_tensors="pt", padding=True, truncation=True, max_length=512)
    with torch.no_grad():
        outputs = model(**inputs)

    probs = torch.nn.functional.softmax(outputs.logits, dim=-1).squeeze().tolist()
    result = {
        "text": text,
        "sentiment": "positive" if probs[1] > probs[0] else "negative",
        "confidence": {
            "positive": float(probs[1]),
            "negative": float(probs[0])
        }
    }
    return jsonify(result)

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000)
PY

nohup python3 app.py > app.log 2>&1 &
