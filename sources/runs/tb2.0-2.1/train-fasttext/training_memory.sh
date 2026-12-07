# train-fasttext#3: peak memory of fastText supervised training at ordinary embedding sizes, in the task image with
# the declared limits (--memory 4g --cpus 1), building fastText from source like solution/solve.sh does.
set -u
apt-get update -qq >/dev/null && apt-get install -y -qq git build-essential time >/dev/null 2>&1
git clone -q https://github.com/facebookresearch/fastText.git /opt/fastText && make -s -C /opt/fastText >/dev/null 2>&1
python - <<'PY'
import pandas as pd
df = pd.read_parquet('/app/data/train-00000-of-00001.parquet')
with open('/app/data/train.txt', 'w') as f:
    for label, text in zip(df['label'], df['text']):
        f.write(f'__label__{label} {text}\n')
print("rows", len(df))
PY
for dim in 5 50 100 150; do
  echo "== dim $dim"
  timeout 240 /usr/bin/time -v /opt/fastText/fasttext supervised -input /app/data/train.txt -output /tmp/m$dim -wordNgrams 2 -dim $dim -epoch 1 -thread 1 2>&1 | grep -E "Maximum resident|Exit status|Command terminated|Read [0-9]+M words|Number of words" | tr '\r' '\n' | grep -v "^Progress" | tail -5
  echo "exit=$?"
done
cat /sys/fs/cgroup/memory.events 2>/dev/null
