# BuzzSutra content agent

A free, self-improving Shorts/Reels channel agent for **BuzzSutra** (free AI tools & hacks, videos in **English**; switch to Hinglish with one line: `channel.language` in `config.yaml`).
It runs on GitHub Actions, uses Gemini's free tier, keeps everything in one Google Sheet, and asks you on Telegram before anything is posted.

## How it works (every day)

| Time (IST) | What happens |
|---|---|
| 06:00 | **Research agent** tracks at least 12 (up to 20) AI-tools Shorts channels in **both English and Hinglish** (at least 6 of each; 3 Hinglish starting channels: AI CUBE, AI Tech Hindi, AI Guide Hindi, plus ones it finds by search). Winning Hinglish ideas are adapted into English, not copied word for word, reads their last 30 Shorts, flags outliers (≥3× the channel's normal views). **Hook agent** watches the top outliers and saves how they start (HookBank). **Strategy agent** picks 3 topics (1 remake of a past hit when available) using the content map, hook bank and lessons. **Script agent** writes each script, **Fact check** verifies claims with Google Search (sends back for rewrite up to 2×). Videos are **45–75 sec and complete**: where to open the tool, what to type, the result, a pro tip and a mistake to avoid, plus an on-screen **prompt card** and "The full prompt is in the comments" at the end. Video is rendered, **Frame check** runs, preview goes to your Telegram with ✅ ❌ 🔁. Every 7 days (and on day 1) you also get a full **competitor report**. |
| Every 30 min, 06:30–23:30 | Reads your button taps. ✅ = posts at the next free slot (12:30 / 18:30 / 21:00), puts the **full prompt in the description and as the first comment**, and sends you a 1-tap link to pin that comment. 🔁 = remakes it right away. |
| 22:00 | **Analytics agent** checks each post 3 days after posting vs your median. Hit (≥2×) → 3 new hooks queued for a remake. Flop (≤0.5×) → **Lesson agent** writes one lesson that the strategist must follow. Daily report on Telegram. |

Your Google Sheet tabs: Channels, Outliers, HookBank, Insights (competitor reports), ContentMap, Ideas, Posts (every video + stats), Lessons, State.

**Competitor report** (Telegram + Insights tab). For every tracked channel it shows: subscribers, typical views per Short, number of outliers, the best Short with its views and hook, and what works for that channel. Then it lists overall findings: what's working, English vs Hinglish differences, 6 hook formulas, what to avoid, and 10 video ideas for BuzzSutra. The Strategy agent reads it every day. You can run it any time: Actions → **Competitor report (run anytime)**.
All settings live in `config.yaml`. You can change them without touching the code.

---

## Setup (one time, ~45 min). Use the BuzzSutra Gmail for everything (not your work email).

### 1. GitHub repo
Create a new repo `buzzsutra-agent`, then upload all files from this zip (including the `.github` folder).
**Make it Public**, so that GitHub Actions minutes are free and unlimited. The code contains no passwords, because all keys go into Secrets, which stay hidden.
(If you keep it private, change the poll schedule in `.github/workflows/poll.yml` to hourly (`0 1-17 * * *`) to stay within the 2,000 free minutes.)

### 2. Telegram bot (new bot, separate from MoneyMinute)
1. In Telegram open **@BotFather** → `/newbot` → name it e.g. *BuzzSutra Agent* → copy the **token**.
2. Open your new bot and press **Start**, then send "hi".
3. Open `https://api.telegram.org/bot<TOKEN>/getUpdates` in a browser → copy `"chat":{"id": …}` → that's your **chat id**.

### 3. Gemini key
Go to aistudio.google.com → **Get API key** → create a key → copy it.

### 4. Google Cloud (YouTube + Sheets access)
1. Go to console.cloud.google.com → new project `buzzsutra`.
2. **APIs & Services → Library**: enable **YouTube Data API v3**, **YouTube Analytics API**, **Google Sheets API**.
3. **OAuth consent screen**: External → app name BuzzSutra Agent → add your Gmail as a test user → then click **Publish app → In production**.
   ⚠ If you skip "In production", Google kills the login every 7 days.
4. **Credentials → Create credentials → OAuth client ID → Desktop app** → copy the **Client ID** and **Client secret**.
5. On your laptop (Python installed): `python tools/get_google_token.py CLIENT_ID CLIENT_SECRET`
   Sign in with the BuzzSutra Gmail, **pick the BuzzSutra channel** if asked, and click through the "unverified app" warning (Advanced → Go to BuzzSutra Agent). This is safe because it's your own app.
   Copy the printed **refresh token**.

### 5. Google Sheet
Create a blank Google Sheet named "BuzzSutra Agent" on the same Gmail. Copy the ID from its URL: `docs.google.com/spreadsheets/d/`**`THIS_PART`**`/edit`. The agent creates the tabs itself.

### 6. GitHub Secrets
Go to Repo → Settings → Secrets and variables → Actions → **New repository secret**, and add each of these:

| Secret | Value |
|---|---|
| `GEMINI_API_KEY` | step 3 |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | step 4.4 |
| `GOOGLE_REFRESH_TOKEN` | step 4.5 |
| `SHEET_ID` | step 5 |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | step 2 |
| `IG_ACCESS_TOKEN`, `IG_USER_ID` | later (step 8); leave these out for now |

### 7. Start it
Go to Repo → **Actions** → enable workflows → **Setup check (run once)** → *Run workflow*. You should get "✅ BuzzSutra agent connected" on Telegram.
Then run **Daily** once by hand to get your first 3 videos now, without waiting for 6 AM.

### 8. Instagram (optional, later)
1. Create the Instagram account (e.g. buzzsutra.ai) and switch it to a **Professional → Creator** account.
2. Go to developers.facebook.com → Create app → use case **"Manage messaging & content on Instagram"** (Instagram API with Instagram Login) → add your Instagram account as a tester → **Generate token**, with the `instagram_business_basic`, `instagram_business_content_publish` and `instagram_business_manage_comments` permissions (the last one is for the prompt comment).
3. Add the secrets `IG_ACCESS_TOKEN` (the token) and `IG_USER_ID` (shown next to the account), then set `instagram: true` in `config.yaml`. The agent renews the token by itself.

---

## Good to know
- **YouTube may keep uploads Private.** Google forces API uploads from new, unaudited projects to Private. If that happens, the agent tells you on Telegram with a one-tap Studio link to make it Public. To remove this limit for good, apply for the free YouTube API audit (Google Cloud → YouTube API Services → Audit and Quota Extension form). Approval takes a few weeks.
- **Music:** put royalty-free `.mp3` tracks (YouTube Studio → Audio library) into `agent/video/music/`. One is picked at random for each video. If the folder is empty, a built-in beat is used.
- **Quotas:** 3 uploads/day use about half of YouTube's free 10,000 units a day, research uses about 300 (600 on day 1), and comments use 150.
- **Pinning:** YouTube has no API for pinning comments, so the agent sends you a Studio link and pinning takes one tap. The prompt is also in the description. Gemini's free tier comfortably covers about 40 calls a day.
- **Voice:** English uses the Microsoft voice en-IN-PrabhatNeural (male, Indian accent). Other choices you can set in `config.yaml` → `voice`: en-IN-NeerjaNeural (female, Indian), en-US-AndrewNeural, en-US-AvaNeural. If the voice service ever fails, an offline backup voice takes over and the preview says so.
- **Change anything** in `config.yaml`: niche, competitor channels (`extra_channel_ids`), videos per day, slots, hit/flop thresholds.
- **Test the video engine locally:** `python -m agent.video.render tests/sample_script.json out.mp4`
- **Run tests:** `python -m pytest tests -q`
- **Not in v1:** comment/DM replies (planned as the next step) and TikTok (banned in India).
