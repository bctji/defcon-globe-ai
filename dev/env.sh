# Source this to work on defcon-ai in this container:  . /home/user/work/dev/env.sh
# It makes the Windows game clients of the imported package runnable through Wine and puts the venv first.
# Ubuntu's Wine keeps its server files in /run/user/<uid>. Where that folder is missing and TMPDIR is set, as in this container,
# it dies at once with "free(): invalid pointer". So the folder has to exist (the variable alone does nothing).
export XDG_RUNTIME_DIR=/run/user/0
mkdir -p "$XDG_RUNTIME_DIR" && chmod 700 "$XDG_RUNTIME_DIR"
export WINEDEBUG=-all
export WINEDLLOVERRIDES="mscoree,mshtml="     # no Mono/Gecko prompts
export DEFCON_PACKAGE=/home/user/DEFCON-Globe-preview-5b
export DEFCON_HEADLESS=/home/user/work/dev/bin/defcon-headless
export DEFCON_GAME=/home/user/work/dev/bin/defcon-game
export DEFCON_DATA="$DEFCON_PACKAGE"
export DEFCON_AI_HOME="${DEFCON_AI_HOME:-/home/user/work/runs/home}"
export PATH="/home/user/work/.venv/bin:/home/user/work/dev/bin:$PATH"
# One virtual display for everything. Wine picks its display driver when its server starts, so every Wine process must
# see DISPLAY from the beginning, or the game itself (Defcon.exe --no-window, the client that can draw) cannot open a window.
export DISPLAY=:95
pgrep -f 'Xvfb :95' > /dev/null 2>&1 || (nohup Xvfb :95 -screen 0 1920x1080x24 -nolisten tcp > /dev/null 2>&1 &)
