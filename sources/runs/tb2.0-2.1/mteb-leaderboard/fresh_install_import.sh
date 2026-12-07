# tb2:mteb-leaderboard#1: a fresh build of the old Dockerfile's pip step (python:3.10-slim-bookworm, pip install
# mteb==1.38.41), then: is Pillow installed, and does `import mteb` work? (2026-11-21, linux/amd64)
pip install -q mteb==1.38.41 2>&1 | tail -2
pip show pillow >/dev/null 2>&1 && echo "pillow installed: $(pip show pillow | grep Version)" || echo "pillow not installed"
python -c "import mteb; print('import mteb OK', mteb.__version__)" 2>&1 | tail -3
python -c "import mteb; mteb.get_benchmark('MTEB(eng, v2)'); print('get_benchmark OK')" 2>&1 | tail -3
