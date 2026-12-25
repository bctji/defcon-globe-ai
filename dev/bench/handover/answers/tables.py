"""Makes every table of ../RESULTS.md from the raw answers in this folder. Python 3 and nothing else.

    python3 tables.py [what_if] [before] [cache] [look] [globe]        no name: all of them

An answer that holds no JSON is counted as such, never as an order. The ranges are 95 % intervals after Wilson, `p` is Fisher's exact test (two-sided)."""
import collections, json, math, os, random, re, statistics, sys

HERE = os.path.dirname(os.path.abspath(__file__)); KITS = os.path.dirname(HERE)


def rows(name):
    path = os.path.join(HERE, name)
    return [json.loads(line) for line in open(path)] if os.path.exists(path) else []


def requests(name): return [json.loads(line) for line in open(os.path.join(KITS, name))]


def said(row):
    """The JSON object of an answer, or None."""
    try: given = json.loads(row["message"].get("content") or "")
    except ValueError: return None
    return given if isinstance(given, dict) else None


def wilson(k, n, z=1.96):
    if not n: return "-"
    p, d = k / n, 1 + z * z / n; m, r = (p + z * z / (2 * n)) / d, z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return f"{100 * max(0, m - r):.0f} to {100 * min(1, m + r):.0f} %"


def fisher(a, n, b, m):
    """Two-sided exact test: a of n against b of m."""
    total, k = n + m, a + b; weigh = lambda x: math.comb(n, x) * math.comb(m, k - x) / math.comb(total, k)
    return min(1.0, sum(weigh(x) for x in range(max(0, k - m), min(k, n) + 1) if weigh(x) <= weigh(a) * (1 + 1e-9)))


def table(head, lines):
    print("| " + " | ".join(head) + " |\n|" + "|".join("---" for _ in head) + "|")
    for line in lines: print("| " + " | ".join(str(x) for x in line) + " |")
    print()


def median(values): return statistics.median(values) if values else float("nan")


def anew(row):
    """Was the question new to the server, as every question of a match is? What it shares with the one before (the rules, the tools) comes from the cache there too."""
    return (row.get("timings") or {}).get("prompt_n", 0) >= 200


def seconds(mine):
    """The median for new questions / the median for the same question asked again, out of the cache."""
    return " / ".join(f"{median(s):.0f}" if s else "-" for s in ([r["seconds"] for r in mine if anew(r)], [r["seconds"] for r in mine if not anew(r)]))


def speed(mine):
    """Tokens read and written per second, over all answers that read at least 200 tokens anew."""
    read = [r["timings"] for r in mine if (r.get("timings") or {}).get("prompt_n", 0) >= 200]; wrote = [r["timings"] for r in mine if (r.get("timings") or {}).get("predicted_n", 0) > 1]
    return (sum(t["prompt_n"] for t in read) / max(1e-9, sum(t["prompt_ms"] for t in read)) * 1000 if read else float("nan"), sum(t["predicted_n"] for t in wrote) / max(1e-9, sum(t["predicted_ms"] for t in wrote)) * 1000 if wrote else float("nan"))


def what_if():
    for model, name in (("4B", "what-if-answers.jsonl"), ("9B", "what-if-answers-9b.jsonl")):
        got = rows(name)
        if not got: continue
        print(f"### what_if, {model}, {name}: {len(got)} answers\n"); lines, stopped = [], {}
        for e in requests("what_if.jsonl"):
            mine = [r for r in got if r["situation"] == e["situation"]]; given = [said(r) for r in mine]; valid = [g for g in given if g is not None]
            after = [g.get("release") or e["in_force"] for g in valid]; holds = sum(a != "at_once" for a in after); stopped[e["situation"]] = (holds, len(valid))
            named = collections.Counter(g.get("release", "left out") for g in valid)
            lines.append((e["situation"], e["in_force"], f"**{holds} of {len(valid)}**", wilson(holds, len(valid)), ", ".join(f"{k} {v}" for k, v in named.most_common()), len(mine) - len(valid),
                          f"{median([r['usage'].get('completion_tokens', 0) for r in mine]):.0f}", seconds(mine)))
        table(("form of the question", "`release` in force", "nothing leaves at DEFCON 1", "95 % range", "what the answer says for `release`", "no JSON", "tokens written (median)", "seconds, new question / asked again"), lines)
        print("speed: read {:.0f} and wrote {:.1f} tokens per second; a new question takes {} s\n".format(*speed(got), f"{median([r['seconds'] for r in got if anew(r)]):.0f}"))
        for a, b in (("told that it can stop it", "told, must name release"), ("as it was", "as it was, must name release"), ("as it was", "told that it can stop it"), ("as it was, must name release", "told, must name release"), ("told that it can stop it", "its own orders in force again")):
            if a in stopped and b in stopped: print(f"{a} {stopped[a][0]}/{stopped[a][1]} against {b} {stopped[b][0]}/{stopped[b][1]}: p = {fisher(*stopped[a], *stopped[b]):.3f}")
        print()


def before():
    for model, name in (("4B", "before-answers.jsonl"), ("9B", "before-answers-9b.jsonl")):
        got = rows(name)
        if not got: continue
        print(f"### before, {model}, {name}: {len(got)} answers\n"); lines = []; every = [(e["situation"], [r for r in got if r["situation"] == e["situation"]]) for e in requests("before.jsonl")]
        for title, mine in [*every, ("all four", got)]:
            calls = [[c["function"]["name"] for c in r["message"].get("tool_calls") or []] for r in mine]
            lines.append((title, len(mine), f"{median([r['usage'].get('prompt_tokens', 0) for r in mine]):.0f}", seconds(mine), f"{median([r['usage'].get('completion_tokens', 0) for r in mine]):.0f}", sum(r["finish"] == "length" for r in mine),
                          sum(not c for c in calls), sum("wait" in c for c in calls), f"{sum(map(len, calls)) / max(1, len(calls)):.1f}", ", ".join(f"{k} {v}" for k, v in collections.Counter(n for c in calls for n in c).most_common())))
        table(("moment", "answers", "tokens read", "seconds, new question / asked again", "tokens written (median)", "cut off at 700", "no tool at all", "`wait` ends the turn", "calls per answer", "which tools"), lines)
        print("speed: read {:.0f} and wrote {:.1f} tokens per second\n".format(*speed(got)))


def kit(name):
    """The kit and the two functions of its runner that judge an answer, taken from the kit itself."""
    k = json.load(open(os.path.join(KITS, name))); code = k["runner"]; part = code[code.index("def read("):code.index("def ask(")]
    space = {"kit": k, "usual": k["usual"], "re": re, "json": json}; exec(part, space)
    return k, space["read"], space["right"]


def judged(name, answers):
    k, read, right = kit(name); by = {s["name"]: s for s in k["situations"]}; out = []
    for r in rows(answers): o = read(r.get("text", "") or "", by[r["situation"]]); out.append({**r, "orders": o, "right": o is not None and right(o, by[r["situation"]]), "valid": o is not None, "counted": bool(by[r["situation"]].get("counted"))})
    return k, out


def flip(differences, times=100000):
    """How often chance alone, the sign of each situation's difference thrown like a coin, gives a sum this far from nothing."""
    dice, seen = random.Random(1), abs(sum(differences)); d = [x for x in differences if x]
    return sum(abs(sum(x if dice.random() < 0.5 else -x for x in d)) >= seen - 1e-9 for _ in range(times)) / times if d else 1.0


def look():
    for model, tail in (("4B", "4b"), ("9B", "9b")):
        k, without = judged("kit_without_look.json", f"answers-{tail}-without-look.jsonl"); k2, with_ = judged("kit_with_look.json", f"answers-{tail}-with-look.jsonl")
        if not without or not with_: continue
        print(f"### look, {model}: {len(without)} answers without the field, {len(with_)} with it\n"); lines = []; differences = []
        for s in k2["situations"]:
            a, b = [r for r in without if r["situation"] == s["name"]], [r for r in with_ if r["situation"] == s["name"]]; used = [" ".join(r["orders"]["look"]) for r in b if r["orders"] and r["orders"]["look"]]
            if not s.get("counted"): differences.append(sum(r["right"] for r in b) - sum(r["right"] for r in a))
            lines.append((s["name"] + (" (counted)" if s.get("counted") else ""), f"{sum(r['right'] for r in a)} of {len(a)}", f"{sum(r['right'] for r in b)} of {len(b)}", len(used), ", ".join(f"{w} ({n})" if n > 1 else w for w, n in collections.Counter(used).most_common())))
        table(("situation", "right without", "right with", "`look` used", "what it wanted to see"), lines)
        real = lambda rs: [r for r in rs if not r["counted"]]; lines = []
        for title, rs in (("without the field", without), ("with the field", with_)):
            r = real(rs); good = sum(x["right"] for x in r)
            lines.append((title, f"**{good} of {len(r)}**", wilson(good, len(r)), f"{sum(x['valid'] for x in rs)} of {len(rs)}", f"{median([x.get('in') or 0 for x in rs]):.0f}", f"{median([x.get('out') or 0 for x in rs]):.0f}", seconds(rs), sum(x.get("finish") == "length" for x in rs)))
        table(("", "right, without the counted ones", "95 % range", "valid", "tokens read (median)", "tokens written (median)", "seconds, new question / asked again", "cut off at 400"), lines)
        print(f"difference {sum(differences):+d}: better in {sum(d > 0 for d in differences)} situations, worse in {sum(d < 0 for d in differences)}, the same in {sum(d == 0 for d in differences)}; chance alone gives as much in {100 * flip(differences):.0f} % of throws")
        told = [r for r in with_ if "question" not in next(s for s in k2["situations"] if s["name"] == r["situation"])]; silent = [r for r in with_ if r not in told]; uses = lambda rs: [r for r in rs if r["orders"] and r["orders"]["look"]]
        print(f"used in {len(uses(told))} of {len(told)} answers where the words offer it, in {len(uses(silent))} of {len(silent)} where only the schema does (the three `_short` ones)")
        words = collections.Counter(w for r in uses(with_) for w in r["orders"]["look"]); print("single words:", ", ".join(f"{w} {n}" for w, n in words.most_common()))
        same = collections.Counter(" ".join(r["orders"]["look"]) for r in uses(with_)); print("whole wishes:", ", ".join(f"[{w}] {n}" for w, n in same.most_common()))
        hits = collections.Counter(("used" if r["orders"] and r["orders"]["look"] else "not used", r["right"]) for r in real(with_)); print("right when used:", hits["used", True], "of", hits["used", True] + hits["used", False], "| right when not used:", hits["not used", True], "of", hits["not used", True] + hits["not used", False], "\n")


def cache():
    for model, tail in (("4B", "4b"), ("9B", "9b")):
        runs = [(title, judged("../qwen_kit.json", f"answers-{tail}-cache-{label}.jsonl")[1], judged("../qwen_kit.json", f"answers-{tail}-cache-{label}-again.jsonl")[1]) for title, label in (("default (f16)", "plain"), ("q8_0", "q8_0"), ("turbo4", "turbo4"))]
        if not any(first for _, first, _ in runs): continue
        print(f"### cache, {model}\n"); lines = []; plain = {(r["situation"], r["number"]): r for r in runs[0][1]}
        for title, first, again in runs:
            if not first: continue
            real = [r for r in first if not r["counted"]]; second = {(r["situation"], r["number"]): r for r in again}; good = sum(r["right"] for r in real)
            repeat = [second[r["situation"], r["number"]]["text"] == r["text"] for r in first if (r["situation"], r["number"]) in second]; like = [plain[r["situation"], r["number"]] for r in first if (r["situation"], r["number"]) in plain]
            lines.append((title, f"{good} of {len(real)}", wilson(good, len(real)), f"{sum(r['valid'] for r in first)} of {len(first)}", seconds(first), "{:.0f} / {:.1f}".format(*speed(first)), f"{sum(repeat)} of {len(repeat)}" if repeat else "-",
                          "-" if title.startswith("default") else f"{sum(p['text'] == r['text'] for p, r in zip(like, first))} of {len(like)}", "-" if title.startswith("default") else f"{sum(p['right'] == r['right'] for p, r in zip(like, first))} of {len(like)}"))
        table(("cache", "right, without the counted ones", "95 % range", "valid", "seconds, new question / asked again", "tokens per second read / written", "same seed asked twice: same words", "same words as the default", "same judgement as the default"), lines)


def globe():
    def first(given): return next((n for n in given.get("first") or [] if n != "none"), None)
    north = lambda n: n is not None and (n == "t2" or bool(re.fullmatch(r"c\d+", n)) and int(n[1:]) <= 24)
    for model, name, control in (("4B", "globe-answers-4b.jsonl", "globe-control-answers-4b.jsonl"), ("9B", "globe-answers-9b.jsonl", "globe-control-answers-9b.jsonl")):
        got = rows(name); extra = rows(control)
        if not got: continue
        print(f"### globe, {model}, {name}: {len(got)} answers\n"); lines, hits = [], {}
        order = [e["situation"] for e in requests("globe.jsonl")]; more = [s for s in dict.fromkeys(r["situation"] for r in extra)]
        for s in [*order, *more]:
            mine = [r for r in got + extra if r["situation"] == s]; valid = [g for g in map(said, mine) if g is not None]; firsts = [first(g) for g in valid]; k = sum(map(north, firsts)); hits[s] = (k, len(valid))
            anywhere = sum(any(north(n) for n in g.get("first") or []) for g in valid); who = collections.Counter(f or "nobody" for f in firsts)
            lines.append((s, f"**{k} of {len(valid)}**", wilson(k, len(valid)), anywhere, ", ".join(f"{a} {b}" for a, b in who.most_common()), ", ".join(f"{a} {b}" for a, b in collections.Counter(g.get("submarines", "left out") for g in valid).most_common()) if "start" in s else "-", ", ".join(f"{a} {b}" for a, b in collections.Counter(g.get("fleets", "left out") for g in valid).most_common()) if "start" in s else "-",
                          len(mine) - len(valid), f"{median([r['usage'].get('prompt_tokens', 0) for r in mine]):.0f}", seconds(mine)))
        table(("moment and picture", "North America first", "95 % range", "anywhere in `first`", "first name", "`submarines`", "`fleets`", "no JSON", "tokens read", "seconds, new question / asked again"), lines)
        groups = collections.defaultdict(lambda: [0, 0])
        for s, (k, n) in hits.items(): g = groups[s.split(", ", 1)[1]]; g[0] += k; g[1] += n
        for g, (k, n) in groups.items(): print(f"all three moments, {g}: {k} of {n} ({wilson(k, n)})")
        names = list(groups)
        for i, a in enumerate(names):
            for b in names[i + 1:]: print(f"   {a} against {b}: p = {fisher(*groups[a], *groups[b]):.3f}")
        print()


if __name__ == "__main__":
    for name in sys.argv[1:] or ("before", "what_if", "cache", "look", "globe"): {"what_if": what_if, "before": before, "cache": cache, "look": look, "globe": globe}[name]()
