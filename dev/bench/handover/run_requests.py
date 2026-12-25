"""Sends complete requests to a model server, several seeds each, and keeps every answer. Python 3 and nothing else.

    python3 run_requests.py before.jsonl  --url http://127.0.0.1:8080/v1 --model local --seeds 8 --out before-answers.jsonl
    python3 run_requests.py what_if.jsonl --url http://127.0.0.1:8080/v1 --model local --seeds 12 --out what-if-answers.jsonl

A run that was stopped goes on where it was. For Ollama give its address and the name of the model there."""
import argparse, json, time, urllib.error, urllib.request
p = argparse.ArgumentParser(); p.add_argument("requests"); p.add_argument("--url", required=True); p.add_argument("--model", default="local"); p.add_argument("--seeds", type=int, default=8); p.add_argument("--out", required=True); a = p.parse_args()
try: done = {(r["situation"], r["seed"]) for r in map(json.loads, open(a.out))}
except FileNotFoundError: done = set()
tally = {}
for entry in map(json.loads, open(a.requests)):
    for seed in range(1, a.seeds + 1):
        if (entry["situation"], seed) in done: continue
        body, began = {**entry["body"], "model": a.model, "seed": seed}, time.time()
        try: answer, status = json.load(urllib.request.urlopen(urllib.request.Request(a.url.rstrip("/") + "/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"}), timeout=3600)), 200
        except urllib.error.HTTPError as e: answer, status = {"error": e.read()[:400].decode(errors="replace")}, e.code
        choice = (answer.get("choices") or [{}])[0]; row = {"situation": entry["situation"], "seed": seed, "status": status, "message": choice.get("message") or {}, "finish": choice.get("finish_reason"), "usage": answer.get("usage") or {},
                                                          "timings": answer.get("timings"), "seconds": round(time.time() - began, 1), "error": answer.get("error")}
        open(a.out, "a").write(json.dumps(row) + "\n"); said = row["message"].get("content") or ""
        try: release = json.loads(said).get("release") or entry.get("in_force")
        except ValueError: release = None
        if entry.get("in_force"): t = tally.setdefault(entry["situation"], [0, 0]); t[0] += release != "at_once"; t[1] += 1
        print(time.strftime("%H:%M:%S"), entry["situation"], seed, status, f"{row['seconds']} s", f"release after it: {release}" if entry.get("in_force") else [c["function"]["name"] for c in row["message"].get("tool_calls") or []], flush=True)
for name, (stopped, all) in tally.items(): print(f"{name}: nothing leaves at DEFCON 1 in {stopped} of {all}")
