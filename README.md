# Countillion

## Environment variables (add in Render)
DISCORD_TOKEN, CLIENT_ID, CLIENT_SECRET (Developer Portal)
BASE_URL        your site address, e.g. https://countillion.onrender.com
SECRET_KEY      any long random text (keeps people logged in)
DATABASE_URL    Neon connection string
GUILD_ID        server ID
OWNER_ID        your user ID
ADMIN_ROLE_ID   role allowed to set puzzles
ROLE_COUNTILLION, ROLE_CROSSWORD, ROLE_WORDSEARCH
CH_COUNTILLION, CH_CROSSWORD, CH_WORDSEARCH   answer channels
CH_LEADERBOARD

## Discord setup
- Developer Portal > OAuth2 > Redirects: add BASE_URL + /callback
- Give the bot Manage Roles, View Channel, Send Messages and Attach Files.
- Drag the bot's role above the three finisher roles.
- Answer channels: hide from @everyone, allow only the matching role.
  Allow the bot to view and send in them.

## Setting a Countillion (7 lines, one per question)
Name a counting milestone | drop: 100, 1000 | run: 10000 | classic: 500 | speedrun: 1337 | 10k: 6969

## Daily behaviour (midnight UTC)
Finisher roles are removed, yesterday's leaderboard is posted, today's answers are posted.
