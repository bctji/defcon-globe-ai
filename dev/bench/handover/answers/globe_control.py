"""A control for globe.jsonl. There the globe comes with words that name t2 ("the way between your land and t2 Player 2") and the flat map with
words that name nobody, so an answer that puts t2 first may follow the words and not the picture. This makes the two other pairs of each moment:
the globe with words that name nobody, and the flat map with words that name t2. Everything else stays as it is.

    python3 globe_control.py ../globe.jsonl globe_control.jsonl        then send them with ../run_requests.py like the others"""
import copy, json, sys

FLAT = "PICTURE: the whole world on the flat map. Every team"
GLOBE = "PICTURE, as you asked: the way between your land and t2 Player 2, from above on the globe. In the middle 75N 49W, zoom 1.5. Every team"
SWAP = {FLAT: ("flat map, words that name t2", "PICTURE, as you asked: the way between your land and t2 Player 2, on the flat map of the whole world. Every team"),
        GLOBE: ("globe, words that name nobody", "PICTURE: the world from above on the globe. In the middle 75N 49W, zoom 1.5. Every team")}

with open(sys.argv[2], "w") as out:
    for entry in map(json.loads, open(sys.argv[1])):
        content = entry["body"]["messages"][1]["content"]
        if isinstance(content, str): continue
        old = next(words for words in SWAP if words in content[0]["text"]); name, new = SWAP[old]
        changed = copy.deepcopy(entry); changed["situation"] = entry["situation"].split(", ")[0] + ", " + name
        text = changed["body"]["messages"][1]["content"][0]; assert text["text"].count(old) == 1; text["text"] = text["text"].replace(old, new)
        out.write(json.dumps(changed) + "\n"); print(changed["situation"])
