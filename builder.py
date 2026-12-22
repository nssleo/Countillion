import json, datetime as dt
import discord
from puzzles import TIERS, build_countillion, make_search, make_cross

BUILD = {"countillion": build_countillion, "crossword": make_cross, "wordsearch": make_search}

def setup(tree, run, allowed, today):
    run("CREATE TABLE IF NOT EXISTS drafts(day TEXT, kind TEXT, data TEXT, PRIMARY KEY(day,kind))")

    def draft(day, kind):
        r = run("SELECT data FROM drafts WHERE day=? AND kind=?", (day, kind))
        return json.loads(r[0][0]) if r else []

    def store(day, kind, items):
        run("INSERT INTO drafts VALUES(?,?,?) ON CONFLICT(day,kind) DO UPDATE SET data=excluded.data",
            (day, kind, json.dumps(items)))

    def button(view, label, fn, style=discord.ButtonStyle.secondary):
        b = discord.ui.Button(label=label, style=style)
        b.callback = fn
        view.add_item(b)

    class Form(discord.ui.Modal):
        def __init__(self, title, fields, done):
            super().__init__(title=title)
            self.done = done
            self.boxes = [discord.ui.TextInput(label=name, max_length=size,
                          style=discord.TextStyle.paragraph if size > 100 else discord.TextStyle.short)
                          for name, size in fields]
            for b in self.boxes:
                self.add_item(b)

        async def on_submit(self, i):
            await self.done(i, *[b.value.strip() for b in self.boxes])

    def home(day, kind, note=""):
        items, view = draft(day, kind), discord.ui.View(timeout=900)
        noun = "question" if kind == "countillion" else "word"
        names = [x["prompt"] if kind == "countillion" else x[0] if kind == "crossword" else x for x in items]
        listing = "\n".join(f"{n+1}. {t}" for n, t in enumerate(names)) or "Nothing added yet."

        async def new(i):
            if kind == "countillion":
                async def start(i, prompt):
                    await question(i, day, {"prompt": prompt, "tiers": [[] for _ in TIERS]})
                await i.response.send_modal(Form("New question", [("Question", 200)], start))
                return
            async def add(i, word, clue=None):
                store(day, kind, draft(day, kind) + [[word, clue] if clue else word])
                await show(i, day, kind)
            fields = [("Word", 15)] + ([("Description", 100)] if kind == "crossword" else [])
            await i.response.send_modal(Form("New word (submit to finish)", fields, add))

        async def undo(i):
            store(day, kind, draft(day, kind)[:-1])
            await show(i, day, kind)

        async def publish(i, wipe=False):
            if not wipe and run("SELECT 1 FROM plays WHERE day=? AND kind=?", (day, kind)):
                confirm = discord.ui.View(timeout=300)
                async def yes(i):
                    await publish(i, True)
                async def no(i):
                    await show(i, day, kind)
                button(confirm, "Wipe results and republish", yes, discord.ButtonStyle.danger)
                button(confirm, "Cancel", no)
                return await i.response.edit_message(content=f"People have played {kind} on {day}. Republishing deletes all their results for it.", view=confirm)
            await i.response.defer()
            try:
                data = BUILD[kind](draft(day, kind))
            except ValueError as e:
                return await i.edit_original_response(content=f"Not published: {e}"[:1900], view=None)
            if wipe:
                # expiring the role flags makes the daily loop take the roles back
                run("UPDATE flags SET day='0000-00-00' WHERE day=? AND tag LIKE ?", (day, f"role:{kind}:%"))
                run("DELETE FROM plays WHERE day=? AND kind=?", (day, kind))
            run("INSERT INTO puzzles VALUES(?,?,?) ON CONFLICT(day,kind) DO UPDATE SET data=excluded.data",
                (day, kind, json.dumps(data)))
            run("DELETE FROM flags WHERE day=? AND tag=?", (day, "posted:" + kind))
            await i.edit_original_response(content=f"Published {kind} for {day}.", view=None)

        button(view, f"New {noun}", new, discord.ButtonStyle.primary)
        button(view, "Remove last", undo)
        button(view, "Publish", publish, discord.ButtonStyle.success)
        text = f"**{kind.title()} for {day}**\n{note}\n{listing}"
        return (text[:1900], view)

    async def show(i, day, kind, note=""):
        text, view = home(day, kind, note)
        await i.response.edit_message(content=text, view=view)

    async def question(i, day, q, note=""):
        view = discord.ui.View(timeout=900)
        for t, (name, pts) in enumerate(TIERS):
            def make(t=t, name=name):
                async def press(i):
                    async def add(i, value):
                        new = [a.strip() for a in value.splitlines() if a.strip()]
                        if t == 4:
                            q["tiers"][t] = new[:1]
                        else:
                            q["tiers"][t] += new
                        await question(i, day, q)
                    await i.response.send_modal(Form(f"{name} answer", [("One answer per line", 500)], add))
                return press
            button(view, f"{name} ({pts})", make())

        async def finish(i):
            if not all(q["tiers"]):
                return await question(i, day, q, "Every rarity needs at least one answer.")
            store(day, "countillion", draft(day, "countillion") + [q])
            await show(i, day, "countillion")

        async def cancel(i):
            await show(i, day, "countillion")

        button(view, "Finish question", finish, discord.ButtonStyle.success)
        button(view, "Cancel", cancel, discord.ButtonStyle.danger)
        lines = [f"{name}: {', '.join(q['tiers'][t]) or '-'}" for t, (name, _) in enumerate(TIERS)]
        text = f"**{q['prompt']}**\n{note}\n" + "\n".join(lines)
        await i.response.edit_message(content=text[:1900], view=view)

    for name in BUILD:
        def add(kind=name):
            async def cmd(i: discord.Interaction, date: str = ""):
                if not await allowed(i):
                    return
                try:
                    day = dt.date.fromisoformat(date or today()).isoformat()
                except ValueError:
                    return await i.response.send_message("Use YYYY-MM-DD.", ephemeral=True)
                text, view = home(day, kind)
                await i.response.send_message(text, view=view, ephemeral=True)
            tree.add_command(discord.app_commands.Command(name=kind, description=f"Build the {kind}", callback=cmd))
        add()
