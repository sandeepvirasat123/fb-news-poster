# CricketFeverZone Auto-Poster — Setup (one time, ~20 minutes, 100% free)

Once set up, it runs every hour on GitHub's servers (your laptop can be off),
picks the newest cricket news from the feeds in `config.json`, and posts 2 stories per
run to your Facebook Page. It never posts the same story twice.

---

## Step 0 — Create the Page (2 min)
Facebook does not let apps create Pages, so do this by hand: Facebook app → Menu → **Pages → Create** → name **CricketFeverZone** → category **Sports & Recreation** (or *Fan Page*) → add a profile picture + cover → Create. Use this Page in Step 2.

## Step 1 — Create a Meta app (5 min)
1. Open https://developers.facebook.com → log in with the account that is **admin of your Page**.
2. **My Apps → Create App** → use case: **"Manage everything on your Page"** (or type *Business*) → give it a name like `My News Poster` → Create.
3. In the app: **App settings → Basic** → copy **App ID** and **App Secret** (keep the secret private).

> You do NOT need App Review: you are an admin of both the app and the Page, so it works for your own Page while the app stays in development mode.

## Step 2 — Get a never-expiring Page token (5 min)
1. Open **Graph API Explorer**: https://developers.facebook.com/tools/explorer
2. Top right: choose your app. Under **Permissions** add:
   `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `pages_manage_metadata`
3. Click **Generate Access Token** → allow → **select your news Page** in the popup.
4. Copy the token shown (this is a *short* user token, valid ~1 hour).
5. Turn it into a permanent Page token. On any computer with Python:
   ```bash
   # Windows PowerShell: use  $env:FB_APP_ID="..."  instead of export
   export FB_APP_ID="your app id"
   export FB_APP_SECRET="your app secret"
   export FB_USER_TOKEN="token from step 4"
   python news_poster.py --get-token
   ```
   It prints each Page with its **FB_PAGE_ID** and **FB_PAGE_TOKEN** (never expires).

   *(No Python handy? You can open Google Colab, upload `news_poster.py` + `config.json`, and run the same thing with `os.environ[...] = ...`.)*

## Step 3 — Put it on GitHub (5 min)
1. Create a new **private** repo, e.g. `fb-news-poster` (or a folder in your existing repo).
2. Upload: `news_poster.py`, `config.json`, and `.github/workflows/news-poster.yml`
   (keep the `.github/workflows/` folder path exactly).
3. Repo → **Settings → Secrets and variables → Actions → New repository secret**:
   - `FB_PAGE_ID` = the Page ID
   - `FB_PAGE_TOKEN` = the Page token
4. Repo → **Settings → Actions → General → Workflow permissions** → choose **Read and write** → Save.

## Step 4 — Check, then go live
1. Repo → **Actions** tab → *FB News Auto-Poster* → **Run workflow** → mode `check` → Run.
   Open the run log. You want to see:
   ```
   ✅ Token works for Page: <your page>
   ✅ Permissions: ... pages_manage_posts ...
   ✅ Token never expires
   ✅ Google News India (Hindi): 38 items ...
   ```
2. Run again with mode `dry-run` → the log shows the exact posts it would make.
3. Run with mode `post` → check your Page. 🎉
4. From now on it runs **every hour automatically**.

---

## Posters (new)
Every post is now a **1080×1350 poster image** with the CricketFeverZone brand bar, a CRICKET NEWS tag,
the headline (Hindi or English), the date and the source, and the full caption + "Read more" link below it.

Where the picture comes from (`poster.image_source` in `config.json`):
- `"article_then_ai"` (default): article photo from the feed/article page → if none, a free **AI-generated**
  cricket scene (Pollinations.ai, marked "AI-generated image" on the poster) → if that fails, a branded design.
- `"ai_only"`: always an AI image. Safer for copyright, because news photos are often owned by Getty/PTI/BCCI
  and owners can report your posts to Facebook.
- `"article_only"`: article photo, or the branded design.

AI images never show real players (on purpose), only generic cricket scenes.
Optional: get a free key at enter.pollinations.ai and add it as secret `POLLINATIONS_TOKEN` (faster, no limits).

See the posters: Actions → any run → **Artifacts → posters** (kept 7 days). Run mode `dry-run` to preview
posters without posting anything.

Change the look in `config.json → poster`: `brand`, `tag`, `handle`, `accent` (colour, e.g. `"#00E676"`).

## Customize (edit `config.json` on GitHub)
| Setting | What it does |
|---|---|
| `feeds` | News sources. Any RSS URL works. Topic feed from Google News: `https://news.google.com/rss/search?q=cricket&hl=hi&gl=IN&ceid=IN:hi` (change `cricket`) |
| `max_posts_per_run` | Posts per hour (default 2 → ~48/day). Keep it ≤3 so FB doesn't treat the Page as spam. |
| `max_age_hours` | Ignore news older than this |
| `include_keywords` | Only post stories containing one of these words (empty = everything) |
| `exclude_keywords` | Never post stories with these words |
| `post_style` | `"link"` = link post with preview card (default). `"photo"` = posts the article image with caption |
| `post_template` | Text layout. Placeholders: `{title}` `{summary}` `{source}` `{link}` `{hashtags}` |
| `hashtags` | Added to every post |

Change how often it runs: edit the `cron:` line in `.github/workflows/news-poster.yml`
(`"17 */2 * * *"` = every 2 hours, `"17 2-16 * * *"` = hourly from 7:47 AM to 9:47 PM IST).

## If something breaks
- GitHub emails you when a run fails. Open **Actions** → the red run → read the log.
- `Facebook error 190` → token invalid (password changed / removed app). Redo Step 2 and update the `FB_PAGE_TOKEN` secret.
- `Facebook error 200` or `10` → a permission is missing. Redo Step 2 with all 4 permissions ticked.
- "This token belongs to <your name>" → you used the user token; use the **Page** token printed by `--get-token`.
- GitHub pauses scheduled workflows after **60 days without repo activity**. The bot's own commits to `posted.json` normally keep it active; if it ever pauses, click *Enable workflow* in the Actions tab.

## Good to know
- Posts contain headline + short summary + link to the original article — never the full article. That keeps you clear of copyright problems and is what Facebook expects from news Pages.
- `posted.json` is the memory of what's been posted. Don't delete it (or old stories get re-posted).

## Reach settings (Dec 2026 update)
- `post_style`: `"link"` (current) = long text post with bold headline + the news card from the site. `"poster"` = image posters (see above).
- **Your own logo:** upload a square PNG named `logo.png` to the repo root and it replaces the bat icon in the footer.
- 1 post per hour, 6:47 AM – 10:47 PM IST (17/day). Change the `cron:` line to post more or less.
- Captions end with a question to get comments (edit `questions` in config.json).
- The article link goes in the **first comment**, because Facebook shows link-free posts to more people.
  This needs the permission **pages_manage_engagement**: regenerate the token (Step 2) with it ticked
  and update the `FB_PAGE_TOKEN` secret. Without it, the link is put in the caption instead.

## Free AI images with Cloudflare (recommended, 10 minutes)
Each poster gets an AI picture made for that news story: a free text AI turns the headline into a scene,
then the free Flux image model draws it. Free plan: 10,000 "neurons" a day, about 170 images, more than you need.
No real players are drawn (anonymous players only), to avoid fake-looking news photos.

1. Sign up free at **dash.cloudflare.com** (no card needed).
2. Your **Account ID**: on the dashboard home, open the ⋮ menu next to your account name and tap **Copy account ID**,
   or open **AI → Workers AI → Use REST API**, where it's shown.
3. Create the token: **AI → Workers AI → Use REST API → Create a Workers AI API Token** → Create → copy the token
   (it's shown only once).
4. GitHub repo → Settings → Secrets and variables → Actions → add:
   - `CF_ACCOUNT_ID` = the account ID
   - `CF_API_TOKEN` = the token
5. Actions → Run workflow → mode `check` → you should see "✅ Cloudflare AI works".

Picture order (`poster.image_source`): `"ai_then_article"` (default) = AI picture, article photo if AI fails.
Others: `"article_then_ai"`, `"ai_only"`, `"article_only"`.

## Fan engagement + auto-replies (Dec 2026)
- **No fresh news for 90 min (8 AM–10 PM IST)?** The bot posts a fan question, "your pick" or a
  "Did you know?" cricket record (max 6/day). Edit/add them in `engagement.py`.
- **Auto-reply:** new comments on posts from the last 48 h get a short friendly reply (AI-written in the
  commenter's language, or a template). Links, Telegram/WhatsApp, betting spam are ignored.
  Needs 2 more token permissions: **pages_read_user_content** and **pages_manage_engagement**
  (redo Step 2 with them ticked, update the `FB_PAGE_TOKEN` secret).
- Settings in `config.json`: `engagement` and `auto_reply`.

## Monetization-ready mode (Dec 2026)
- Every news post is **written in our own words** by the free AI (headline, 2–3 line summary,
  "why it matters"). Safety checks: no numbers that aren't in the source, no copied 8-word runs.
  If a story can't be written safely it is skipped (never posted with copied text).
- **No photos from news sites.** Pictures: free Wikimedia photo of the player (with author + licence
  credit in the caption) → labelled AI image → branded design.
- 3 caption formats and 2 poster styles rotate, so posts don't all look the same.
- A fan post (question / your pick / did you know) after every 3 news posts, plus when there's no news.
- Max 20 posts a day, 3 hashtags, no "comment below" lines on news posts.

## Live scorecards (Dec 2026)
Scorecard posters for followed matches: 🔴 LIVE (big matches, every 90 min, max 3 per match),
⏸️ INNINGS BREAK, 🌙 STUMPS (Tests), 🏆 RESULT. Max 12 a day. Data: CricketData.org free plan (100 hits/day;
the bot uses 1 per run).
Setup: sign up free at **cricketdata.org** → copy your API key from the dashboard → GitHub repo →
Settings → Secrets → Actions → add **`CRICKETDATA_API_KEY`**.
Which matches: `config.json → scores.follow` (teams/leagues), `skip`, and `live_updates_for`.

## SEO + viral settings (Dec 2026)
- `seo.py`: every post gets up to 5 hashtags built from the real names in the story (players, #INDvAUS-style
  match tags, series like #IPL #BGT #WorldCup) + #CricketFeverZone. Unrelated "trending" tags are never added
  (Facebook demotes that). Add players/topics to the STARS / TOPICS lists.
- The AI writes a factual hook as the first line (the part people see before "See more").
- Stories about star players / India / big events are posted first (`viral_first` in config.json).


## Faster posting: smart trigger
See `smart-trigger/README.md` — a free Cloudflare Worker starts the bot within ~3-6 min of new news, every 10 min during live matches, hourly otherwise. Repo stays private.
