# Emerus privacy and security

This describes what Emerus actually does with your data, as built in this version. It's an honest account, not a guarantee. Emerus is not perfectly secure, and the limits are listed at the end.

## Data flow

```
Microphone ──> [RAM] wake word check (openWakeWord, on your PC)
                  │ wake word heard, or you pressed Talk
                  v
              [RAM] your request, recorded until you stop talking
                  │
                  v
              whisper.cpp on your PC turns it into text ──> audio discarded
                  │
                  v
              built-in phrase matcher ── no match ──> Ollama on 127.0.0.1 (your PC)
                  │                                      │ returns a JSON proposal
                  v                                      v
              action validator (fixed list of allowed actions, checked in code)
                  │
         ┌────────┼─────────────────┐
         v        v                 v
   ask you    reminders DB      local music player
   a question (SQLite on disk)  (your music folder)
                  │
                  v
              reply text ──> Kokoro or Piper voice on your PC ──> speakers
              transcript and reply discarded (popup clears after 45 s)
```

## What is stored, and where

| Data | Stored? | Where |
|---|---|---|
| Audio from the microphone | No. Kept in memory only for the current request | |
| What you said (transcript) | No. Shown in the popup for 45 seconds, then cleared | |
| Emerus's replies | No. Same as above | |
| Conversation history | No. Emerus keeps at most one pending follow-up question in memory, for 90 seconds | |
| Reminders | Yes, because they must survive a restart. Text and due time only | `%USERPROFILE%\.emerus\emerus.db` |
| Deadlines (optional feature) | Only if you turn the deadline tracker on and add some. Title, due time, and which alerts were sent | same file |
| Daily checklist | Only if you add tasks. Their names, when you added them, and for each day which ones you did and when. Removed tasks and past days stay until you delete the checklist on the Privacy page | same file |
| Settings | Yes, including which optional features and desktop widgets are on, widget positions, and the date of the last daily brief | same file |
| Calendar link (optional) | Only if you link one. Its secret address, encrypted by Windows. Your events are never written to disk | same file |
| Gmail link (optional) | Only if you link one. Your address, and the app password encrypted by Windows | same file |
| Names for emails and chats (optional) | A name with its address or chat, once you've sent something that way. Delete them under Features. The emails and messages themselves are never written to disk | same file |
| Approved apps (optional app launcher) | Only if you add some. Name and file path (or Start menu id) of each program you picked | same file |
| Do not disturb (optional) | Whether it's on and its end time, so it survives a restart | same file |
| Lock-in (optional) | Whether it's on and until when, your blocked-site list, quick-access sites, bar position, and your previous Windows proxy setting while blocking is active | same file |
| Dictation folders (optional) | The list of folders voice saving may write into | same file |
| Dictated text (optional dictation pad) | Not by Emerus. Kept in memory in the pad until you clear it or quit. Written to disk only when you save it, as a .txt file in the place you chose | the file you saved |
| Repeating reminders | The repeat rule (for example "weekdays") next to the reminder | `emerus.db` |
| The reminder you just made (for "move that", "cancel it") | Its id only, in memory, for 5 minutes. Never written to disk | |
| Focus sessions (optional Pomodoro) | Start time, end time and length of each finished pomodoro round and of lock-ins you started. No window titles, apps or sites. Removed after 120 days, or with "Delete focus history" | `emerus.db` |
| Pomodoro state | The current round and when it ends, so a timer survives a restart | `emerus.db` (settings) |
| Use other apps (optional) | The apps you said yes to, and the details and saved info you typed in for forms (such as name, email or your GitHub link). What Emerus reads in an app is kept in memory for that request; numbered buttons for 2 minutes | `emerus.db` (settings) |
| Words it misheard | Only when you correct Emerus ("No, I said lock in") or answer yes to "Did you mean …?". It keeps those few misheard words and the command they stood for, at most 40, never for deleting, closing or anything with words of your own. Say "forget what you learned" to erase them | `emerus.db` (settings) |
| Names to spell your way (optional) | The names you typed in Settings, so Emerus spells them your way. Only used on this PC | `emerus.db` (settings) |
| Your own phrases (optional) | The words you typed on the Commands page | `emerus.db` (settings) |
| Routines (optional) | Their names, steps, schedule and the date each last ran | `emerus.db` (settings) |
| File search index (optional) | For each file in your search folders: path, name, size, modified time, and up to the first 100,000 characters of text from documents (.txt, .md, .csv, .rtf, .docx, .pptx, .xlsx, .odt, and .pdf if `pypdf` is installed). It's a copy of text that's already in your files. Deleted when you turn file search off or press "Delete search index" | `%USERPROFILE%\.emerus\search_index.db` |
| The last file move | Where each file was and where it went, so it can be undone. Removed when you undo it, replaced by the next move, ignored after a week | `%USERPROFILE%\.emerus\last_file_move.json` |
| Plugins (optional) | The plugin files you put there, and the fingerprint of each one you approved | `%USERPROFILE%\.emerus\plugins`, `emerus.db` |
| Phone handoff (optional) | The secret key in the phone link. The alerts sent to the phone are kept in memory only (the last 50) and cleared when you turn it off or quit | `emerus.db` (settings) |
| Logs | Console only (debug launcher). Never written to a file. They don't include what you said | |

Reminders that have fired, and deadlines that have passed, are deleted from the database one day later. "Delete all reminders" and "Delete all deadlines" on the Privacy page remove them all and compact the database. SQLite `secure_delete` is on, so deleted rows are overwritten in the file.

Earlier versions kept this data in `%LOCALAPPDATA%\Emerus` (and, when started from inside the Claude app, in a private copy under `%LOCALAPPDATA%\Packages\Claude_...\LocalCache\Local\Emerus`). Emerus copies it from there once and leaves the old files in place, so **deleting a reminder in Emerus does not remove it from those old files**. You can delete the old folders yourself once everything looks right.

The reminders database is ordinary local data. It is **not encrypted**. Anyone or anything with access to your Windows account can read it, the same as your other files. Windows backup or OneDrive could copy it if you have configured them to back up your user folder (`%USERPROFILE%\.emerus`) (by default they don't).

## Network

- **Off by default.** Only two things turn it on, and you do both yourself: linking your calendar and linking your Gmail (see below). At startup Emerus installs a guard in its own process that refuses any outbound connection or DNS lookup except to this computer (loopback). Blocked attempts are logged as warnings.
- Without a linked calendar or Gmail, the only connection Emerus makes is to Ollama at `127.0.0.1:11434`. The code refuses any non-loopback Ollama address.
- Emerus refuses Ollama **cloud** models (names containing `cloud`, or models Ollama reports as remote), because those send prompts to ollama.com.
- Setup sets (with your OK) `OLLAMA_NO_CLOUD=1`, which turns off Ollama's cloud features.
- **Downloads happen only in `scripts\setup.ps1`**, which you run yourself. It shows each URL and asks first: Python packages from pypi.org, the speech model and the Piper voices from huggingface.co, the Kokoro voice and wake word model from github.com. Those are plain file downloads; nothing about you is uploaded.

### Phone handoff (hidden in this version)

**It's turned off in this version:** there's no switch for it in the window and the server never starts. The notes below describe how it works if it's brought back.

This is the one feature that lets another device talk to Emerus. When you switch it on:

- Emerus listens on port 8765 on your PC and answers only requests that come from private network addresses (192.168.x.x, 10.x.x.x, 172.16–31.x.x and link-local) **and** carry the secret key from the link. Everything else gets "403". "New link" replaces the key.
- Emerus still doesn't connect *out* to anything: the phone asks every 4 seconds, and Emerus answers with alert text you chose (reminders, deadlines, Pomodoro and/or the daily brief).
- **It's plain HTTP, not encrypted.** Anyone on the same Wi-Fi who captures network traffic could read the alert text and the key. Use it on your home network, not public Wi-Fi. If Windows asks, allow Emerus on **private** networks only.
- The page on your phone gets alerts only while the browser keeps it running. Phones pause background tabs, so it's a second screen, not a guaranteed push notification.
- Turning it off stops the server and clears the alerts held in memory.

### Screenshots (only when you ask)

When you say "clip that" or "take a screenshot", Emerus takes one picture of the screen your mouse is on. It saves it as a PNG in Pictures > Screenshots and puts it on the clipboard. It shows whatever is on that screen, private things included, and stays until you delete it. Emerus doesn't look at it or send it anywhere, but if your Pictures folder syncs with OneDrive, OneDrive uploads it.

### Screen recordings (only when you ask)

When you say "record my screen", Emerus records the screen your mouse is on until you stop it. A black pill with a red dot and the time stays on screen for as long as it records. Laptop sound and your microphone are off until you switch them on, in Settings, on the pill or by asking ("with my mic"). While a switch is off, the recording doesn't open that device. The pill shows which of the two are being recorded. Settings decides what each new recording starts with; the pill and your voice change only the recording that's running. The microphone switch is separate from "Microphone access" on the Privacy page, so a recording can have your voice in it while Emerus isn't listening for commands. The video is saved as an MP4 in Videos > Screen Recordings and has whatever was on that screen and in the sound you switched on, private things included, until you delete it. Emerus doesn't look at it or send it anywhere. Only your own words can start a recording, not the language model.

### Spotify (on, with a switch in Features)

When you ask for a song on Spotify, or for a song that isn't in your music folder, Emerus hands the song name to the Spotify app on your PC. **Spotify then sends it to its own servers**, the same as if you had typed it there. Emerus itself still makes no network connection, and nothing else you say is passed on.

- Emerus opens a `spotify:search:` link, then types the song name into Spotify's quick search. It checks that a Spotify window is in front before every key press, so nothing is typed into another app. A playlist's name goes the same way.
- To press the right play button, it reads the names of the buttons in Spotify's window through Windows' accessibility interface, the one screen readers use. For playlists it also reads the names at the side of the window, and from the quick search the names of the results. It reads only Spotify's window, and only while it's starting your music. If Spotify is closed, Emerus starts it with that interface switched on. If Spotify is open but doesn't list your playlists, Emerus tells you, then closes and reopens it.
- It keeps your last song request (what it searched for, what started, how long each step took, and the names of the play buttons it saw; if none fitted, up to 60 names of other buttons too) in `last_song_request.json` in the Emerus data folder, so a wrong song can be explained. Each request replaces the one before.
- To see which song is playing, it reads the titles of Spotify's own windows, and, for the music island, what Spotify tells Windows for the media keys: title, artist, album, cover picture and position. The picture is already on your PC, so nothing goes online for it. Emerus uses that only while showing it, saves none of it, and skips other apps' media. It doesn't read your Spotify account or history. Of your playlists it reads only the names and whose they are. `last_song_request.json` can hold the name of the last one you asked for, or of one whose play button was on Spotify's page.
- Turn it off with the Spotify switch in Features.

### Response times

Emerus keeps how long your last 40 requests took in `response_times.json` in its data folder, so slowness can be explained: the time, the kind of request (such as "music_play") and seconds. Never what you said.

### After "Hey Emerus"

While the popup is visible, however you opened it, Emerus listens without the wake phrase. It hides 7 seconds (you can change this) after your last request. If a sound goes on for more than a few seconds (music, a fan), the popup may hide before that one recording ends, at most 12 seconds after the sound began. Speech in that window is turned into text on your PC to see if it's a request. If it isn't, the text is dropped straight away and never shown or saved. Closing the popup ends it immediately.

### Closing apps

When you say "close" and an app's name, Emerus lists the windows open at that moment (program name and window title, in memory only) to find it, then asks it to close, like clicking the X. It never force-ends a program and never touches the desktop, the taskbar or itself. Spotify can be set to stay in the tray when closed; in that case Emerus also pauses it.

### Calendar (off until you link one)

Goes online once it's linked. Linking asks for your OK first and names the host.

- **Where it connects:** `calendar.google.com` only, over HTTPS. Redirects to anywhere else are refused. The network guard lets through that host and the addresses it was looked up as, and nothing more.
- **What it sends:** only your calendar's secret address, to download the calendar. No password. Your voice and everything you say stay on your PC. That address can only read, so Emerus can't change your calendar.
- **When:** when you link it, when Emerus starts, about every 10 minutes while it runs, and when you ask.
- **What is kept:** the secret address, encrypted by Windows for your account (DPAPI), in `emerus.db`. Other programs running under your Windows account could still decrypt it. Your events are kept in memory only.
- **Anyone with the secret address can read that calendar.** If it gets out, press Reset next to it in Google Calendar.
- **Turning it off:** the Calendar switch closes the connection. "Unlink" also deletes the saved address.

### Email (off until you link your Gmail)

- **Where it connects:** `smtp.gmail.com` only, encrypted. The network guard lets that host through while the link is tested and while an email is being sent, and closes it again right after.
- **What it sends:** the email you said yes to, with its addresses, plus your address and app password to sign in. Your voice stays on your PC.
- **Attachments:** a file goes along only if you asked for it by name or picked it with the Attach button. By voice Emerus looks only in your search folders and never takes programs or scripts. It names each file before it asks "Should I send it?", and asks again if the file changed after that.
- **What it can do:** Emerus only has code for sending. The app password itself could also open your inbox in other programs, so treat it like a password. You can delete it in your Google account at any time, and that cuts Emerus off.
- **Nothing is sent without your yes** to that one email, and Emerus never tries again by itself. If the connection breaks halfway it says so, because Gmail may already have the email.
- **Without a link** Emerus opens Gmail in your browser with the email filled in. The text is then part of a web address, so it can show up in your browser's history.

### WhatsApp and websites

- Emerus types into the WhatsApp app on your PC and presses Send after your yes. **WhatsApp then sends the message**, the same as if you had typed it. Emerus itself stays offline.
- To find a chat it types the name into WhatsApp's search. It looks at chat names, the message box and the name of the open chat. It doesn't read or keep messages. So that a misheard name still finds the right chat, it scrolls through the chat list now and then and keeps the chat names in your settings file, on this computer only. You can clear them in the Emerus window, where the email and message settings are. Opening a chat can mark its messages as read.
- "Open YouTube" and similar hand a fixed address to your browser, with your search words if you gave any. The site gets those words.

### Online integrations

The calendar and email follow these rules, and anything added later must too:

1. Be off until you turn it on in Settings.
2. Show, before you approve it, exactly what it sends and to which host (for example: "song search text is sent to api.example.com").
3. Allow only that host through the network guard (`netguard.allow_host`), only after approval.
4. Be revocable, which removes the host from the allowlist.

## What Emerus is allowed to do

The complete list is in `emerus/assistant/actions.py`: create, list and delete reminders, add, list and delete deadlines, add, read, check off, rename and remove daily tasks, read calendar events, the daily brief, open an approved app, click, type, scroll and read in apps you allowed (optional), turn do not disturb on or off, start dictation, sort or move loose files and put them back, play, pause, resume, stop and skip music, change volume, pause listening, tell the time, and help. Each request is checked in code before anything happens:

- The action name must be on the list. Unknown arguments are dropped.
- Text is cleaned and length-limited.
- **Dates and times are never taken from the language model.** Emerus re-reads the time words from what you actually said and parses them with deterministic code. If the time is missing, ambiguous (no AM/PM), or in the past, it asks you.
- Deleting reminders or deadlines, or removing a daily task by voice, always needs a spoken or typed "yes" (or a confirmation click in the window).
- The model's output is constrained to a JSON form, and treated as a suggestion only.

There is no code path that runs shell commands, scripts, or model-generated code, opens arbitrary files, or browses the web.

### Optional features that widen what Emerus can do

You asked for these, so they exist, but they go beyond "only reminders and music". Each is off until you turn it on.

- **App launcher.** This can start programs, which the original design ruled out. Limits: only programs you added yourself, with the file picker (.exe, .lnk, .appref-ms) or from the suggested list (Start menu apps, and desktop shortcuts to Epic or Steam games); scripts like .bat or .ps1 and other web links are refused; the spoken name must match an entry on that list; nothing the model says can add to the list; Emerus never builds a command line or passes arguments. What you launch then runs with your normal permissions, like opening it from the Start menu. A shortcut can contain its own arguments, set in Windows; Emerus doesn't look inside it.
- **Most-used apps.** Only when you press "Find my most-used apps", Emerus reads the names, open counts and times of use that Windows already keeps for your account, the names in your Start menu, and the game shortcuts on your desktop. It shows the list and saves only the apps you add. It never leaves this PC.
- **Use other apps.** This is the "unrelated computer actions" the original design ruled out. When you ask, Emerus reads the names and positions of buttons and boxes in the app in front, through the accessibility interface screen readers use, and clicks, types or scrolls there. It takes no pictures of the screen and sends nothing anywhere. Limits:
  - Only in apps you said yes to, one by one. Remove them in Features > Use other apps. A yes to a browser covers every website in it.
  - Never in games, command windows, the Run box, password managers or Windows' security screens. This goes by program name, so a game or terminal that isn't on the list (`emerus/control/safety.py`) is only protected by the first limit.
  - Never into boxes marked as passwords, or named like a card number, PIN or one-time code.
  - Buttons whose names suggest sending, deleting, buying, submitting and the like need a yes, and so do buttons without a name, and Enter or Delete where they could do that. This goes by the button's name, so **a badly named button could do more than it says**. Many apps also show a Delete right next to a harmless button, and Emerus can mishear, so keep an eye on what it clicks.
  - Only your own words count. The language model can't suggest these actions, and text on the screen is never treated as a request.
  - Form details and saved info are stored unencrypted, like your reminders. Emerus refuses to save anything named like a password, card, code or ID number, and shows saved info on screen without reading it aloud. Emerus fills them in only when you say so, in the app in front, and never submits.
- **Dictation pad: writing files.** Voice saving writes a .txt file only into a folder on your approved list (default Documents and Desktop), only after reading back the full path and hearing "yes", and never over an existing file unless you say "replace". The file name is cleaned (letters, numbers, spaces, dashes) so it can't point to another folder. The Save as… button uses the normal Windows save dialog, where you choose any location yourself.
- **Dictation pad: the microphone.** While dictating, the mic stays open between phrases (it closes while each phrase is transcribed), so the microphone button stays green. Turning the mic off, Stop, closing the pad, or "stop dictation" ends it.
- **Do not disturb** only holds Emerus's own notifications. It doesn't change Windows settings.
- **Lock-in site blocking changes one Windows setting.** While lock-in is on and you've listed sites to block, Emerus points your per-user proxy setting (HKCU, no administrator rights) at a proxy auto-config file served by Emerus on 127.0.0.1. That file sends only the blocked sites to Emerus, which refuses them; every other site goes direct, and Emerus never sees, forwards or logs that traffic. Your previous setting is saved in the Emerus database and put back when lock-in ends or Emerus quits, and on the next start if Emerus crashed. If you use a manual proxy, Emerus won't block sites, because it would break it. This is a focus aid: you can undo it in Windows settings, and browsers or apps that ignore the system proxy aren't affected.
- **Lock-in quick-access bar** opens the sites you added in your default browser. Emerus itself doesn't connect to them. Blocked sites can't be opened from the bar.
- **"Hey Emerus" wake phrase** transcribes short bursts of nearby speech on your PC to check for the phrase, up to three times per burst so the popup can appear early. The audio and text stay in memory and are discarded right after the check, or after your request if you said it in the same breath; nothing is saved or sent. This means the speech model briefly processes conversation near the mic while the wake phrase is on, which openWakeWord-based wake words don't do. Pause stops it. The music player reads only the folder you chose, and doesn't follow links out of it.

- **File search reads your documents to index them**, only in the folders you list (Documents and Desktop by default), skipping hidden folders, AppData, .git, node_modules and virtual environments. It can **open a file it found** in its default app when you say "open 1": only inside those folders, and only documents, pictures and media. Programs, scripts and shortcuts are refused.
- **File sorting moves your files** (on, with a switch in Features). Only loose files lying directly in Downloads, Desktop, Documents, Pictures, Videos or Music, only between those folders or into a new folder inside them, and only after it says what would move and you say yes. It reads names, sizes and dates, never what's inside. It never deletes a file, never replaces one, and leaves folders, shortcuts, hidden files and unfinished downloads alone. If a folder syncs with OneDrive, OneDrive uploads what lands there; Emerus tells you before you answer.
- **Routines** run several of Emerus's own commands from one phrase or on a schedule. Each step is matched with the built-in phrases only (never the language model) and goes through the same checks as anything you say. Routines can't delete anything, move files, start dictation or run another routine, and a step that would need an answer is skipped.
- **Plugins run code you add.** This is the biggest exception to "Emerus only does a fixed list of things". A plugin is Python that runs inside Emerus with the same access to your files as Emerus. Limits: off until you switch Plugins on; each file must be approved by you, and Emerus checks its SHA-256 fingerprint at every load, so a changed file isn't run until you approve it again; built-in phrases are matched first, so plugins only see requests nothing else understood; a crashing plugin only produces an error reply. The `ctx` helpers are a convenience, **not a sandbox**: a plugin could read your files or undo the network guard. Approve only files you wrote or have read.
- **Pomodoro** can turn lock-in on and off for its focus rounds (only if lock-in mode is on and you leave "Lock in during focus rounds" ticked). A lock-in you started yourself is never ended by a pomodoro break.

## Permissions

- Runs as your normal user. No administrator rights.
- Microphone: through the normal Windows microphone permission for desktop apps.
- Global shortcut: Windows `RegisterHotKey`, which only reports Emerus's own shortcut. It is not a keyboard logger.
- A local named pipe (`emerus-single-instance`) so a second launch just opens the popup. It accepts no data except a "show" signal.

## Microphone behaviour

- The microphone stream is open only while Emerus waits for the wake word, records a request, or is dictating. Recognition starts in the pause after your words, while the stream is still open, so Emerus notices if you go on. It's closed while acting on the request, speaking, paused, or when the wake word is off and you're not pressing Talk.
- The popup and the tray icon show a pink dot whenever the stream is open.
- Turning the microphone off closes the stream within about 80 ms and stops wake-word detection, whether the popup is visible or hidden.
- While waiting for the wake word, the wake word library holds up to the last 10 seconds of audio in a memory buffer. They are overwritten continuously and never leave memory.

## Known limits

- The network guard covers Python code inside Emerus. It cannot control other programs, including Ollama itself, Windows, or drivers. Ollama for Windows checks for its own updates. Turning off cloud features stops prompts from leaving your PC, but Emerus can't verify Ollama's own behaviour.
- A native library that bypasses Python's socket module would not be caught by the guard. None of the libraries Emerus uses need the network once models are installed, but this is not independently audited.
- The reminders database is not encrypted (see above).
- Speech recognition can mishear. Emerus confirms what it did out loud and in the popup so you can catch mistakes, and deleting needs confirmation, but a misheard reminder text can still be saved.
- The wake word can trigger by accident. When it does, Emerus records for a few seconds, transcribes locally, and discards the result.
- Python packages and model files come from third parties (pypi.org, huggingface.co, github.com). Emerus doesn't verify their checksums.
- The file search index is not encrypted, like the main database. It holds copies of text from your documents.
- Phone handoff traffic on your Wi-Fi is not encrypted (see above).
- Approved plugins are trusted code. Emerus can't limit what they do.
- This is a first version without a security review.
