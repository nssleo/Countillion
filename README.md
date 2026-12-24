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

## Making puzzles
Run /countillion, /crossword or /wordsearch (optional date YYYY-MM-DD), add items with the buttons, then press Publish.
Drafts are saved, so run the command again to carry on.

## Daily behaviour (midnight UTC)
Finisher roles are removed, yesterday's leaderboard is posted, today's answers are posted.

## Dive markers and avatars
Edit static/landmarks.json (points, title, holder, count, avatar). Keep the commas and quotes.
Put square PNG images in static/avatars using the file names in that file, e.g. bp.png.
Without an image, a letter circle is shown.

## Rarity icons
Put square transparent PNGs in static/rarities: drop.png, run.png, classic-run.png, speedrun.png, 10k-pace.png.

## Points and ranks
Run /scoring in Discord. Rank scores are for a 7-question game and scale to other lengths.
