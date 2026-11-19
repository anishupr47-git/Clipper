# AutoClipper: GROWTH_LOOP.md
> **Creator & Publishing Strategy Reference**  
> **Source of Truth:** PLAN.md v2.2 (§0, §2, §7.6, §7.7, §12)

---

## 1. Reality Check & Publishing Philosophy

> **The Views Equation:**  
> $$\text{Views} \approx (\text{Quality of the Chosen Moment}) \times (\text{First 2 Seconds}) \times (\text{Volume}) \times (\text{Luck})$$

### Core Tenets
1. **No Automation Guarantees Virality on Day 1:** Success in short-form video is a statistical game played with high standards. Rendering polish (crisp 1440p downscaling, yellow karaoke captions, broadcast audio) acts as a multiplier on a great clip; it does nothing for a boring one.
2. **Realistic Target:** **60 high-quality clips published across 30 days**, followed by a rigorous 15-minute weekly analytical review.
3. **Clip Selection Is the Core Product:** 80% of creative leverage lies in finding the exact right moment where curiosity, controversy, or emotion spikes.
4. **Rights Precede Reach:** Never clip creators who have not granted explicit permission. Strikes destroy channel equity faster than great clips build it.

---

## 2. Daily Workflow (Under 5 Minutes Total)

```mermaid
flowchart LR
    A["1. Run Pipeline\n(autoclipper run <url>)"] --> B["2. Review (< 60s)\n(autoclipper review)"]
    B --> C["3. Upload Manually\n(Studio / Mobile App)"]
    C --> D["4. Mark Posted\n(autoclipper posted <id>)"]
    D --> E["5. First-Hour Engagement\n(Pin comment, reply)"]
```

### Step-by-Step Daily Routine
1. **Ingest & Process:** Execute `autoclipper run <url> --top 3`. While rendering executes, inspect the terminal output.
2. **Review in UI:** Launch `autoclipper review <video_id>` (Phase 3 Gradio UI).
   - Verify the opening hook sentence hits within 1 second.
   - Nudge start/end boundaries if a sentence cut feels abrupt.
   - Review the generated hook banner and approve top candidates.
3. **Manual Upload:** Upload the finalized MP4 via YouTube Studio or TikTok Mobile App. Copy-paste title, pinned comment, and hashtags directly from `upload_metadata.json`.
4. **Mark as Posted:** Run `autoclipper posted <video_id>`. This creates `posted.json` and begins the 48-hour safety buffer countdown before local media cleanup.
5. **Community Engagement:** Pin the generated controversial or opinion-seeking question comment immediately. Reply to the first 5 comments within the first 60 minutes.

---

## 3. Posting Rules & Frequency Guardrails

- **Volume Cadence:** Publish **2 to 3 clips per day per channel**.
- **Time Spacing:** Space uploads by at least 3 to 4 hours (e.g., 11:30 AM, 3:30 PM, 7:30 PM in your target audience's primary timezone).
- **Why Not 20+ Clips Per Day?**
  - Flooding short-form feeds triggers automated spam filters on YouTube and TikTok.
  - Channels that burst-post low-effort content suffer severe algorithmic distribution throttling ("shadow-banning").
  - Audiences experience fatigue when a single account dominates their subscription feed.
- **First-Hour Golden Window:** Algorithmic recommendation engines evaluate initial swipe-away rate and retention percentage during the first 50–100 impressions. Active creator engagement in comments during this window signals an active community.

---

## 4. `posts.csv` Tracking Schema

Every run generates row templates in `output/<video_id>/` that append to the global `posts.csv`. Creators update this sheet weekly to train the pipeline's signal fusion weights.

| Column Header | Data Type | Description |
|---|---|---|
| `date` | `YYYY-MM-DD` | Date of upload |
| `video_id` | String | Source 11-char YouTube ID |
| `clip_id` | String | Unique clip identifier (`<video_id>_0`) |
| `source` | String | Name of original creator / show |
| `hook_style` | String | Curiosity gap, contradiction, stat, warning, etc. |
| `hook_text` | String | Exact uppercase text on banner pill |
| `title` | String | YouTube/TikTok video title |
| `platform` | String | `youtube_shorts`, `tiktok`, `instagram_reels` |
| `views_1h` | Integer | View count at 60 minutes |
| `views_24h` | Integer | View count at 24 hours |
| `views_7d` | Integer | View count at 7 days |
| `avg_view_pct` | Float | Average percentage viewed (e.g. `115.4%`) |
| `swipe_away_pct` | Float | Percentage of viewers who swiped away immediately |

---

## 5. The 15-Minute Weekly Review Protocol

Conducted every Sunday to close the feedback loop:

1. **Sort `posts.csv` by `views_24h` and `swipe_away_pct`:**
   - Identify the top 20% and bottom 20% performing clips.
2. **Analyze Hook Styles:**
   - Did "Contradiction" hooks outperform "Direct Quote" hooks?
   - Did high energy / laughter moments hold viewers longer than technical explanations?
3. **Actionable Pipeline Adjustments:**
   - **Retune Fusion Weights (`config.py` / `rerank.py`):** If high-energy moments consistently win, increase the `energy` coefficient (e.g., bump from `0.15` to `0.25` while trimming `heur`).
   - **Update Prompt Version:** If hook variants are too generic, adjust `prompts/hooks_v1.txt`, document the shift in `prompts/CHANGELOG.md`, and bump to `hooks_v2.txt`.

---

## 6. Retention Craft (Hardcoded Rules)

AutoClipper encodes proven retention engineering directly into software rather than relying on LLM guesses:

1. **Cold Open (`-0.15s` start padding):** The clip starts the millisecond before speech begins. Eliminates breaths, coughs, and pregnant pauses.
2. **Clean Payoff (`+0.40s` end padding):** Ends right after the punchline or conclusion lands.
3. **Sweet Spot Duration:** Enforces clips between **25 and 40 seconds**. Long enough to develop a narrative arc; short enough to achieve $>100\%$ average completion percentage when replayed.
4. **Sub-300ms Visual Impact:** The hook banner and first yellow animated subtitle appear by **frame 9 ($0.30$s)**, halting the user's thumb scroll.
5. **2–3 Word Chunking:** Subtitles never present walls of text. Dynamic yellow word-highlighting matches human speech cadence.
6. **Loop-Friendly Endings:** Clip selection prioritizes endings that resolve cleanly or bridge naturally back to the opening hook sentence.

---

## 7. Clip Lifecycle & Storage State Diagram

```mermaid
stateDiagram-v2
    [*] --> Ingested: autoclipper run
    Ingested --> CutExtracted: cut.py
    CutExtracted --> Rendered: render.py
    Rendered --> Verified: verify_output() pass
    
    state Verified {
        [*] --> IntermediatesCleaned: cleanup_after_render()
        IntermediatesCleaned --> SourceRetained: keep_source=True
    }
    
    Verified --> HumanReview: autoclipper review
    HumanReview --> Uploaded: Manual Upload
    Uploaded --> MarkedPosted: autoclipper posted <id>
    
    state MarkedPosted {
        [*] --> GracePeriodActive: 48h timer begins
        GracePeriodActive --> Expired: 48h elapsed
    }
    
    Expired --> Swept: cleanup_posted() (autoclipper clean)
    Swept --> ArchivePreserved: upload_metadata.json + contact_sheet.jpg kept
    ArchivePreserved --> [*]
```

---

## 8. Niche Consistency & Recommender Psychology

- **One Channel, One Audience Persona:** Recommendation algorithms categorize channels by user graph clustering. If a channel uploads gaming clips today, financial advice tomorrow, and relationship drama on Friday, the recommender cannot find a lookalike cohort.
- **Audience Expectation:** When a viral clip converts a viewer into a subscriber, subsequent uploads must serve that exact same psychological interest.
- **Multi-Niche Rule:** If clipping multiple genres, operate distinct channels with separate `sources.yaml` entries.

---

## 9. Rights, Attribution, and Creator Respect

- **The Golden Rule:** Always ask before clipping. Creators frequently provide access to raw downloads, promo codes, and profit-sharing clipping programs.
- **Strict Attribution:** Every upload description and pinned comment **MUST** feature the exact `credit_line` specified in `sources.yaml`:
  ```
  Original Source: Lex Fridman Podcast #410
  Watch the full episode here: https://youtu.be/...
  Clipped under permission terms.
  ```
- **Takedown Responsiveness:** If an original creator requests a clip to be removed, comply immediately and courteously. Never dispute a valid copyright strike on non-transformative clipping.
