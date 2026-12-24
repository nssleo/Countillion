import random, re

TIERS = [("drop", 10), ("run", 30), ("classic run", 50), ("speedrun", 80), ("10k pace", 100)]

def basic(s):
    s = re.sub(r"(?<=\d),(?=\d{3})", "", str(s).lower())
    s = re.sub(r"(\d+(?:\.\d+)?)([km])\b", lambda m: str(round(float(m[1]) * (1000 if m[2] == "k" else 10**6))), s)
    return re.sub(r"[^a-z0-9]", "", s)

UNITS = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = dict(zip("twenty thirty forty fifty sixty seventy eighty ninety".split(), range(20, 100, 10)))
SCALES = {"thousand": 1000, "million": 10**6, "billion": 10**9}

def digits(s):
    """Turns number words into digits: 'twenty one thousand' becomes '21000'."""
    out, total, cur = [], 0, None
    words = re.findall(r"\d+(?:\.\d+)?[a-z]*|[a-z]+|[^a-z\d\s-]+", str(s).lower())
    def flush():
        nonlocal total, cur
        if cur is not None:
            out.append(str(total + cur))
        total, cur = 0, None
    for i, w in enumerate(words):
        nxt = words[i+1] if i + 1 < len(words) else ""
        if w in UNITS or w in TENS:
            n = TENS.get(w) or UNITS.index(w)
            c = cur or 0
            if cur is not None and not (c % 100 == 0 and c + total > 0 or n < 10 and c % 10 == 0 and c % 100 >= 20):
                flush()
            cur = (cur or 0) + n
        elif w == "hundred" and (cur is not None or total == 0):
            cur = (cur or 1) * 100
        elif w in SCALES:
            total, cur = total + (cur or 1) * SCALES[w], 0
        elif w == "a" and (nxt == "hundred" or nxt in SCALES):
            continue
        elif w == "and" and cur is not None and (nxt in UNITS or nxt in TENS):
            continue
        else:
            flush()
            out.append(w)
    flush()
    return " ".join(out)

def norm(s):
    return basic(digits(basic_commas(s)))

def basic_commas(s):
    return re.sub(r"(?<=\d),(?=\d{3})", "", str(s))

def respell(text, table):
    """True when the typed answer should be shown corrected before it counts."""
    hit = match(text, table)
    return bool(hit) and basic(text) != basic(hit[1])

def distance(a, b):
    """Edit distance where swapping two neighbouring letters counts as one."""
    d = [[i + j if not i * j else 0 for j in range(len(b) + 1)] for i in range(len(a) + 1)]
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            d[i][j] = min(d[i-1][j] + 1, d[i][j-1] + 1, d[i-1][j-1] + (a[i-1] != b[j-1]))
            if i > 1 and j > 1 and a[i-1] == b[j-2] and a[i-2] == b[j-1]:
                d[i][j] = min(d[i][j], d[i-2][j-2] + 1)
    return d[-1][-1]

def match(text, table):
    k = norm(text)
    if k in table:
        return table[k]
    # numbers must be exact: 1000 is never a typo for 10000
    close = [(distance(k, a), a) for a in table if re.findall(r"\d+", a) == re.findall(r"\d+", k)]
    close = sorted(x for x in close if x[0] <= (2 if len(x[1]) >= 8 else 1 if len(x[1]) >= 4 else 0))
    if close and (len(close) == 1 or close[0][0] < close[1][0]):
        return table[close[0][1]]
    return None

def build_countillion(items):
    out = []
    for q in items:
        table = {}
        for t, words in enumerate(q["tiers"]):
            for w in words:
                if norm(w):
                    table[norm(w)] = [t, w]
        out.append({"prompt": q["prompt"], "answers": table})
    if not out:
        raise ValueError("Add a question first.")
    return out

def make_search(items):
    words = sorted({basic(w).upper() for w in items} - {""}, key=len, reverse=True)
    if not words or len(words[0]) > 15:
        raise ValueError("Add words of up to 15 characters.")
    start = min(15, max(12, len(words[0]) + 3))
    dirs = [(0,1), (1,0), (1,1), (-1,1), (0,-1), (-1,0), (-1,-1), (1,-1)]
    weights = [1, 1, 3, 3, 2, 2, 3, 3]  # favour diagonal and backwards
    for attempt in range(600):
        size = min(15, start + attempt // 150)
        g = [[""] * size for _ in range(size)]
        for w in words:
            for _ in range(300):
                dr, dc = random.choices(dirs, weights)[0]
                r, c = random.randrange(size), random.randrange(size)
                cells = [(r + dr*i, c + dc*i) for i in range(len(w))]
                if all(0 <= y < size and 0 <= x < size and g[y][x] in ("", w[i]) for i, (y, x) in enumerate(cells)):
                    for i, (y, x) in enumerate(cells):
                        g[y][x] = w[i]
                    break
            else:
                break
        else:
            # filler comes from the words' own letters, so they blend in
            fill = "".join(words)
            return {"words": words, "grid": [[x or random.choice(fill) for x in row] for row in g]}
    raise ValueError("Couldn't fit all the words. Remove a few.")

def fits(g, w, r, c, dr, dc):
    if (r-dr, c-dc) in g or (r+dr*len(w), c+dc*len(w)) in g:
        return -1
    crosses = 0
    for i, ch in enumerate(w):
        y, x = r + dr*i, c + dc*i
        if (y, x) in g:
            # only cross a word running the other way
            if g[y, x][0] != ch or (dr, dc) in g[y, x][1]:
                return -1
            crosses += 1
        elif (y+dc, x+dr) in g or (y-dc, x-dr) in g:
            return -1
    ys = [k[0] for k in g] + [r, r + dr*(len(w)-1)]
    xs = [k[1] for k in g] + [c, c + dc*(len(w)-1)]
    return crosses if max(ys)-min(ys) < 15 and max(xs)-min(xs) < 15 else -1

def make_cross(items):
    words = [(basic(w).upper(), clue) for w, clue in items]
    if not words or any(not 2 <= len(w) <= 15 for w, _ in words) or len({w for w, _ in words}) != len(words):
        raise ValueError("Words must be different and 2-15 characters.")
    best = None
    for attempt in range(300):
        todo = sorted(words, key=lambda x: -len(x[0]) + random.random() * (attempt % 8))
        g, placed = {}, []
        def put(w, clue, r, c, d):
            for i, ch in enumerate(w):
                k = (r + d[0]*i, c + d[1]*i)
                g.setdefault(k, (ch, set()))[1].add(d)
            placed.append((w, clue, r, c, d))
        put(*todo.pop(0), 0, 0, (0, 1))
        stuck = 0
        while todo and stuck < len(todo):
            w, clue = todo.pop(0)
            options = []
            for (y, x), (ch, ds) in g.items():
                for i, letter in enumerate(w):
                    if letter == ch:
                        for d in ((0,1), (1,0)):
                            r, c = y - d[0]*i, x - d[1]*i
                            n = fits(g, w, r, c, *d)
                            if n > 0:
                                options.append((n, random.random(), r, c, d))
            if options:
                put(w, clue, *max(options)[2:])
                stuck = 0
            else:
                todo.append((w, clue))
                stuck += 1
        ys, xs = [k[0] for k in g], [k[1] for k in g]
        h, wd = max(ys)-min(ys)+1, max(xs)-min(xs)+1
        score = (len(placed), -(h*wd) - abs(h-wd)*3)
        if not best or score > best[0]:
            best = (score, placed, min(ys), min(xs))
    _, placed, top, left = best
    missing = {w for w, _ in words} - {p[0] for p in placed}
    if missing:
        raise ValueError("Couldn't connect: " + ", ".join(sorted(missing)) + ". Swap them for words sharing letters with the others.")
    starts = sorted({(r, c) for _, _, r, c, _ in placed})
    cells, clues, answers = {}, [], []
    for w, clue, r, c, d in placed:
        for i, ch in enumerate(w):
            cells[f"{r-top+1+d[0]*i},{c-left+1+d[1]*i}"] = ch
        clues.append({"r": r-top+1, "c": c-left+1, "d": "a" if d == (0,1) else "d", "clue": clue,
                      "len": len(w), "n": starts.index((r, c)) + 1})
        answers.append(f"{clue}: {w}")
    return {"cells": cells, "clues": clues, "answers": answers}
