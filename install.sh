#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
sudo apt-get install -y ffmpeg python3-venv python3-tk fonts-dejavu-core espeak-ng
python3 -m venv .venv
.venv/bin/pip install numpy scipy librosa
echo "Start with: .venv/bin/python app.py"
