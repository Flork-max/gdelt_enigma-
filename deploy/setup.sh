#!/usr/bin/env bash
# One-time setup on a new Ubuntu 24.04 server. Run as the normal "ubuntu" user.
set -euo pipefail

sudo apt-get update
sudo apt-get install -y git python3-venv

# Extra memory for a 1 GB server.
if [ ! -f /swapfile ]; then
  sudo fallocate -l 1G /swapfile
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile
  sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
fi

cd "$HOME"
for repo in gdelt-cleaner-amna rss-archiver-amna; do
  [ -d "$repo" ] || git clone "https://github.com/Amna-223/$repo.git"
  python3 -m venv "$repo/.venv"
  "$repo/.venv/bin/pip" install -q -r "$repo/requirements.txt"
  (cd "$repo" && .venv/bin/python -m unittest -q)
done

mkdir -p "$HOME/logs"
if [ ! -f "$HOME/pipeline.env" ]; then
  cp gdelt-cleaner-amna/deploy/env.example "$HOME/pipeline.env"
  chmod 600 "$HOME/pipeline.env"
fi
echo "Setup finished. Now fill in $HOME/pipeline.env"
