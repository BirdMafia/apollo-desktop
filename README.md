# Apollo

A voice assistant for your Windows desktop, powered by Claude. Say **"Apollo"**, ask for something, and it answers out loud. It picks the cheapest Claude model that can handle each request on its own.

## What it can do (v0.1)

- Open apps and websites ("Apollo, open Spotify")
- Answer questions, and search the web for news, weather, scores and prices
- Find and open files in Desktop, Documents and Downloads
- Remembers what matters, in a memory vault you can open in Obsidian (see below)
- Spoken reminders ("remind me in 20 minutes to check the oven")
- Play, pause, skip and change the volume
- Check your PC's CPU, memory, disk space and battery
- Run scripts you've approved (put `.ps1`, `.bat` or `.py` files in the Apollo scripts folder)
- Tell you how much of this month's API credit it has used

There's also a typed chat window for when you don't want to talk.

## Talking back, or text only

When you say "Apollo", the white planet badge appears at the top center of your screen. Nothing moves until you start talking.

- **While you talk:** solid white waves ripple out from the badge in every direction and follow the loudness of your voice, like a music visualizer. A white outline traces the waves' outer edge and moves with them.
- **While Apollo thinks:** the waves turn solid black and move on their own.
- **The answer:** plain white text types out quickly in a round black bubble under the badge. Short answers appear almost instantly, and long ones take 2 seconds at most. The bubble is sized to the words, with no empty space.

Every change is animated smoothly. The badge fades in with a soft pop, the waves blend from white to black without a flash, and they sink back into the badge before the bubble grows out and the text types in. When the popup clears, it fades out. All edges are smoothed, and the popup stays sharp on scaled (125% or 150%) screens.

Once the answer has been up long enough to read, it clears itself. Longer answers stay up longer, and if you rest the mouse on the answer, it stays. To clear it right away, click it, press Esc, or say "Apollo, got it" (or "thanks" or "okay"). These don't use any credit. Apollo also says the answer out loud, and you can turn that off:

- **Say it:** "stop talking" or "text only" turns the voice off. "Talk to me" or "voice on" turns it back on. These commands are handled on your PC and don't use any credit.
- **Or use the tray menu:** tick or untick **Speak replies**. **Show popup** turns the caption on or off.

## Memory and spaces

Apollo keeps long-term notes as plain Markdown files in `Documents\Apollo Vault`. Point Obsidian at that folder ("Open folder as vault") to browse or edit them.

```
Apollo Vault/
  Profile/About me.md     who you are. Every space can read it.
  Personal/               everyday life, hobbies, fun
  Business/               work, ShoeBae, clients, money-making
  Private/                health, family, anything sensitive
  Imported/<space>/       your imported ChatGPT chats, sorted by space
```

- **Spaces keep things separate.** In a space, Apollo only sees that space's notes plus your profile.
- **Switching spaces:** say "switch to business" or "private mode", or pick a space from the tray menu. Apollo can also move between Personal and Business by itself when a request clearly belongs in the other one.
- **Private is locked.** Apollo only goes into Private when you ask, and Private notes never show up in the other spaces.
- **Apollo remembers on its own.** When you mention something lasting, like a project update, a preference or a person, it adds that to the right note. Before it answers, it looks up matching notes on your PC (free) and passes them to Claude with your request.
- **Forgetting:** say "forget my note about X". The note moves to `.trash`, so you can still get it back.

### Bring over what ChatGPT knows about you

1. **The quick summary.** In ChatGPT, ask: *"Write a detailed profile of me from everything you remember: who I am, my work and businesses, projects, goals, preferences, and how I like answers. Use headings."* Paste the answer into `Profile/About me.md`.
2. **Your full chat history (optional).** In ChatGPT, go to **Settings → Data controls → Export data**. ChatGPT emails you a zip file. Then run:

   ```powershell
   .venv\Scripts\python.exe -m apollo --import-chatgpt "$HOME\Downloads\chatgpt-export.zip" --sort
   ```

   `--sort` has Haiku file each chat into Business, Private or Personal. That costs about 10 cents for 500 chats. Without `--sort`, every chat goes into Personal for free.

Your notes stay on your PC. Apollo only sends a note to Claude when the note is relevant to a request.

## How it picks a model

| Model | Used for | Price per 1M tokens (in / out) |
|---|---|---|
| Haiku 5.5 | Every request starts here. Handles simple things. | $0.10 / $0.50 |
| Sonnet 5.5 | Multi-step tasks, writing, summaries | $2 / $10 |
| Opus 5.5 | Planning, coding, research, high-stakes questions | $4 / $20 |
| Fable 5.2 | The hardest problems only | $8 / $40 |

When Haiku sees a request is beyond it, it hands the request up, and the bigger model answers instead. You can also choose a model yourself:

- **"Use Opus, ..."**, **"Ask Fable: ..."**, or **"Use Sonnet ..."** picks that model.
- **"Think hard about ..."** starts on Opus.
- **"Quick, ..."** stays on Haiku.

**Spending limits:** once the month's spend passes $90, Apollo stops using Opus and Fable. Past $99, it uses Haiku only. You can change both limits in `settings.json`. Ask "how much have I spent?" at any time.

For the safety-checked models (Sonnet, Opus and Fable), Apollo turns on Anthropic's server-side fallback. If a safety check declines a request, the API retries it on a fallback model instead of failing.

## Install

1. Link your Max plan's monthly API credit to a Claude Console account. On claude.ai, go to **Settings → Billing → API credits**.
2. Create an API key in that Console account at <https://platform.claude.com/keys/api-keys>.
3. Download this repo: **Code → Download ZIP**, then unzip it. Or use `git clone`.
4. In the folder, right-click `install.ps1` and choose **Run with PowerShell**. You can also run this from a terminal:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install.ps1
   ```

   The script installs Python if it's missing, installs the packages, downloads the wake-word model (about 40 MB), and adds Apollo to the Start menu and to startup. It then asks for your API key and tests it. The key is stored in Windows Credential Manager, not in a file.

The first time you speak to Apollo, it downloads the speech-to-text model (about 150 MB).

## Use

- **Talk:** say "Apollo" and then your request, all in one breath. You can also press **Ctrl+Alt+Space**.
- **Type:** open the chat window from the tray icon (the gold circle).
- **Tray menu:** Talk now, Open chat, Spending this month, Space, Open memory vault, Speak replies, Show popup, Pause listening, Open Apollo folder, and Quit.

Other ways to run it:

```powershell
.venv\Scripts\python.exe -m apollo --window    # open with the chat window showing
.venv\Scripts\python.exe -m apollo --text      # chat in the terminal, no voice
.venv\Scripts\python.exe -m apollo --check     # test the API connection
.venv\Scripts\python.exe -m apollo --spending  # this month's spending
.venv\Scripts\python.exe -m apollo --set-key   # change the saved API key
.venv\Scripts\python.exe -m apollo --import-chatgpt export.zip --sort   # import ChatGPT history
```

## Privacy

- Listening for "Apollo" and turning your speech into text both happen on your PC. Your audio never leaves your computer.
- Only the text of a request goes to Anthropic's API, along with any memory notes that match it.
- Settings, reminders, spending and logs stay in `%APPDATA%\Apollo`. Memory notes stay in `Documents\Apollo Vault`.

## Settings

Edit `%APPDATA%\Apollo\settings.json`, then restart Apollo.

| Setting | Default | What it does |
|---|---|---|
| `wake_word` | `apollo` | The word that wakes it |
| `always_listening` | `true` | Set to `false` for hotkey only |
| `hotkey` | `ctrl+alt+space` | Push-to-talk key |
| `soft_limit` / `hard_limit` | `90` / `99` | Spending points where it holds back |
| `max_auto_tier` | `fable` | Highest model it picks on its own |
| `whisper_model` | `base.en` | `tiny.en` is faster; `small.en` is more accurate |
| `voice` | `default` | Part of a Windows voice name, such as `Zira` or `David` |
| `home_location` | empty | Your city, for weather and "near me" |
| `speak_replies` | `true` | Say answers out loud. Set to `false` for text only. |
| `show_popup` | `true` | Show the popup at the top center of the screen |
| `vault_dir` | `Documents\Apollo Vault` | Where memory notes are kept |
| `spaces` | Personal, Business, Private | Memory spaces. You can add your own. |
| `default_space` | `Personal` | The space Apollo starts in |
| `search_dirs` | Desktop, Documents, Downloads | Folders that file search looks in |
| `scripts_dir` | `%APPDATA%\Apollo\scripts` | Scripts Apollo is allowed to run |

## Development

```powershell
pip install -r requirements-dev.txt
python -m pytest -q
```

The tests use a fake Claude client, so they don't spend any credit.

## Roadmap

- **v0.2 – your accounts, on request:** say "connect to Spotify" (or Google Calendar, or Gmail), and Apollo opens that service's sign-in page. Its sign-ins are stored on this PC and are separate from the Claude app's connectors.
- **v0.3 – screen control:** say "take over" and Apollo clicks and types to finish a task. It asks before sending, deleting or buying anything.
