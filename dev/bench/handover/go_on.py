"""Goes on with the measurements of RESULTS.md where they stopped, on any machine. It needs Python 3, a llama-server and the two models, and nothing else.

    python3 go_on.py --server PATH/llama-server --models PATH/ollama/models [--threads 8] [PART ...]        and then: python3 answers/tables.py

--models is the folder into which `ollama pull qwen3.5:4b` and `ollama pull qwen3.5:9b` put them (OLLAMA_MODELS, usually ~/.ollama/models). A PART is one of the
names in ORDER, for example 9b:look-with; without one it does all of them in that order. What is in answers/ already is not asked again, so it may be stopped
and started at any time. The requests, the seeds and the settings of the server are those of the answers that are there."""
import argparse, json, os, subprocess, sys, tempfile, time, urllib.error, urllib.request

ORDER = ("9b:what-if", "4b:before", "9b:look-with", "9b:look-without", "9b:globe", "9b:control", "9b:before", "4b:what-if", "4b:look-with", "4b:look-without", "4b:globe", "4b:control",
         "4b:cache-plain", "4b:cache-plain-again", "4b:cache-q8_0", "4b:cache-q8_0-again", "4b:cache-turbo4", "4b:cache-turbo4-again")
HERE = os.path.dirname(os.path.abspath(__file__)); ANSWERS = os.path.join(HERE, "answers")
p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); p.add_argument("--server", required=True); p.add_argument("--models", default=os.path.expanduser("~/.ollama/models"))
p.add_argument("--threads", type=int, default=os.cpu_count()); p.add_argument("--port", type=int, default=8811); p.add_argument("parts", nargs="*", metavar="PART"); a = p.parse_args()
if unknown := [x for x in a.parts if x not in ORDER]: sys.exit(f"No such part: {', '.join(unknown)}. There are: {', '.join(ORDER)}")
URL, TEMP = f"http://127.0.0.1:{a.port}", tempfile.mkdtemp(prefix="go_on_")


def plan(size, name):
    """The file of answers, how many make it whole, and what more the server is told."""
    tail = "-9b" if size == "9b" else ""; more = ["-cram", "2048"] if size == "9b" else []          # the 9B leaves less memory for the cache of old questions
    if name.startswith("cache"): kind = name.split("-")[1]; return f"answers-{size}-{name}.jsonl", 26, more + ["-lv", "4"] + (["-fa", "on", "-ctk", kind, "-ctv", kind] if kind != "plain" else [])
    return {"what-if": (f"what-if-answers{tail}.jsonl", 60, more), "before": (f"before-answers{tail}.jsonl", 32, more), "globe": (f"globe-answers-{size}.jsonl", 108, more), "control": (f"globe-control-answers-{size}.jsonl", 72, more),
            "look-with": (f"answers-{size}-with-look.jsonl", 130, more), "look-without": (f"answers-{size}-without-look.jsonl", 130, more)}[name]


def count(name):
    try: return sum(1 for _ in open(os.path.join(ANSWERS, name), encoding="utf-8"))
    except FileNotFoundError: return 0


def serve(size, more, log):
    layers = {x["mediaType"].rsplit(".", 1)[1]: os.path.join(a.models, "blobs", x["digest"].replace(":", "-")) for x in json.load(open(os.path.join(a.models, "manifests", "registry.ollama.ai", "library", "qwen3.5", size)))["layers"]}
    server = subprocess.Popen([a.server, "-m", layers["model"], "--mmproj", layers["projector"], "-c", "16384", "-np", "1", "--host", "127.0.0.1", "--port", str(a.port), "--alias", "local", "--offline", "-t", str(a.threads), *more], stdout=log, stderr=log)
    for _ in range(600):
        if server.poll() is not None: sys.exit(f"The server ended by itself, its log is {log.name}")
        try: urllib.request.urlopen(URL + "/health", timeout=2); return server
        except (urllib.error.URLError, OSError): time.sleep(0.5)
    server.kill(); sys.exit(f"The server was not ready after five minutes, its log is {log.name}")


def ask(name, out):
    if name in ("what-if", "before", "globe", "control"):
        file, seeds = {"what-if": ("what_if.jsonl", 12), "before": ("before.jsonl", 8), "globe": ("globe.jsonl", 12), "control": ("", 12)}[name]; path = os.path.join(HERE, file)
        if name == "control": path = os.path.join(TEMP, "globe_control.jsonl"); subprocess.run([sys.executable, os.path.join(ANSWERS, "globe_control.py"), os.path.join(HERE, "globe.jsonl"), path], check=True, stdout=subprocess.DEVNULL)
        subprocess.run([sys.executable, os.path.join(HERE, "run_requests.py"), path, "--url", URL + "/v1", "--model", "local", "--seeds", str(seeds), "--out", os.path.join(ANSWERS, out)], check=True); return
    file = os.path.join(HERE, {"look-with": "kit_with_look.json", "look-without": "kit_without_look.json"}.get(name, os.path.join("..", "qwen_kit.json"))); kit = json.load(open(file, encoding="utf-8")); runner = os.path.join(TEMP, "run.py")
    open(runner, "w", encoding="utf-8").write(kit["runner"]); common = [sys.executable, runner, "--kit", file, "--url", URL + "/v1", "--model", "local", "--label", out[len("answers-"):-len(".jsonl")]]
    if name.startswith("cache"): subprocess.run([*common, "--times", "1"], check=True, cwd=ANSWERS); return
    for s in kit["situations"]:                # each situation five times in a row: the same questions and seeds, but every question is read only once
        said = subprocess.run([*common, "--times", "5", "--only", s["name"]], check=True, cwd=ANSWERS, stdout=subprocess.PIPE, text=True).stdout
        print("\n".join(line for line in said.splitlines() if line[2:3] == ":" == line[5:6] or "damaged" in line), flush=True)


for part in a.parts or ORDER:
    size, name = part.split(":"); out, whole, more = plan(size, name); have = count(out)
    if have >= whole: print(f"== {part}: whole, {have} answers"); continue
    print(f"== {part}: {have} of {whole} answers are there, it goes on", flush=True)
    with open(os.path.join(TEMP, part.replace(":", "-") + ".log"), "w+", encoding="utf-8", errors="replace") as log:
        server = serve(size, more, log)
        try: ask(name, out)
        finally: server.terminate(); server.wait()
        if name.startswith("cache"): log.seek(0); print("\n".join(line.strip() for line in log if "size =" in line and ("llama_kv_cache" in line or "recurrent" in line)))
    print(f"== {part}: {count(out)} of {whole}", flush=True)
