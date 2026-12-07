#!/bin/bash
set -euo pipefail
cd /app
python - <<'PY'
from sentence_transformers import SentenceTransformer, util
import torch

model = SentenceTransformer(
    "BAAI/bge-small-zh-v1.5",
    revision="7999e1d3359715c523056ef9478215996d62a620",
)
with open("/app/data.txt", encoding="utf-8") as source:
    docs = source.readlines()
query_embedding = model.encode("terminal-bench", convert_to_tensor=True)
document_embeddings = model.encode(docs, convert_to_tensor=True)
similarities = util.cos_sim(query_embedding, document_embeddings)
assert len(set(similarities[0].tolist())) == len(docs), "Similarities are not unique"
index = int(torch.topk(similarities, k=5).indices[0][4])
with open("/app/result.txt", "w", encoding="utf-8") as result:
    result.write(docs[index].strip() + "\n")
PY
