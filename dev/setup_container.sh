#!/bin/bash
# Makes a fresh cloud container able to run the real game and this package, as the first container of this work was.
#
#     bash dev/setup_container.sh            Wine, a virtual display, the Python environment, the game from branch game-5b
#     bash dev/setup_container.sh model      also a model server: Ollama with qwen3.5:4b (about 3.3 GB)
#
# Run it from the checkout of the repository. It may be run again: every step looks first whether it is done.
# Afterwards: . /home/user/work/dev/env.sh   (the paths of the first container are kept, so that every note still holds)
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd)
log() { printf '\n== %s\n' "$*"; }

log "the checkout as /home/user/work"
mkdir -p /home/user
if [ "$HERE" != /home/user/work ] && [ ! -e /home/user/work ]; then ln -s "$HERE" /home/user/work; fi

log "Wine with its 32-bit half, a virtual display, software OpenGL"
if ! command -v wine > /dev/null || ! dpkg -s wine32:i386 > /dev/null 2>&1; then
    dpkg --add-architecture i386
    apt-get update -qq
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq wine wine64 wine32:i386 xvfb xauth mesa-utils zstd fonts-liberation \
        libgl1:i386 libgl1-mesa-dri:i386 libglx-mesa0:i386 libosmesa6:i386 libxrandr2:i386 libxcursor1:i386 libxi6:i386 libxrender1:i386 \
        libxinerama1:i386 libxcomposite1:i386 libxfixes3:i386 libxxf86vm1:i386 libxkbcommon0:i386 > /dev/null
fi
mkdir -p "/run/user/$(id -u)" && chmod 700 "/run/user/$(id -u)"     # Ubuntu's Wine dies without it where TMPDIR is set

log "the game (preview 5b) from branch game-5b, if the repository has it"
GAME=no
if [ -f /home/user/DEFCON-Globe-preview-5b/defcon-headless.exe ]; then
    GAME=yes
elif git -C "$HERE" fetch -q origin game-5b 2> /dev/null; then
    mkdir -p /home/user/DEFCON-Globe-preview-5b
    git -C "$HERE" archive FETCH_HEAD | tar -x -C /home/user/DEFCON-Globe-preview-5b
    GAME=yes
else
    echo "There is no branch game-5b: this container can run everything that needs no game (python -m pytest tests/unit tests/recorded), and no match."
fi

log "the Python environment"
if [ ! -x "$HERE/.venv/bin/defcon" ]; then
    python3 -m venv "$HERE/.venv"
    "$HERE/.venv/bin/pip" install -q --upgrade pip
    "$HERE/.venv/bin/pip" install -q -e "$HERE/ai[all,test]" mypy pyright ruff
fi

# shellcheck disable=SC1091
. "$HERE/dev/env.sh"
if [ "$GAME" = yes ]; then
    log "a first start of both game clients (this also makes the Wine prefix, with the display in place)"
    sleep 2
    export DEFCON_AI_HOME=/home/user/work/runs/setup/home
    mkdir -p "$DEFCON_AI_HOME"
    defcon client start --no-eyes --port 5901 && defcon --api 127.0.0.1:5901 status | head -n 2
    defcon client start --eyes --port 5902 && defcon --api 127.0.0.1:5902 status | head -n 2
    defcon client stop --all
fi

if [ "${1:-}" = model ]; then
    log "Ollama and qwen3.5:4b"
    if [ ! -x /opt/ollama/bin/ollama ]; then
        mkdir -p /opt/ollama && cd /opt/ollama
        curl -fsSL -o ollama.tar.zst https://github.com/ollama/ollama/releases/download/v0.40.26/ollama-linux-amd64.tar.zst
        tar --zstd -xf ollama.tar.zst
    fi
    export OLLAMA_MODELS=/opt/ollama/models OLLAMA_CONTEXT_LENGTH=16384 OLLAMA_KEEP_ALIVE=24h OLLAMA_NUM_PARALLEL=1
    pgrep -x ollama > /dev/null || (nohup /opt/ollama/bin/ollama serve > /opt/ollama/serve.log 2>&1 &)
    sleep 3
    /opt/ollama/bin/ollama pull qwen3.5:4b
fi

log "done. Next:  . /home/user/work/dev/env.sh  &&  cd /home/user/work/ai  &&  python -m pytest tests/unit tests/recorded -q"
