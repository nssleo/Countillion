import random, re

TIERS = [("drop", 10), ("run", 30), ("classic", 50), ("speedrun", 80), ("10k", 100)]

def norm(s):
    return re.sub(r"[^a-z0-9]", "", str(s).lower())

def parse_countillion(text):
    out = []
    for line in filter(str.strip, text.splitlines()):
        prompt, *groups = [p.strip() for p in line.split("|")]
        table, top = {}, 0
        for g in groups:
            tier, words = g.split(":", 1)
            t = [n for n, _ in TIERS].index(tier.strip().lower())
            for w in filter(str.strip, words.split(",")):
                table[norm(w)] = [t, w.strip()]
                top += t == 4
        if top != 1:
            raise ValueError(f"each question needs exactly one 10k answer: {prompt}")
        out.append({"prompt": prompt, "answers": table})
    if len(out) != 7:
        raise ValueError(f"need 7 questions, got {len(out)}")
    return out

def make_search(text, size=12):
    words = [re.sub(r"[^A-Z0-9]", "", w.upper()) for w in re.split(r"[,\n]", text)]
    words = sorted({w for w in words if w}, key=len, reverse=True)
    if not words or len(words[0]) > size:
        raise ValueError(f"words must be 1-{size} characters")
    dirs = [(y, x) for y in (-1, 0, 1) for x in (-1, 0, 1) if y or x]
    for _ in range(200):
        g = [[""] * size for _ in range(size)]
        for w in words:
            for _ in range(200):
                (dr, dc), r, c = random.choice(dirs), random.randrange(size), random.randrange(size)
                cells = [(r + dr * i, c + dc * i) for i in range(len(w))]
                if all(0 <= y < size and 0 <= x < size and g[y][x] in ("", w[i]) for i, (y, x) in enumerate(cells)):
                    for i, (y, x) in enumerate(cells):
                        g[y][x] = w[i]
                    break
            else:
                break
        else:
            fill = "".join(words)
            return {"words": words, "grid": [[x or random.choice(fill) for x in row] for row in g]}
    raise ValueError("couldn't fit the words, use fewer")

def parse_cross(text):
    cells, clues, answers = {}, [], []
    for line in filter(str.strip, text.splitlines()):
        word, r, c, d, clue = [p.strip() for p in line.split(",", 4)]
        word, r, c, d = norm(word).upper(), int(r), int(c), d.lower()[:1]
        if d not in ("a", "d") or not word or r < 1 or c < 1:
            raise ValueError(f"bad line: {line}")
        for i, ch in enumerate(word):
            y, x = (r, c + i) if d == "a" else (r + i, c)
            if y > 15 or x > 15 or cells.setdefault(f"{y},{x}", ch) != ch:
                raise ValueError(f"{word} clashes or leaves the 15x15 grid")
        clues.append({"r": r, "c": c, "d": d, "clue": clue, "len": len(word)})
        answers.append(f"{clue}: {word}")
    if not clues:
        raise ValueError("add at least one word")
    starts = sorted({(k["r"], k["c"]) for k in clues})
    for k in clues:
        k["n"] = starts.index((k["r"], k["c"])) + 1
    return {"cells": cells, "clues": clues, "answers": answers}
