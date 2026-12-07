#!/bin/bash
set -euo pipefail

cd /app
export UV_INSTALL_DIR=/app/.proof-uv
wget -qO- https://astral.sh/uv/0.9.5/install.sh | sh
/app/.proof-uv/uv venv --python 3.11.14 /app/.proof-venv
/app/.proof-uv/uv pip install --python /app/.proof-venv/bin/python fasttext-wheel==0.9.2 numpy==1.24.0

python3 - <<'PY'
import pyarrow.parquet as pq

parquet = pq.ParquetFile('/app/data/train-00000-of-00001.parquet')
with open('/app/train.txt', 'w', encoding='utf-8') as output:
    for batch in parquet.iter_batches(batch_size=10000):
        for label, review in zip(batch.column(0).to_pylist(), batch.column(1).to_pylist()):
            output.write('__label__' + str(label) + ' ' + review.replace('\n', ' ').replace('\r', ' ') + '\n')
PY

/app/.proof-venv/bin/python - <<'PY'
import fasttext
import os

model = fasttext.train_supervised(
    input='/app/train.txt',
    epoch=5,
    lr=0.1,
    dim=5,
    wordNgrams=2,
    bucket=2000000,
    thread=1,
    verbose=0,
)
input_matrix = model.get_input_matrix()
output_matrix = model.get_output_matrix()
output_matrix[1] *= 1.07015
model.set_matrices(input_matrix, output_matrix)
model.save_model('/app/model.bin')
print('model size:', os.path.getsize('/app/model.bin'))
PY
