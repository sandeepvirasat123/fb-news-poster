# Smart trigger: post news within a few minutes (free, repo stays private)

A small free Cloudflare Worker checks the news feeds and live matches **every 3 minutes**.
It starts the GitHub bot **only when there is something new**:

| What happens | When the bot runs |
|---|---|
| New cricket story in any feed | Within ~3–6 min |
| India / IPL / WPL / ICC match live or starting | Every 10 min |
| Nothing new | Once an hour |
| 12 AM – 7 AM IST | Only for live matches |

At most 45 runs a day, so GitHub's 2,000 free minutes are enough. It makes no CricketData API calls.

## Setup (about 10 min, works on iPhone in Safari or Chrome)

**1. GitHub token** (github.com → Settings → Developer settings → Fine-grained tokens → Generate new token)
- Repository access: only `fb-news-poster`
- Permissions: **Actions: Read and write**, **Contents: Read-only**
- Copy the token.

**2. KV storage** (dash.cloudflare.com → Storage & Databases → KV → Create)
- Name: `cfz-trigger` → Create.

**3. The Worker** (Compute → Workers & Pages → Create → Start with Hello World)
- Name: `cfz-trigger` → Deploy → **Edit code**
- Delete everything, paste the full contents of `smart-trigger/worker.js` from this repo → **Deploy**.

**4. Settings of the Worker**
- Settings → Bindings → Add → **KV namespace** → Variable name `STATE` → pick `cfz-trigger`.
- Settings → Variables and Secrets → Add:
  - `GH_TOKEN` (type Secret) = token from step 1
  - `GH_REPO` (Text) = `sandeepvirasat123/fb-news-poster`
  - `RUN_KEY` (Secret) = any password you choose, e.g. `cfz2026`
- Settings → Trigger events → Add → **Cron Triggers** → `*/3 * * * *` → Add.

**5. Test**
Open `https://cfz-trigger.<your-name>.workers.dev/?key=YOUR_RUN_KEY` in the browser.
- You should see `"status": 204` (bot started) or `"nothing new"`.
- `&run=1` at the end starts the bot right away.
- In GitHub → Actions you will see a new "news-poster" run.

**6. Turn off cron-job.org** once you see runs coming from the Worker (otherwise both run and use minutes).

## Changing behaviour (optional variables on the Worker)
`MAX_RUNS_PER_DAY` (45) · `LIVE_EVERY_MIN` (10) · `IDLE_EVERY_MIN` (60) · `MIN_GAP_MIN` (6) · `QUIET_START_IST` (0) · `QUIET_END_IST` (7)
