# Recording the demo

Target length: about 6 minutes after editing. Three acts: set the scene, a new incident (the agent asks you), the same incident again (the agent remembers and fixes it alone).

---

## 1. Recording setup

**Use OBS Studio** (free, obsproject.com). Windows' built-in Game Bar records only one window, so it can't do a split screen.

**Screen layout** (1920×1080 monitor):

```
┌──────────────────────────────┬────────────────────┐
│                              │  Grafana dashboard │
│        The app (Live)        │                    │
│        ~60% width            ├────────────────────┤
│                              │  Docker Desktop    │
│                              │  payment-api logs  │
└──────────────────────────────┴────────────────────┘
```

- Snap the app to the left (Win + ←), then drag its edge to about 60%. Put Grafana top-right and Docker bottom-right (Win + → then Win + ↑ / ↓).
- Use a **separate browser window** for Grafana, not a tab, so both are visible.
- Set browser zoom to **80%** in both windows (Ctrl + −) so more fits.
- In Grafana, set the dashboard's time range to **Last 5 minutes** (top right) so the spikes look big.
- In Docker Desktop: Containers → `ai-sre-live` → `demo-payment-api` → **Logs** tab.

**OBS scenes.** One "Display Capture" source, cropped differently in each scene:

| Scene | What it shows | When to use |
|---|---|---|
| **Split** | Whole screen | Default. The moment something breaks or gets fixed. |
| **App** | Crop to the app | When the agent is thinking, or you approve. Text is readable. |
| **Grafana** | Crop to Grafana | When the graphs spike or recover. |
| **Docker** | Crop to Docker logs | When errors flood in, or the container restarts. |

Give each scene a hotkey (Settings → Hotkeys), for example F1–F4. Record at 1080p, 30 fps. Turn on noise suppression for the mic (right-click the mic → Filters → Noise Suppression).

The other option is to record the full screen only and zoom into regions while editing (CapCut, DaVinci Resolve, Clipchamp). That's easier to record but more work afterwards.

---

## 2. Before you hit record

Run through once without recording. Then:

1. Docker Desktop running, both containers green: `ai-sre-lgtm`, `demo-payment-api`.
2. Backend and frontend running. Open http://localhost:5173 and click **Live**.
3. **Break something → Clear live memory**, so the first incident is truly new.
4. **Break something → Restore payment-api to healthy**, then wait about a minute until the strip under the header says **payment-api healthy** and Grafana is flat.
5. Close notifications (Windows Focus Assist on). Hide bookmarks bar. Dark theme in the app (sun/moon icon) to match Grafana.

Notes on timing, so you aren't surprised on camera:
- After you break it, the alert fires in **20–30 seconds**.
- The agent investigates in **5–15 seconds**.
- After the fix, it waits until the service is healthy **for 35 seconds in a row**. That's on purpose.
- You'll cut or speed up the waits while editing. Keep talking through them anyway; it's easier to cut speech than to fill silence.

---

## 3. What to say

These are talking points with example lines, not a script to read. Say them your own way. Short sentences. If you stumble, pause two seconds and say the line again; cut it later.

### Act 1: Set the scene (about 1 minute) · Scene: Split

**Do:** nothing yet. Point at each window with the mouse as you mention it.

> "This is a payment service. It's running for real, in Docker, on my machine. It's handling a steady stream of payments, about eight a second."
>
> "Everything it does goes to Grafana: logs, metrics, traces. That's the standard open-source monitoring stack a lot of teams use."
>
> "And this is the agent. Its job is what an on-call engineer does at 3 a.m.: notice something's wrong, figure out why, fix it, and check the fix actually worked."
>
> "The part I care about is memory. Most automation forgets everything after each incident. This one remembers what broke, what fix worked, and what fix *didn't* work. So the second time, it's faster and it doesn't repeat mistakes."

### Act 2: Something new breaks (about 2.5 minutes)

**Do:** click **Break something → Leak memory**. Switch to **Docker**, then **Grafana**.

> "I'm going to break it. This simulates a bad deploy: someone shipped a cache with no size limit. Nobody tells the agent anything."
>
> (Docker) "You can see it in the service's own logs: garbage collection pauses, then memory errors."
>
> (Grafana) "Memory is climbing… and now errors are starting."

**Do:** when the app's strip turns red and the incident opens, switch to **App**.

> "There. The alert fired, and the agent got paged, the same way a person would."
>
> (Detect) "First it pulls logs, metrics and traces all at once."
>
> (Recall) "Then it checks its memory: have I seen this before? It hasn't. Memory's empty. So it has to work it out from scratch."
>
> (Investigate) "Now it's investigating. Nobody gave it a checklist; it picks what to look at. Here it checked what changed recently, and found the deploy that removed the cache limit."

*Optional technical aside, if your audience is engineers:* click **Inspect → MCP calls**.

> "Every one of these is a real call to Loki, Prometheus or Tempo through MCP, the standard protocol for giving AI agents tools. The model is gpt-oss-120b on Groq."

**Do:** go to the **Decide** step.

> "It's proposing a fix: put the cache limit back. But because this problem is new, it doesn't just go ahead. It asks me. Anything new, risky, or that already failed once needs a human."
>
> "That looks right to me. Approve."

**Do:** click **Approve**. Switch to **Split**.

> "Now watch Grafana. Memory drops straight back, and the errors stop."
>
> (App, Verify step) "It doesn't just assume it worked. It keeps watching, and the service has to stay healthy for 35 seconds. Restarting something often *looks* fixed for a few seconds, then falls over again. This catches that."
>
> (when it finishes) "Fixed, and it's saved what it learned. In Grafana there's a marker: the agent wrote a note at the exact moment it fixed it."

**Do:** open the **Live memory** tab for a few seconds.

> "Here's the memory: what the problem was, what caused it, and the fix that worked."

### Act 3: The same thing again (about 1.5 minutes)

**Do:** wait until the strip says healthy again (cut this wait). **Break something → Leak memory.**

> "Same bad deploy happens again. Next week, say."

**Do:** when the incident opens, stay on **App**.

> (Recall) "This time it recognises it straight away: a 98% match with what it saw before."
>
> (Decide) "And because the same fix already worked, it doesn't need to ask me. It goes ahead on its own."
>
> (Split, Grafana recovers) "No human involved. About a minute from alert to fixed, and it checked the fix held."

### Close (about 20 seconds) · Scene: Split

> "So that's the loop: notice, look, remember, fix, check, learn. New problems get a human in the loop. Problems it has solved before, it just handles. And every incident makes the next one quicker."

---

## 4. Optional extra clip: when a fix fails

Good for a technical audience, but slower (3–6 minutes). Record separately and edit down.

**Do:** **Break something → Leak DB connections** (with this one not in memory). If the agent proposes a restart, approve it.

> "It restarted the service. Looks fine at first… but the thing leaking connections is still turned on, so the pool fills up again. Verification catches it."
>
> "So it goes back, knowing restart didn't work, and tries something else. When it finds the real cause, turning off the job that leaks connections, it saves both: the fix that worked and the ones that didn't. Next time, it skips straight to the right one."

To force this on purpose: on the approval card, use **Edit command**, change it to `ops restart payment-api`, then approve.

---

## 5. Editing tips

- Speed up the waits (alert firing, the 35-second check) to 4–8×, or cut with a short "a few seconds later" caption.
- Zoom in on the parts people should read: the memory match %, the proposed command, the Grafana drop.
- Add a small caption the first time each window appears: "The app", "Grafana", "Docker Desktop".
- Keep the moment the graphs drop after Approve at normal speed. It's the payoff.
