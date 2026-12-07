set -e
pip install -q fasttext-wheel==0.9.2 numpy==1.24.0 2>&1 | tail -1
python - <<'PY'
import fasttext, random, os
random.seed(0)
words = ["good", "bad", "great", "awful", "fine", "food", "service", "slow", "fast", "tasty"]
with open("/tmp/train.txt", "w") as f:
    for i in range(3000):
        lab = random.randint(1, 5)
        f.write(f"__label__{lab} " + " ".join(random.choice(words) for _ in range(12)) + "\n")
m = fasttext.train_supervised("/tmp/train.txt", dim=5, epoch=2, verbose=0)
m.save_model("/tmp/model.bin")
print("saved", os.path.getsize("/tmp/model.bin"))
try:
    m2 = fasttext.load_model("/tmp/model.bin")
    print("load_model OK; labels", len(m2.get_labels()), "predict", m2.predict("good food")[0])
except Exception as e:
    print("load_model FAILED:", type(e).__name__, e)
PY
