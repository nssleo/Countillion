import os, io, json, math, time, hmac, base64, secrets, asyncio, sqlite3, datetime as dt
from contextlib import asynccontextmanager
from urllib.parse import urlencode
import aiohttp, discord
from discord import app_commands
from discord.ext import tasks
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageDraw, ImageFont
import builder
from puzzles import TIERS, match, respell

env = os.environ.get
DB_URL, BASE = env("DATABASE_URL"), env("BASE_URL", "http://localhost:8000").rstrip("/")
KEY = env("SECRET_KEY", secrets.token_hex()).encode()
KINDS = ("countillion", "crossword", "wordsearch")

# ---------- database ----------
def run(sql, args=()):
    if DB_URL:
        import psycopg2
        con, sql = psycopg2.connect(DB_URL), sql.replace("?", "%s")
    else:
        con = sqlite3.connect("puzzles.db")
    try:
        cur = con.cursor()
        cur.execute(sql, args)
        rows = cur.fetchall() if cur.description else []
        con.commit()
        return rows
    finally:
        con.close()

run("CREATE TABLE IF NOT EXISTS puzzles(day TEXT, kind TEXT, data TEXT, PRIMARY KEY(day,kind))")
run("CREATE TABLE IF NOT EXISTS plays(day TEXT, kind TEXT, uid TEXT, name TEXT, data TEXT, PRIMARY KEY(day,kind,uid))")
run("CREATE TABLE IF NOT EXISTS flags(day TEXT, tag TEXT, PRIMARY KEY(day,tag))")

def today(offset=0):
    return (dt.datetime.now(dt.timezone.utc).date() + dt.timedelta(offset)).isoformat()

def load(day, kind):
    r = run("SELECT data FROM puzzles WHERE day=? AND kind=?", (day, kind))
    return json.loads(r[0][0]) if r else None

def flag(day, tag):
    run("INSERT INTO flags VALUES(?,?) ON CONFLICT DO NOTHING", (day, tag))

def flagged(day, tag):
    return bool(run("SELECT 1 FROM flags WHERE day=? AND tag=?", (day, tag)))

def leaders(day):
    rows = run("SELECT name,data,uid FROM plays WHERE day=? AND kind='countillion'", (day,))
    done = [(n, json.loads(d), u) for n, d, u in rows]
    return sorted([(n, sum(a["pts"] for a in d["answers"]), u) for n, d, u in done if len(d["answers"]) == len(load(day, "countillion") or [])],
                  key=lambda x: -x[1])[:10]

run("CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, data TEXT)")
DEFAULT_SCORING = {"points": [t[1] for t in TIERS], "ranks": [[0, "Newbie"], [100, "Lurker"], [200, "Counter"],
                   [300, "Run ping spammer"], [350, "Absolute demon"]]}

def scoring():
    r = run("SELECT data FROM settings WHERE key='scoring'")
    return json.loads(r[0][0]) if r else DEFAULT_SCORING

# ---------- bot ----------
client = discord.Client(intents=discord.Intents.default())
tree = app_commands.CommandTree(client)

async def channel(name):
    cid = int(env(name))
    return client.get_channel(cid) or await client.fetch_channel(cid)

async def member(uid):
    g = client.get_guild(int(env("GUILD_ID"))) or await client.fetch_guild(int(env("GUILD_ID")))
    return await g.fetch_member(int(uid))

async def grant(day, kind, uid):
    try:
        await (await member(uid)).add_roles(discord.Object(int(env("ROLE_" + kind.upper()))))
        flag(day, f"role:{kind}:{uid}")
    except Exception as e:
        print("role failed:", e)

def answer_text(kind, d):
    if kind == "crossword":
        return "\n".join(d["answers"])
    if kind == "wordsearch":
        return ", ".join(d["words"])
    lines, points = [], scoring()["points"]
    for q in d:
        lines.append(f"**{q['prompt']}**")
        for t, ((name, _), pts) in enumerate(zip(TIERS, points)):
            words = [w for i, w in q["answers"].values() if i == t]
            if words:
                lines.append(f"{name} ({pts}): {', '.join(words)}")
    return "\n".join(lines)

def board_image(day, rows):
    img = Image.new("RGB", (800, 140 + 52 * max(len(rows), 1)), "#000000")
    draw = ImageDraw.Draw(img)
    big, small = ImageFont.load_default(44), ImageFont.load_default(28)
    draw.text((40, 30), f"Countillion {day}", font=big, fill="#ffffff")
    for i, (name, pts, _) in enumerate(rows):
        y = 110 + 52 * i
        draw.text((40, y), f"{i + 1}. {name[:30]}", font=small, fill="white")
        draw.text((760, y), str(pts), font=small, fill="#ffffff", anchor="ra")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    buf.seek(0)
    return discord.File(buf, "leaderboard.png")

@tasks.loop(minutes=1)
async def daily():
    day, last = today(), today(-1)
    for d, tag in run("SELECT day,tag FROM flags WHERE day<? AND tag LIKE 'role:%'", (day,)):
        _, kind, uid = tag.split(":")
        try:
            # keep the role if they already finished again today
            if not flagged(day, tag):
                await (await member(uid)).remove_roles(discord.Object(int(env("ROLE_" + kind.upper()))))
        except discord.NotFound:
            pass
        except Exception as e:
            print("role removal failed:", e)
            continue
        run("DELETE FROM flags WHERE day=? AND tag=?", (d, tag))
    try:
        rows = leaders(last)
        if rows and not flagged(last, "board"):
            await (await channel("CH_LEADERBOARD")).send(file=board_image(last, rows))
            flag(last, "board")
    except Exception as e:
        print("leaderboard failed:", e)
    for kind in KINDS:
        data = load(day, kind)
        if not data or flagged(day, "posted:" + kind):
            continue
        try:
            ch = await channel("CH_" + kind.upper())
            text = f"**{kind.title()} answers, {day}**\n" + answer_text(kind, data)
            for i in range(0, len(text), 1900):
                await ch.send(text[i:i + 1900], allowed_mentions=discord.AllowedMentions.none())
            flag(day, "posted:" + kind)
        except Exception as e:
            print("answers failed:", e)

async def allowed(i):
    ok = str(i.user.id) == env("OWNER_ID") or any(str(r.id) == env("ADMIN_ROLE_ID") for r in getattr(i.user, "roles", []))
    if not ok:
        await i.response.send_message("You need the puzzle setter role.", ephemeral=True)
    return ok

builder.setup(tree, run, allowed, today)

class Scoring(discord.ui.Modal, title="Points and ranks"):
    def __init__(self):
        super().__init__()
        s = scoring()
        self.points = discord.ui.TextInput(label="Drop, run, classic run, speedrun, 10k pace",
                                           default=", ".join(map(str, s["points"])))
        self.ranks = discord.ui.TextInput(label="Ranks: score then name (for 7 questions)", style=discord.TextStyle.paragraph,
                                          default="\n".join(f"{n} {name}" for n, name in s["ranks"]))
        self.add_item(self.points)
        self.add_item(self.ranks)

    async def on_submit(self, i):
        try:
            points = [int(x) for x in self.points.value.split(",")]
            ranks = sorted([int(a), b.strip()] for a, b in (l.split(None, 1) for l in self.ranks.value.splitlines() if l.strip()))
            if len(points) != 5 or min(points) < 0 or max(points) > 1000 or not ranks or ranks[0][0] != 0:
                raise ValueError
        except ValueError:
            return await i.response.send_message(
                "Not saved. Use five numbers from 0 to 1000, and one rank per line starting at 0.\n"
                f"```{self.points.value}\n{self.ranks.value}```"[:1900], ephemeral=True)
        run("INSERT INTO settings VALUES('scoring',?) ON CONFLICT(key) DO UPDATE SET data=excluded.data",
            (json.dumps({"points": points, "ranks": ranks}),))
        await i.response.send_message("Saved. New answers use these points.", ephemeral=True)

@tree.command(name="scoring", description="Change rarity points and final ranks")
async def set_scoring(i: discord.Interaction):
    if await allowed(i):
        await i.response.send_modal(Scoring())

@client.event
async def on_ready():
    if not daily.is_running():
        await tree.sync()
        daily.start()

# ---------- login ----------
def sign(s):
    return hmac.new(KEY, s.encode(), "sha256").hexdigest()

def user(req):
    body, _, sig = req.cookies.get("s", "").partition(".")
    if not body or not hmac.compare_digest(sig.encode(), sign(body).encode()):
        raise HTTPException(401, "Log in with Discord to play.")
    return json.loads(base64.urlsafe_b64decode(body))

@asynccontextmanager
async def lifespan(app):
    task = asyncio.create_task(client.start(env("DISCORD_TOKEN"))) if env("DISCORD_TOKEN") else None
    yield
    if task:
        await client.close()

app = FastAPI(lifespan=lifespan)
app.mount("/rarities", StaticFiles(directory="static/rarities"))
app.mount("/avatars", StaticFiles(directory="static/avatars"))

@app.api_route("/", methods=["GET", "HEAD"])
def home():
    return FileResponse("static/index.html")

@app.get("/login")
def login():
    state = secrets.token_urlsafe()
    r = RedirectResponse("https://discord.com/oauth2/authorize?" + urlencode(dict(
        client_id=env("CLIENT_ID"), redirect_uri=BASE + "/callback", response_type="code", scope="identify", state=state)))
    r.set_cookie("state", state, httponly=True, max_age=600, samesite="lax")
    return r

@app.get("/callback")
async def callback(req: Request, code: str = "", state: str = ""):
    if not code or state != req.cookies.get("state"):
        return RedirectResponse("/")
    async with aiohttp.ClientSession() as s:
        async with s.post("https://discord.com/api/oauth2/token", data=dict(
                client_id=env("CLIENT_ID"), client_secret=env("CLIENT_SECRET"), grant_type="authorization_code",
                code=code, redirect_uri=BASE + "/callback")) as res:
            token = (await res.json()).get("access_token")
        async with s.get("https://discord.com/api/users/@me", headers={"Authorization": f"Bearer {token}"}) as res:
            me = await res.json()
    if "id" not in me:
        raise HTTPException(400, "Discord login failed. Try again.")
    name = me.get("global_name") or me["username"]
    try:
        name = (await member(me["id"])).display_name
    except Exception:
        pass
    body = base64.urlsafe_b64encode(json.dumps({"id": me["id"], "name": name}).encode()).decode()
    r = RedirectResponse("/")
    r.set_cookie("s", f"{body}.{sign(body)}", httponly=True, secure=BASE.startswith("https"), samesite="lax", max_age=2592000)
    return r

@app.get("/api/me")
async def me(req: Request):
    return {**user(req), "day": today(), **scoring()}

@app.get("/api/leaderboard")
async def leaderboard(req: Request):
    user(req)
    mine = run("SELECT data FROM plays WHERE day=? AND kind='countillion' AND uid=?", (today(), user(req)["id"]))
    total = len(load(today(), "countillion") or [])
    return {"countillion": leaders(today()), "crossword": fastest("crossword"), "wordsearch": fastest("wordsearch"),
            "unlocked": bool(total and mine and len(json.loads(mine[0][0])["answers"]) == total)}

@app.get("/landmarks.json")
def landmarks():
    return FileResponse("static/landmarks.json")

@app.get("/icon.svg")
def icon():
    return FileResponse("static/icon.svg")

@app.get("/api/player/{uid}")
async def player(req: Request, uid: str):
    me = user(req)
    total = len(load(today(), "countillion") or [])
    def answers(who):
        r = run("SELECT name,data FROM plays WHERE day=? AND kind='countillion' AND uid=?", (today(), who))
        return (r[0][0], json.loads(r[0][1])["answers"]) if r else ("", [])
    if not total or len(answers(me["id"])[1]) < total:
        raise HTTPException(403, "Finish today's Countillion to see other players' answers.")
    name, got = answers(uid)
    if len(got) < total:
        raise HTTPException(404, "No finished result for that player.")
    return {"name": name, "answers": with_pct(got)}

def with_pct(answers):
    """Adds the share of today's players who gave the same counted answer to each question."""
    rows = run("SELECT data FROM plays WHERE day=? AND kind='countillion'", (today(),))
    everyone = [json.loads(r[0])["answers"] for r in rows]
    for i, a in enumerate(answers):
        got = [p[i] for p in everyone if len(p) > i]
        a["pct"] = round(100 * sum(x["as"] == a["as"] for x in got) / len(got)) if a["as"] and got else None
    return answers

@app.get("/api/answers/{i}")
async def question_answers(req: Request, i: int):
    u, qs = user(req), load(today(), "countillion") or []
    rows = run("SELECT uid,data FROM plays WHERE day=? AND kind='countillion'", (today(),))
    plays = {uid: json.loads(d)["answers"] for uid, d in rows}
    if not qs or len(plays.get(u["id"], [])) < len(qs):
        raise HTTPException(403, "Finish today's Countillion to see the answers.")
    if not 0 <= i < len(qs):
        raise HTTPException(404, "No such question.")
    got = [p[i]["as"] for p in plays.values() if len(p) > i]
    tiers = [[] for _ in TIERS]
    for tier, word in qs[i]["answers"].values():
        tiers[tier].append({"word": word, "pct": round(100 * got.count(word) / len(got))})
    return {"prompt": qs[i]["prompt"], "tiers": tiers}

# ---------- games ----------
def state(kind, u, default):
    r = run("SELECT data FROM plays WHERE day=? AND kind=? AND uid=?", (today(), kind, u["id"]))
    return json.loads(r[0][0]) if r else default

def keep(kind, u, data):
    run("INSERT INTO plays VALUES(?,?,?,?,?) ON CONFLICT(day,kind,uid) DO UPDATE SET data=excluded.data",
        (today(), kind, u["id"], u["name"], json.dumps(data)))

def need(kind):
    d = load(today(), kind)
    if not d:
        raise HTTPException(404, "Today's puzzle isn't set yet. Check back soon.")
    return d

# async handlers with no awaits between read and write, so double clicks can't race
@app.post("/api/countillion")
async def countillion(req: Request, body: dict):
    u, qs = user(req), need("countillion")
    s = state("countillion", u, {"answers": [], "start": None})
    i = len(s["answers"])
    if s["start"] and i < len(qs):
        spent = time.time() - s["start"]
        late = spent > 32
        if late or body.get("i") == i:
            text = "" if late else str(body.get("answer", ""))[:80]
            hit = match(text, qs[i]["answers"])
            # a wrong answer costs nothing but time; only the clock running out records a miss
            if not hit and spent < 29.5:
                return {"wrong": True}
            # a corrected spelling is shown first, and only dives once the player locks it in
            if respell(text, qs[i]["answers"]) and spent < 29.5:
                return {"suggest": hit[1]}
            s["answers"].append({"q": qs[i]["prompt"], "a": text, "as": hit[1] if hit else None,
                                 "tier": hit[0] if hit else None, "pts": scoring()["points"][hit[0]] if hit else 0})
            s["start"], i = None, i + 1
            keep("countillion", u, s)
            if i == len(qs):
                asyncio.create_task(grant(today(), "countillion", u["id"]))
    if i == len(qs):
        return {"done": True, "total": sum(a["pts"] for a in s["answers"]), "answers": with_pct(s["answers"]), "last": s["answers"][-1], "board": leaders(today())}
    if body.get("start") and not s["start"]:
        s["start"] = time.time()
        keep("countillion", u, s)
    if not s["start"]:
        return {"i": i, "n": len(qs), "last": with_pct(s["answers"])[-1] if i else None, "total": sum(a["pts"] for a in s["answers"])}
    return {"i": i, "n": len(qs), "prompt": qs[i]["prompt"], "left": max(0, math.ceil(30 - (time.time() - s["start"]))),
            "total": sum(a["pts"] for a in s["answers"])}

def fastest(kind):
    rows = run("SELECT name,data FROM plays WHERE day=? AND kind=?", (today(), kind))
    done = [(n, json.loads(d).get("time")) for n, d in rows]
    return sorted([x for x in done if x[1] is not None], key=lambda x: x[1])[:10]

def finish(kind, u, s):
    s["time"] = round(time.time() - s["start"], 1)
    asyncio.create_task(grant(today(), kind, u["id"]))

def timing(kind, s):
    if s.get("time") is None:
        return {"elapsed": time.time() - s["start"]}
    return {"time": s["time"], "board": fastest(kind)}

@app.post("/api/wordsearch")
async def wordsearch(req: Request, body: dict):
    u, d = user(req), need("wordsearch")
    s = state("wordsearch", u, {})
    if not s.get("start"):
        if not body.get("start"):
            return {"ready": False}
        s = {"found": {}, "start": time.time()}
        keep("wordsearch", u, s)
    path, n = body.get("path"), len(d["grid"])
    if s.get("time") is None and isinstance(path, list) and 0 < len(path) <= 15 \
            and all(isinstance(p, int) and 0 <= p < n * n for p in path):
        steps = {(b // n - a // n, b % n - a % n) for a, b in zip(path, path[1:])}
        word = "".join(d["grid"][p // n][p % n] for p in path)
        hit = next((w for w in d["words"] if w in (word, word[::-1])), None)
        if hit and len(steps) <= 1 and all(max(abs(y), abs(x)) == 1 for y, x in steps):
            s["found"][hit] = path
            if len(s["found"]) == len(d["words"]):
                finish("wordsearch", u, s)
            keep("wordsearch", u, s)
    return {**d, "found": s["found"], **timing("wordsearch", s)}

@app.post("/api/crossword")
async def crossword(req: Request, body: dict):
    u, d = user(req), need("crossword")
    s = state("crossword", u, {})
    if not s.get("start"):
        if not body.get("start"):
            return {"ready": False}
        s = {"got": {}, "start": time.time()}
        keep("crossword", u, s)
    out = {"cells": list(d["cells"]), "clues": d["clues"]}
    if isinstance(body.get("cells"), dict) and s.get("time") is None:
        s["got"] = {k: str(body["cells"].get(k, ""))[:1].upper() for k in d["cells"]}
        out["wrong"] = [k for k, v in d["cells"].items() if s["got"][k] != v]
        if not out["wrong"]:
            finish("crossword", u, s)
        keep("crossword", u, s)
    return {**out, "got": s["got"], **timing("crossword", s)}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(env("PORT", "8000")))
