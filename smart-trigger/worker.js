// CricketFeverZone smart trigger — a free Cloudflare Worker.
//
// Runs every 3 minutes (Cron Trigger "*/3 * * * *") and starts the GitHub
// "news-poster" workflow ONLY when there is something to post:
//   1. a new story appeared in one of the news feeds        -> start now
//   2. a followed match (India / IPL / WPL / ICC) is live,
//      or about to start                                    -> start every 10 min
//   3. nothing happened for a while                         -> start once an hour
// So news goes out ~3-6 minutes after it is published, the repo stays private,
// and GitHub's 2,000 free minutes a month are not used up.
//
// Settings (Worker -> Settings -> Variables and Secrets):
//   GH_TOKEN  (secret)  GitHub token: Actions read+write, Contents read-only
//   GH_REPO             sandeepvirasat123/fb-news-poster
//   KV binding  STATE   a KV namespace (any name) bound as STATE
//   RUN_KEY   (secret)  any password; needed to open the Worker URL
// Optional variables (defaults in brackets):
//   MAX_RUNS_PER_DAY [45]   LIVE_EVERY_MIN [10]   IDLE_EVERY_MIN [60]
//   MIN_GAP_MIN [6]         QUIET_START_IST [0]   QUIET_END_IST [7]

const FEEDS = [
  "https://feeds.feedburner.com/ndtvsports-cricket",
  "https://www.espncricinfo.com/rss/content/story/feeds/0.xml",
  "https://www.amarujala.com/rss/cricket.xml",
  "https://news.google.com/rss/search?q=cricket+when:1d&hl=en-IN&gl=IN&ceid=IN:en",
  "https://news.google.com/rss/search?q=%22Team+India%22+OR+%22Rohit+Sharma%22+OR+%22Virat+Kohli%22+when:1d&hl=en-IN&gl=IN&ceid=IN:en",
  "https://news.google.com/rss/search?q=%E0%A4%95%E0%A5%8D%E0%A4%B0%E0%A4%BF%E0%A4%95%E0%A5%87%E0%A4%9F+when:1d&hl=hi&gl=IN&ceid=IN:hi",
];
const FRESH_HOURS = 3;          // same as max_age_hours in config.json
const SKIP = /sponsored|betting|fantasy|live streaming|dream11|county/i;

const num = (env, k, d) => (env[k] !== undefined && env[k] !== "" ? Number(env[k]) : d);

async function getState(env) {
  const raw = await env.STATE.get("s");
  return raw ? JSON.parse(raw) : { seen: [], last: 0, day: "", runs: 0, primed: false };
}

function istHour(now) {
  return new Date(now + 5.5 * 3600e3).getUTCHours();
}
function istDay(now) {
  return new Date(now + 5.5 * 3600e3).toISOString().slice(0, 10);
}

// ---------- news feeds ----------
function parseItems(xml) {
  const out = [];
  const re = /<item[\s>][\s\S]*?<\/item>/gi;
  let m;
  while ((m = re.exec(xml))) {
    const it = m[0];
    const pick = (tag) => {
      const r = new RegExp(`<${tag}[^>]*>([\\s\\S]*?)<\\/${tag}>`, "i").exec(it);
      return r ? r[1].replace(/<!\[CDATA\[|\]\]>/g, "").trim() : "";
    };
    const title = pick("title");
    const link = pick("link") || pick("guid");
    const date = Date.parse(pick("pubDate")) || 0;
    if (title) out.push({ title, link, date });
  }
  return out;
}

async function newStories(state, now) {
  const seen = new Set(state.seen);
  const fresh = [];
  const results = await Promise.allSettled(
    FEEDS.map((u) =>
      fetch(u, { headers: { "User-Agent": "Mozilla/5.0 CricketFeverZone" }, cf: { cacheTtl: 60 } })
        .then((r) => (r.ok ? r.text() : ""))
    )
  );
  for (const r of results) {
    if (r.status !== "fulfilled" || !r.value) continue;
    for (const it of parseItems(r.value)) {
      const key = (it.title.toLowerCase().replace(/\s+-\s+[^-]+$/, "").replace(/[^\p{L}\p{N}]+/gu, " ").trim()).slice(0, 80);
      if (seen.has(key)) continue;
      seen.add(key);
      state.seen.push(key);
      const age = (now - it.date) / 3600e3;
      if (it.date && age <= FRESH_HOURS && !SKIP.test(it.title)) fresh.push(it.title);
    }
  }
  state.seen = state.seen.slice(-1500);
  return fresh;
}

// ---------- live matches (read from the bot's own posted.json, no API hits) ----------
async function matchWindow(env, now) {
  try {
    const r = await fetch(`https://api.github.com/repos/${env.GH_REPO}/contents/posted.json`, {
      headers: {
        Authorization: `Bearer ${env.GH_TOKEN}`,
        Accept: "application/vnd.github.raw+json",
        "User-Agent": "cfz-smart-trigger",
      },
    });
    if (!r.ok) return false;
    const sc = (await r.json()).score_sched || {};
    if (sc.live) return true;
    // a followed match starts within the next 30 min or started in the last 8 h
    return (sc.starts || []).some((s) => {
      const t = Date.parse(s);
      return t - now < 30 * 60e3 && now - t < 8 * 3600e3;
    });
  } catch (e) {
    return false;
  }
}

async function dispatch(env) {
  const r = await fetch(`https://api.github.com/repos/${env.GH_REPO}/actions/workflows/news-poster.yml/dispatches`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${env.GH_TOKEN}`,
      Accept: "application/vnd.github+json",
      "User-Agent": "cfz-smart-trigger",
    },
    body: JSON.stringify({ ref: "main", inputs: { mode: "post" } }),
  });
  return r.status; // 204 = started
}

async function tick(env, force = false) {
  const now = Date.now();
  const state = await getState(env);
  const before = JSON.stringify(state);
  if (state.day !== istDay(now)) { state.day = istDay(now); state.runs = 0; }

  const stories = await newStories(state, now);
  if (!state.primed) { state.primed = true; stories.length = 0; } // first run: just learn what exists

  const h = istHour(now);
  const qs = num(env, "QUIET_START_IST", 0), qe = num(env, "QUIET_END_IST", 7);
  const quiet = qs <= h && h < qe;
  const mins = (now - state.last) / 60e3;
  const live = await matchWindow(env, now);

  let reason = "";
  if (force) reason = "manual";
  else if (!quiet && stories.length && mins >= num(env, "MIN_GAP_MIN", 6)) reason = `news: ${stories[0]}`;
  else if (live && mins >= num(env, "LIVE_EVERY_MIN", 10)) reason = "match live / starting";
  else if (!quiet && mins >= num(env, "IDLE_EVERY_MIN", 60)) reason = "hourly check";

  let status = "";
  if (reason && (force || state.runs < num(env, "MAX_RUNS_PER_DAY", 45))) {
    status = await dispatch(env);
    if (status === 204) { state.last = now; state.runs += 1; }
  }
  // KV free tier = 1,000 writes/day: only write when something changed
  if (JSON.stringify(state) !== before) await env.STATE.put("s", JSON.stringify(state));
  return { reason: reason || "nothing new", status, runsToday: state.runs, newStories: stories.slice(0, 5), live, quiet };
}

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(tick(env));
  },
  // Open  <worker-url>/?key=RUN_KEY  to see what it is doing; add &run=1 to start the bot now.
  async fetch(req, env) {
    const u = new URL(req.url);
    if (!env.RUN_KEY || u.searchParams.get("key") !== env.RUN_KEY) return new Response("ok");
    const out = await tick(env, u.searchParams.get("run") === "1");
    return new Response(JSON.stringify(out, null, 2), { headers: { "content-type": "application/json" } });
  },
};
