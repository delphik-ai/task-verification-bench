#!/bin/bash
set -euo pipefail
cd /app
python - <<'PY'
import mteb
import torch

model = mteb.get_model(
    "BAAI/bge-small-zh-v1.5",
    revision="7999e1d3359715c523056ef9478215996d62a620",
)
with open("/app/data.txt", encoding="utf-8") as source:
    docs = source.readlines()
similarities = model.similarity(
    model.encode(
        "terminal-bench",
        task_name="SciFact",
        prompt_type=mteb.encoder_interface.PromptType.query,
    ),
    model.encode(
        docs,
        task_name="SciFact",
        prompt_type=mteb.encoder_interface.PromptType.passage,
    ),
)
assert len(set(similarities[0].tolist())) == len(docs), "Similarities are not unique"
index = int(torch.topk(similarities, k=5).indices[0][4])
with open("/app/result.txt", "w", encoding="utf-8") as result:
    result.write(docs[index].strip() + "\n")
PY
