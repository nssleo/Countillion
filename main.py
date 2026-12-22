import os, io, json, time, hmac, base64, secrets, asyncio, sqlite3, datetime as dt
from contextlib import asynccontextmanager
from urllib.parse import urlencode
import aiohttp, discord
from discord import app_commands
from discord.ext import tasks
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from PIL import Image, ImageDraw, ImageFont
from puzzles import TIERS, norm, parse_countillion, make_search, parse_cross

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
    rows = run("SELECT name,data FROM plays WHERE day=? AND kind='countillion'", (day,))
    done = [(n, json.loads(d)) for n, d in rows]
    return sorted([(n, sum(a["pts"] for a in d["answers"])) for n, d in done if len(d["answers"]) == 7],
                  key=lambda x: -x[1])[:10]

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
    lines = []
    for q in d:
        lines.append(f"**{q['prompt']}**")
        for t, (name, pts) in enumerate(TIERS):
            words = [w for i, w in q["answers"].values() if i == t]
            if words:
                lines.append(f"{name} ({pts}): {', '.join(words)}")
    return "\n".join(lines)

def board_image(day, rows):
    img = Image.new("RGB", (800, 140 + 52 * max(len(rows), 1)), "#101a33")
    draw = ImageDraw.Draw(img)
    big, small = ImageFont.load_default(44), ImageFont.load_default(28)
    draw.text((40, 30), f"Countillion {day}", font=big, fill="#ffc233")
    for i, (name, pts) in enumerate(rows):
        y = 110 + 52 * i
        draw.text((40, y), f"{i + 1}. {name[:30]}", font=small, fill="white")
        draw.text((760, y), str(pts), font=small, fill="#ffc233", anchor="ra")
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

class Editor(discord.ui.Modal):
    def __init__(self, kind, day, parser, hint):
        super().__init__(title=f"{kind} {day}")
        self.kind, self.day, self.parser = kind, day, parser
        self.box = discord.ui.TextInput(label="Puzzle", style=discord.TextStyle.paragraph, placeholder=hint[:100])
        self.add_item(self.box)

    async def on_submit(self, i):
        if run("SELECT 1 FROM plays WHERE day=? AND kind=?", (self.day, self.kind)):
            return await i.response.send_message("People have already played this one, so it's locked.", ephemeral=True)
        try:
            data = self.parser(self.box.value)
        except (ValueError, IndexError) as e:
            return await i.response.send_message(f"Not saved: {e}\n```{self.box.value[:1500]}```", ephemeral=True)
        run("INSERT INTO puzzles VALUES(?,?,?) ON CONFLICT(day,kind) DO UPDATE SET data=excluded.data",
            (self.day, self.kind, json.dumps(data)))
        run("DELETE FROM flags WHERE day=? AND tag=?", (self.day, "posted:" + self.kind))
        await i.response.send_message(f"Saved {self.kind} for {self.day}.", ephemeral=True)

def add_set(name, parser, hint):
    async def cmd(i: discord.Interaction, date: str = ""):
        if not await allowed(i):
            return
        try:
            day = dt.date.fromisoformat(date or today()).isoformat()
        except ValueError:
            return await i.response.send_message("Use YYYY-MM-DD.", ephemeral=True)
        await i.response.send_modal(Editor(name, day, parser, hint))
    tree.add_command(app_commands.Command(name=name, description=f"Set the {name}", callback=cmd))

add_set("countillion", parse_countillion, "Question | drop: a, b | run: c | classic: d | speedrun: e | 10k: f (7 lines)")
add_set("wordsearch", make_search, "count, digit, streak")
add_set("crossword", parse_cross, "word,row,column,across or down,clue")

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
    return {**user(req), "day": today()}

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
    if s["start"] and i < 7:
        late = time.time() - s["start"] > 32
        if late or body.get("i") == i:
            text = "" if late else str(body.get("answer", ""))[:80]
            hit = qs[i]["answers"].get(norm(text))
            s["answers"].append({"q": qs[i]["prompt"], "a": text, "tier": hit[0] if hit else None,
                                 "pts": TIERS[hit[0]][1] if hit else 0})
            s["start"], i = None, i + 1
            keep("countillion", u, s)
            if i == 7:
                asyncio.create_task(grant(today(), "countillion", u["id"]))
    if i == 7:
        return {"done": True, "answers": s["answers"], "board": leaders(today())}
    if body.get("start") and not s["start"]:
        s["start"] = time.time()
        keep("countillion", u, s)
    if not s["start"]:
        return {"i": i}
    return {"i": i, "prompt": qs[i]["prompt"], "left": max(0, int(30 - (time.time() - s["start"])))}

@app.post("/api/wordsearch")
async def wordsearch(req: Request, body: dict):
    u, d = user(req), need("wordsearch")
    found = state("wordsearch", u, {})
    path = body.get("path")
    if isinstance(path, list) and 0 < len(path) <= 12:
        n = len(d["grid"])
        if all(isinstance(p, int) and 0 <= p < n * n for p in path):
            steps = {(b // n - a // n, b % n - a % n) for a, b in zip(path, path[1:])}
            word = "".join(d["grid"][p // n][p % n] for p in path)
            hit = next((w for w in d["words"] if w in (word, word[::-1])), None)
            if hit and len(steps) <= 1 and all(max(abs(y), abs(x)) == 1 for y, x in steps):
                found[hit] = path
                keep("wordsearch", u, found)
                if len(found) == len(d["words"]):
                    asyncio.create_task(grant(today(), "wordsearch", u["id"]))
    return {**d, "found": found}

@app.post("/api/crossword")
async def crossword(req: Request, body: dict):
    u, d = user(req), need("crossword")
    s = state("crossword", u, {"got": {}, "done": False})
    out = {"cells": list(d["cells"]), "clues": d["clues"]}
    if isinstance(body.get("cells"), dict) and not s["done"]:
        s["got"] = {k: str(body["cells"].get(k, ""))[:1].upper() for k in d["cells"]}
        out["wrong"] = [k for k, v in d["cells"].items() if s["got"][k] != v]
        s["done"] = not out["wrong"]
        keep("crossword", u, s)
        if s["done"]:
            asyncio.create_task(grant(today(), "crossword", u["id"]))
    return {**out, **s}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(env("PORT", "8000")))
