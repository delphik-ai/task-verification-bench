# sam-cell-seg#4: does installing torch (default PyPI index = CUDA wheels) exceed the declared 4 GB? Task image,
# --memory 4g --cpus 1, peak RSS of the pip process from /usr/bin/time.
set -u
python -c "import torch" 2>/dev/null && echo "torch preinstalled" || echo "torch not preinstalled"
apt-get update -qq >/dev/null 2>&1; apt-get install -y -qq time >/dev/null 2>&1
timeout 1500 /usr/bin/time -v pip install --no-cache-dir torch 2>&1 | grep -E "Successfully installed|ERROR|Killed|Maximum resident|Exit status|Command terminated" | tail -6
echo "pip exit=$?"
cat /sys/fs/cgroup/memory.events 2>/dev/null; cat /sys/fs/cgroup/memory.peak 2>/dev/null
