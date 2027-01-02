<img src="emerus/ui/mascot/logo.png" width="128" alt="The Emerus logo: a purple pixel-art plane nose with a shark mouth">

# Emerus

A private desktop assistant for Windows. You talk to it (or type), and it sets reminders and alarms, controls your music, records your screen, sorts your files, and writes emails and messages for you. Speech recognition, the language model and the voice all run on your PC. Emerus blocks its own network access, except to your own calendar and your own Gmail if you choose to link them.

**Website:** [heyemerus.vercel.app](https://heyemerus.vercel.app)

Read [PRIVACY.md](PRIVACY.md) for exactly what is processed, what is stored and the known limits.

**Status:** still in development. To try it, see [Installing Emerus](#installing-emerus). Using other apps by voice is off by default, and filling in forms is experimental.

## Installing Emerus

You need Windows 10 or 11 (64-bit), about 400 MB of free space, and a microphone if you want to talk to it. You don't need Python, administrator rights or an account with Emerus.

1. Download [Emerus-Setup-0.7.2-with-barks.exe](https://github.com/siddhayearnav/Emerus/releases/download/v0.7.2/Emerus-Setup-0.7.2-with-barks.exe) (about 192 MB). Newer versions, when there are any, are on the [releases page](https://github.com/siddhayearnav/Emerus/releases/latest).
2. Open the file. The setup file isn't signed, so Windows may say "Windows protected your PC". If you downloaded it from this page, choose **More info**, then **Run anyway**.
3. Follow the steps. You can choose to start Emerus when you sign in to Windows, and to put an icon on the desktop.
4. Say "Hey Emerus", or click the shark in the system tray and type.

If Windows says that **Smart App Control** blocked the file, there's no "Run anyway" for a single app. Use [Running from source](#running-from-source) instead of turning that protection off.

**First things to do**

- If it can't hear you, open Windows **Settings > Privacy & security > Microphone** and turn on **Let desktop apps access your microphone**.
- Open the Emerus window from the tray icon and look at **Features**. Most of them are off until you switch them on.
- For your own music, choose your music folder in **Settings**. Spotify needs its desktop app, signed in.
- Optional: install [Ollama](https://ollama.com/download) and run `ollama pull llama3.2:3b` (about 2 GB). It helps with unusual wording. Everything in the tables below works without it.

**Updating:** download the newer setup file and open it. It closes Emerus, replaces the program and keeps your reminders and settings.

**Removing it:** Windows **Settings > Apps > Installed apps > Emerus > Uninstall**. Your reminders and settings stay in `%USERPROFILE%\.emerus` until you delete that folder.

**What's different from running the source:** the installed app has one voice (Joe) and listens only for "Hey Emerus". The other voices and wake words have stricter licences or would make the download much bigger.

## What it can do

| Say or type | What happens |
|---|---|
| "Remind me to call Maya tomorrow at 9" | Asks "9 AM or 9 PM?", then saves the reminder |
| "Remind me to stretch in 20 minutes" | Saves it right away |
| "What reminders do I have today?" | Reads out today's remaining reminders |
| "Delete the reminder to call Maya" | Asks you to confirm first |
| "Play Coldplay" / "Play some music" | Plays matching files from your music folder |
| "Open Spotify and play Blinding Lights" / "Play Drake on Spotify" | Finds the song in your Spotify app and starts it (see [Music](#music)) |
| "Play my gym playlist" / "Play my liked songs" / "Shuffle my party playlist" | Finds your playlist in the Spotify app and starts it |
| "Close Spotify" / "Quit Chrome and Discord" | Closes the app the way its X button does, so it can still ask about unsaved work |
| "Lock in for an hour and play lofi" | Does several things in one go |
| "Pause the music" / "Resume" / "Next" / "Previous song" / "Start this song over" / "Stop" | Controls playback |
| "Volume up" / "Set the volume to 40" | Changes the volume |
| "Stop listening" | Pauses Emerus (mic off). Click the mic to turn it back on |
| "What time is it?" / "What's the date?" / "What can you do?" | Answers |
| "Set a timer for 10 minutes" / "Let me know when 30 seconds is up" | Counts down and tells you |
| "Clip that" / "Take a screenshot" | Saves a picture of the screen your mouse is on in Pictures > Screenshots, and copies it so you can paste it. The popup stays out of the picture |
| "Record my screen" / "Screen rec" / "Roll the tape" | Records the screen your mouse is on, with the mouse pointer, until you say "stop the recording" or press Stop on the small black pill. "Stop the recording" needs no "Hey Emerus" while it records. Just "stop" or "cut" works right after another request; later, say "Hey Emerus, stop". The video is saved in Videos > Screen Recordings; "show me the recording" opens the folder. Emerus's popup and the pill stay out of the video |
| "Record my screen with laptop sound" / "with my mic" / "with both" | Records sound too. Both are off to begin with. Settings > Screen recording sets what every recording starts with, and the two buttons on the pill (or "mic off", "turn on laptop sound") switch them while it records. With both on and no headphones, the microphone also picks up the speakers |
| "Hide the island" / "Show the island" | Puts the floating music player away or brings it back |
| "No, I said lock in" | Does it, and remembers what it misheard, so the same mistake works next time. When Emerus isn't sure, it asks "Did you mean …?" and remembers your yes. "Forget what you learned" erases all of it |
| "Never mind" / "Thanks" / "Go away" | Puts the popup away |
| "Remind me to stand up every weekday at 8 am" / "Remind me to call mom every Monday and Thursday at 6 pm" | Saves a repeating reminder (every day, weekdays, weekends, or the days you name). Deleting it stops the whole series |
| "Set an alarm for 7 am" / "Wake me up at 6:30 tomorrow" | Saves it as an alarm (a reminder that says "Alarm"). If that time has passed today, it means tomorrow |
| Right after making or hearing a reminder: "Move that to 5pm" / "Push it back an hour" / "Make it 30 minutes earlier" / "Move it to Friday" | Moves it. "5pm" keeps the day, "Friday" keeps the time. Works for deadlines too |
| "Move the vitamins one to 9 am" / "Move my 5 pm reminder to 6 pm" | Moves an older reminder or deadline. If several fit, it asks which |
| "Set an alarm for 7, no wait, 8 am" / "Open Chrome, I mean Spotify" | Uses the correction. Emails, messages and text you dictate stay as you said them |
| "Cancel it" / "Scrap that" | Deletes the reminder you just made, after you say yes |
| "Add a task to my checklist: go to the gym" / "Add reading for 30 minutes to my daily tasks" | Adds it to your daily checklist. A task that's already there isn't added twice |
| "Mark gym as completed" / "Uncheck reading" | Checks a daily task off, or unchecks it. If several fit, it asks which |
| "What's left on my checklist?" / "How many tasks have I completed today?" | Tells you how today is going |
| "Rename reading to read a book on my checklist" / "Remove meditation from my checklist" | Renames a task, or removes it after you say yes |
| "Snooze" / "Snooze for 5 minutes" | After a reminder goes off: reminds you again (10 minutes if you don't say) |

### Optional features (off until you switch them on)

Turn these on in the Emerus window, under **Features**.

| Feature | Say or type | What happens |
|---|---|---|
| Deadline tracker | "Physics assignment due Friday 11:59 PM" / "Add deadline essay due tomorrow at 5 pm" | Saves it and reminds you 3 days, 1 day and 2 hours before (you choose which), then when it's due |
| | "What's due this week?" / "Any deadlines tomorrow?" | Lists them |
| | "Delete the deadline for physics" | Asks you to confirm first |
| Calendar | "What's on my calendar tomorrow?" / "What's my next meeting?" / "Do I have any meetings this week?" | Reads your online calendar, once you've linked it (see below) |
| Emails and messages | "Send an email to Maya with Sam as cc, the subject is lab notes" / "Open Brave, then Gmail and draft it" / "Open WhatsApp and message Sam" | Writes down what you say, reads it back and sends it after your yes (see below) |
| | "Attach my lab report" / "Send my essay to Maya by email" / "Remove the attachment" | Finds the file in your search folders, says its name and adds it to the email |
| | "Open the physics squad group on WhatsApp" / "Drop a message in the book club group" | Opens a person's chat or a group, or opens it and writes down your message |
| Websites | "Open YouTube" / "Open Brave then YouTube and play lofi" / "Search Google for flights" / "Search YouTube for lofi" | Opens a site from a fixed list in your browser. Uses the App launcher switch |
| Daily brief | "Brief me" / "What's my day?" | Today's reminders and this week's deadlines |
| | (automatic) | Once a day at the time you pick (default 8:00 AM), as a notification, read out loud if you want. If your PC was off at that time, it runs when Emerus starts, up to 4 hours later |
| App launcher | "Open Spotify" / "Launch VS Code" | Opens the program, but only if you added it to your approved list in **Features > App launcher** (file picker, .exe or shortcut). **Find my most-used apps** there suggests the ones you use most, from the counts Windows keeps, Store apps and Epic or Steam games included; you choose which to add. Anything else gets "isn't on your approved app list". If two names match, it asks which |
| Do not disturb | "Do not disturb for 1 hour" / "Turn on do not disturb" / "Turn off do not disturb" | Holds reminders, deadline alerts and the daily brief. They're delivered when it ends, marked as missed. Urgent deadline alerts (2 hours or less before) still come through unless you untick that. Also has buttons in Features and shows in the sidebar and tray tooltip |
| Lock-in mode | "Emerus, lock in" / "Lock in for 2 hours" / "Unlock" | Focus mode: plays a full-screen pixel animation over your desktop that ends on "LOCKED IN" (pick Dark magic, Void rift, Pixel storm or Hellfire in Features, with a Preview button; click or press Esc to skip), holds reminders and alerts like do not disturb, and shows a movable vertical quick-access bar of sites you chose. Music keeps playing unless you tick "Block music". Sites on your blocked list (for example instagram.com) won't load in browsers that follow the Windows proxy setting. Buttons in Features too |
| Use other apps | "Click Reply" / "Click the second link" / "Open the File menu" / "Double click Report" | Presses it in the app in front. If several fit, they get numbers and Emerus asks which. The first time in each app, it asks "Can I click and type in ... from now on?" |
| | "Type see you at 5" / "Type cats in the search box" | Types into the box you're in, or the one you name. Never into password, card or code boxes |
| | "Scroll down" / "Go back" / "New tab" / "Select all" / "Copy that" / "Press enter" | Does that. Enter and Delete need a yes where they could send or delete something |
| | "Show numbers", then "click 12" | Puts a number on everything you can click, for buttons without a name |
| | "Fill in this form", "autofill this", "put my info in" (experimental) | Not proven on real forms yet, so check every box yourself. Fills the empty boxes it recognizes with the details and saved info from **Features > Use other apps**. If saved info only nearly fits, it asks first. Then it asks you for the rest one by one. Say "skip" or "stop". It never submits the form by itself |
| | "Put my GitHub here", "drop my email in this box" | Types one thing you saved into the box you're in |
| | "What's on my screen?" / "Read this page" / "Read the selected text" | Says which app and page you're in, or reads the start of the text out loud |
| | "Switch to Discord" | Brings its open window to the front, or opens it if it isn't open |
| | "Open Notepad and type shopping list" | Steps run in order. Emerus waits for the app, and if one step doesn't work, it stops there |
| Dictation pad | "Start dictation" / "Take a note" / "Start brainstorming" | Opens the dictation pad and writes down what you say. While it's on, speech goes into the pad, not to commands (except the phrases below). The mic stays open until you say "stop dictation", press Stop, close the pad, or turn the mic off |
| | "New line" / "New paragraph" / "Scratch that" | Edits the pad |
| | "Save as plant ideas in documents" | Reads back the full path ("Save as C:\Users\you\Documents\plant ideas.txt?") and saves only after you say yes. Only into folders on your approved list (Documents and Desktop by default, edit in Features). Won't overwrite an existing file unless you say "replace" |
| | "Stop dictation" | Leaves dictation. The text stays in the pad until you clear it or quit Emerus |
| Pomodoro timer | "Start a pomodoro" / "Start a 50 minute pomodoro for 3 rounds" | Focus rounds with breaks (25/5 by default, a long break every 4th round). Emerus says when to break and when to get back to it, and locks in during focus rounds if lock-in mode is on. The **Focus** page has Start/Skip/Stop and the lengths |
| | "Skip the break" / "How much time is left on the pomodoro?" / "Stop the pomodoro" | Does that |
| Focus stats | "Focus stats" / "How much did I focus today?" / "How much did I focus last week?" | Totals from finished pomodoro rounds and lock-ins you started. The Focus page shows a chart of this week. A weekly report arrives on Monday mornings (switch off on the Focus page) |
| Routines | "Start work mode" / "Run work mode" / just "work mode" | Runs the steps you saved, in order, for example: open VS Code, lock in for 50 minutes, play lofi. Steps are written the way you'd say them and use the built-in phrases. A routine can also run by itself (for example weekdays at 8:30). Set them up in **Features > Routines** |
| | "Make a routine called study time that locks in for 20 minutes and then plays lofi" | Reads the routine back and saves it after your yes. Set the time it runs by itself in the Emerus window |
| | "What routines do I have?" | Lists them |
| File and notes search | "Find my physics notes from last week" / "Where is my resume?" / "Search for titration" | Searches file names and text inside documents in the folders you approved (Documents and Desktop by default). Understands "notes", "PDF", "slides", "spreadsheet", "photos", and "today", "yesterday", "this/last week", "this/last month". Then say "open 1" or "show 2 in its folder". Never opens programs or scripts |
| File sorting (on, with a switch) | "Clean up my downloads" / "Sort my desktop" / "Organize my documents by month" | Tells you how many files would go into which folder (Pictures, PDFs, Installers and so on) and waits for your yes. Loose files only: folders, shortcuts and unknown types stay. Never deletes or replaces a file |
| | "Move the PDFs from downloads to documents" / "Move screenshots older than a month to pictures" / "Put my physics files in a folder called school" | The same, for the files you name. Without a folder it looks in Downloads and Desktop |
| | Before you say yes: "Only the pictures" / "Not the PDFs" / "By month instead" | Changes the plan and asks again |
| | "Put them back" / "Undo that" | Undoes the last move, up to a week later |
| Plugins | Whatever the plugin teaches it, e.g. "flip a coin", "roll two dice" | Small Python files you put in the plugins folder and approve one by one. See [Writing a plugin](#writing-a-plugin) |

**Desktop widgets** (also optional): small, shiny piano black cards that sit on your desktop below other windows. Switch each one on under **Features**:

- **Reminders widget**: your next few reminders.
- **Deadlines widget**: what's due soon with time-left badges (needs the deadline tracker).
- **Today widget**: the date and one timeline of today's reminders and the deadlines in the next 7 days (needs the daily brief; deadlines need the deadline tracker).
- **Checklist widget**: the shark with what's left of your daily checklist in its mouth. Click a task and it gets eaten. You have a second to click again if it was the wrong one. When everything is done it chomps and the mouth snaps shut (without the chomp if animation effects are off in Windows).
- **Music island** (on by default): a floating piano black player at the top of the screen that appears only while music is playing or paused, from your folder or in the Spotify app. Previous, play/pause and next are always there, next to the song's cover (from Spotify, the song file, or a cover.jpg in its folder); a thin line along the bottom shows how far the song is. Hover it for the progress bar, volume and stop, or scroll over it to change the volume. For Spotify, that changes the computer's volume, and stop pauses the song and hides the island until something plays again. The arrow button hides the island while the music plays on. To bring it back, right-click the Emerus tray icon and choose Show music island; it also comes back when you start music again after stopping it. Drag it anywhere: at the left or right side of the screen it stands upright, and anywhere else it lies flat.

Drag them anywhere and they remember the spot. Near a screen edge they line up by themselves, stacked on the left and right and side by side at the top and bottom, without covering each other or the music island. If a screen is unplugged or changes size, they move to where you can see them. Move the mouse over a widget to see its X, which hides it and turns its switch off.

**Right-click a widget to edit what's in it**: change a name or a time, remove something, or add something new. It lists everything, also what the widget has no room for. Press Enter or **Save** to keep the changes, Esc to leave things as they were.

### Emails and messages by voice

Switch it on in Emerus > Features > Emails and messages. Then say who it's for, and just talk. A small card in the corner shows the text. It never takes the keyboard, so you can go on typing in another window.

- **What you can say in one go:** the address or a name it knows, cc, bcc, the subject and the text. Emerus asks for whatever is missing.
- **While you talk:** "new line", "new paragraph", "scratch that", "change Monday to Tuesday", "change the subject to ...", "add Sam to cc". Start with "Hey Emerus" to ask for something else in between.
- **When you're done:** say "that's it", or stop talking for 8 seconds. Emerus reads it back and asks "Should I send it?". Only a plain "yes" or "send it" sends it. Any change asks again.
- **Later:** "cancel the email" and "continue the email".
- **Files:** "attach my lab report", "attach my latest screenshot", "remove the attachment". You can say it in the first sentence, while you dictate, or when it asks whether to send. It looks in your search folders, so file search has to be on. If several files fit, it asks which. The Attach button on the card takes a file from anywhere. Programs and scripts aren't allowed, and all files together can be 18 MB. Big ones take a while: 5 MB took 50 seconds in a test. Messages can't have files.

To let Emerus send emails itself, link your Gmail: turn on 2-Step Verification, make an app password at myaccount.google.com/apppasswords, and paste its 16 letters into the card on the Features page. Some accounts, such as school and work ones, don't allow app passwords. Without a link, Emerus opens the finished email in Gmail and you press Send.

WhatsApp messages go through the WhatsApp app on your PC, with its window behind yours. Emerus asks once if it may use WhatsApp, puts your words in the message box and presses Send after your yes. Line breaks become spaces there. In other apps, such as Instagram or Discord, it opens the app and copies the text for you to paste.

### Linking your calendar

This feature goes online, so it stays off until you link a calendar in Emerus > Features > Calendar.

1. On your computer, open Google Calendar > Settings > your calendar > Integrate calendar.
2. Copy "Secret address in iCal format".
3. Paste it into Emerus > Features > Calendar and press Link.

Emerus can only read your calendar, never change it. New events can take a while to show up in that link. If the link ever gets out, press Reset in Google Calendar to replace it. [PRIVACY.md](PRIVACY.md) says exactly what is sent.

When a feature is off, Emerus says so instead of acting, and its alerts stop. Saved deadlines stay until you delete them (Privacy page).

Why a dictation pad instead of typing into Notepad: typing into another program ("Use other apps") stops if you click somewhere else mid-sentence, and suits a line or two more than a page. The pad is a normal text box: you can fix things by hand, and the Save as… button lets you save anywhere with the usual Windows dialog. Voice saving is limited to your approved folders.

When a reminder is due you get a Windows notification, the popup shows it, and Emerus says it out loud. Reminders that came due while Emerus was closed are shown the next time it starts, marked as missed.

Anything outside that list gets "Sorry, I can't do that." Emerus cannot run commands, open files, browse the web or control other programs. The exceptions are emails, messages and the fixed list of websites described above, the optional "Use other apps" feature described above, the optional app launcher, which can start a program you approved yourself, with no arguments, file sorting, which moves loose files between your own folders after you say yes, Spotify, where it can search for a song and press play, pause and next, and closing apps, which works like clicking their X.

## Talking without repeating "Hey Emerus"

Say "Hey Emerus" once. The popup opens and listens right away, so just say what you want. Only if you stay quiet for 3 seconds does it greet you and ask how it can help. After 7 quiet seconds the popup hides, and you need the wake phrase again (change the time in **Settings**). The same goes when it opened at launch, from the tray or with the shortcut. Time spent talking, working or replying doesn't count. Moving the mouse over the popup or typing starts the 7 seconds again, and half-typed text keeps it open for 30. During that time Emerus acts only on things that sound like requests, and ignores other talk. While music is playing it's stricter, because it can hear the lyrics.

Emerus shows short confirmations such as "Opening Spotify" but doesn't say them, so it's ready for your next request sooner.

**Before you've finished.** Pause, resume, next, volume, lock-in, do not disturb and hiding or showing the music island can start before Emerus is sure you're done, your own phrases for them included. If you go on with something else ("next Friday..."), it takes that back and does what you said. If you add to it ("lock in for 2 hours"), it adjusts. Everything else waits for the end of the sentence. While music is playing, this works only right after "Hey Emerus", because lyrics can contain "pause" and "next" too.

## Teaching Emerus your own words

You don't need these exact words. "Don't let me forget to call mom at 5", "I need to get up at 6 am", "get me out of lock in mode", "my essay is due Friday" and "it's too loud" all work. `emerus/assistant/wordings.py` turns the many ways to ask into the wording above, and `tests/wordings.txt` lists about 1,800 that are checked. For anything else, Emerus compares your request with its example phrases (`emerus/assistant/phrases.json`), and asks "Did you want me to...?" when it's unsure.

Some wordings are ordinary talk too, such as "I'm done" or "I finished the essay". Emerus acts on those only after "Hey Emerus", not on everything it hears while the popup is open.

To change what you say for a mode or command, open **Commands** in the Emerus window and type your own phrase next to it, for example "lock" for lock-in. It works right away after "Hey Emerus" or while the popup is open, the usual words keep working, and "lock for 2 hours" works too. Separate several phrases with commas. One short word is easier to mishear than two or three.

**Also work without "Hey Emerus"** (off by default) lets you say just "lock". Emerus then acts when that phrase is all you say before a pause, so pick words you don't say on their own in normal talk. Commands that need more words, like "play", still need "Hey Emerus".

For phrases that do something longer, create `my_commands.json` in `%USERPROFILE%\.emerus`. Emerus picks up changes right away, no restart needed:

```json
{
  "commands": [
    {"say": ["gym time", "let's work out"], "do": "open Spotify and play workout mix"}
  ],
  "heard_as": {
    "Kesariya": ["case area", "qisariya"]
  },
  "artists": ["Seedhe Maut", "Frizzell D'Souza"]
}
```

- `commands`: when you say one of the `say` phrases, Emerus does `do`, written the way you'd say it. It can only use things Emerus can already do.
- `heard_as`: the right word, then the ways it gets misheard.
- `artists`: singers and bands you play that Emerus gets wrong. It already knows about 340, listed in `emerus/assistant/artists.json`.

### Names of people

Emerus knows about 1,400 common Indian first names and surnames (`emerus/assistant/people.json`). When it hears a word it doesn't know that sounds like one of them, in the dictation pad, a form, a reminder or any other request, it listens to that part again with those names in mind. It still gets many names wrong, above all short ones and in a noisy room.

Names you add yourself work much better, and are spelled your way. Type them in **Settings > Names to spell your way**, most used first: the first five count most. The name in your form details is used too.

## Writing a plugin

A plugin is one `.py` file in the plugins folder (**Features > Plugins > Open plugins folder**; it's `%USERPROFILE%\.emerus\plugins`). The smallest useful one:

```python
NAME = "Coin flip"
DESCRIPTION = "Say “flip a coin”."
PHRASES = [r"flip a coin", r"heads or tails"]   # regular expressions, matched case-insensitively

def handle(text, match, ctx):
    import random
    return random.choice(["Heads.", "Tails."])   # what Emerus says back
```

`ctx` has a few helpers: `ctx.now()`, `ctx.add_reminder("drink water", 45)` (minutes from now, or a datetime), `ctx.reminders()`, `ctx.data_dir` (a folder just for that plugin) and `ctx.log`. **Add example plugins** copies two working examples (`plugins_examples/` in this project) into the folder.

Before a plugin runs you have to switch Plugins on and approve that file. Emerus remembers the file's fingerprint, so if the file changes it stops loading until you approve it again. Built-in phrases always win, so a plugin can't take over a command Emerus already knows. A plugin is ordinary Python with the same access to your files as Emerus, so approve only files you wrote or have read. See [PRIVACY.md](PRIVACY.md).

## Running from source

For changing the code, or if the setup file doesn't work on your PC.

### Requirements

- Windows 10 or 11 (64-bit)
- Python 3.11, 3.12 or 3.13 (3.12 recommended) from python.org
- A microphone and speakers for voice use. Typing works without them.
- About 3 GB of disk space for all models. 8 GB RAM or more is recommended if you use the language model.
- Optional: [Ollama](https://ollama.com/download) for understanding requests the built-in phrases don't cover

No administrator rights are needed for anything below.

### Setup

On this page, choose **Code > Download ZIP** and unpack it, or clone the repository. Open PowerShell in that folder and run:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 -DownloadModels
```

The script:

1. Creates `.venv` and installs the Python packages from `requirements.txt`.
2. Shows you each model download and asks before downloading: the whisper.cpp speech model, the voices (Joe, a backup called Lessac, and the deeper but slower Onyx; about 330 MB together) and the openWakeWord "Hey Jarvis" model.
3. Checks for Ollama. If it's installed, it offers to pull `llama3.2:3b` and to set `OLLAMA_NO_CLOUD=1`, which turns off Ollama's cloud features.
4. Prints a status report.

If you want the local language model, install Ollama first:

```powershell
winget install Ollama.Ollama
```

```powershell
ollama pull llama3.2:3b
```

Without Ollama, Emerus still handles every phrase in the table above using its built-in phrase matching. The model only helps with unusual wording.

### Starting it

Double-click `run_emerus.bat`. Emerus starts in the system tray and shows its bar.

- `run_emerus_debug.bat` does the same with a console window showing logs, which helps when something isn't working.
- Check what's ready without starting the app:

```powershell
.venv\Scripts\python.exe -m emerus --check
```

- Start with voice turned off (typing only):

```powershell
.venv\Scripts\python.exe -m emerus --text-only
```

To start Emerus when you sign in, press Win+R, type `shell:startup`, and put a shortcut to `run_emerus.bat` in that folder.

Close the installed Emerus first if you have it. Both use the same data, and only one can run at a time.

### Building the setup file

`packaging/build.ps1` makes `dist\Emerus-Setup-<version>.exe`. It needs PyInstaller in `.venv`, [Inno Setup 7](https://jrsoftware.org/isdl.php) and the downloaded models. The bark recordings are left out unless you add them yourself.

## The Emerus window

Open it from the tray icon (**Open Emerus window**) or the settings button on the card. Closing it keeps Emerus running in the tray.

- **Home**: live status (state, Talk, mic on/off), a box to type requests, today's reminders and deadlines due in the next 7 days.
- **Checklist**: your daily tasks with a progress bar. Add, rename, remove and check them off. Every day starts unchecked, and the days before stay saved.
- **Reminders**: add reminders with a date picker, see what's coming up, delete one.
- **Deadlines**: the same for deadlines, with "time left" badges. Shows a switch-on card while the tracker is off.
- **Focus**: the Pomodoro timer (start, skip, stop, lengths, lock in during focus rounds) and a chart of this week's focus time.
- **Features**: an on/off switch and the options for every optional feature above, the desktop widgets, the music island, Spotify and the wake word.
- **Commands**: your own phrases for modes and commands.
- **Settings**: shortcut, push to talk, start hidden, wake word, microphone, voice, names to spell your way, screen recording sound, outline color, Ollama model, music folder.
- **Privacy**: what's stored and where, network status (including any blocked attempts), and buttons to delete all reminders, deadlines, the daily checklist, focus history or the search index.

### Appearance

Settings > Appearance changes the outline color of every Emerus window (dark gray, gray, light gray, white, or any custom color). The default is a thin dark line, and the background always stays black. Changes apply right away.

## Using the popup

The popup is just the shark at the top middle of the screen, with a small glassy black text bar under it. If the music island is there, the shark sits under it.

- **The shark** shows the state with its face, here and in the tray: wide eyes while it listens, eyes looking around while it works, a moving mouth and a purple aura while it speaks, dark with closed eyes when it's muted, and red eyes for an error.
- **The text bar** shows what Emerus says. Before that it shows, in gray, what it heard or a short hint. A pink dot in it means the microphone is open. The tray icon gets the same dot.
- **Click the shark to mute.** Emerus stops listening and stops talking, also while the popup is hidden, so the wake phrase won't work. Click again to unmute. Typed requests still work while it's muted, and get a written answer.
- **Right-click the shark** (or the tray icon) for every option: mute, listen now, type a request, a switch for each feature, every page of the Emerus window, the dictation pad, setup notes if something isn't installed, settings, hide and quit. Hover over a feature to see its own options. The menu stays open while you choose; click anywhere else or press Esc to close it. "Type a request" and "Quit" close it too.
- **Drag it** anywhere. It returns to the top middle the next time Emerus starts.
- **Ctrl+Alt+Space** opens it from anywhere with a box to type in. Change it in Settings. If another program already uses it, a setup note tells you.
- **Hide** in the menu (or Esc in the text box) sends Emerus to the tray. It stops talking and only responds again when you say the wake phrase, which also brings the popup back. Reminders and alerts still come through.
- **While it writes an email or message, the shark turns into a small black fin.** It clicks and fills in each field on the card, waits on Send until you say yes, and then turns back. Your own mouse isn't used, and nothing waits for the animation.
- **In other apps** the fin goes to each button or box before Emerus clicks or types there, which takes up to about a second. While it fills in a form, it asks about a box right next to it. Keys and scrolling happen at once, without the fin. While Emerus looks for a chat in WhatsApp's own window, a small shark in the corner says so.
- **The text goes quickly.** About a second after Emerus has said its reply, or once there has been time to read it, only the shark and the microphone dot are left. A question stays until you answer it. You can keep giving requests while the shark is up. Nothing you say is saved.

## Wake word

The default wake phrase is **"Hey Emerus"** or just **"Emerus"**. You can also say a request in the same breath ("Emerus, lock in"). Without "Hey", Emerus checks the sound a second time, because the speech model writes "Emerus" for many similar words ("memories", "Emma"). A few very close words, such as "emeritus", can still wake it.

No ready-made "Hey Emerus" openWakeWord model exists, so this uses the local speech model instead: when Emerus hears speech louder than the room noise, it transcribes that short burst on your PC and checks whether it starts with "Hey Emerus" or "Emerus". Anything else is discarded right away. Trade-offs: it uses more CPU than openWakeWord while people talk nearby, and it can be slower to react (about half a second after you stop talking, plus transcription time). If that's a problem, pick "Hey Jarvis", "Alexa" or "Hey Mycroft" in Settings, which use openWakeWord.

To use a custom phrase such as "Hey Emerus", train a model with openWakeWord's [automatic training notebook](https://github.com/dscripka/openWakeWord#training-new-models) (it runs in Google Colab, separate from Emerus), save the `.onnx` file into `models\wakeword\`, and type its full path into Settings > Wake word. Then restart Emerus.

## Music

Open the Emerus window > Settings and choose your music folder. Emerus indexes audio files in that folder only (mp3, flac, wav, ogg, m4a, aac, wma, opus) and matches your request against titles, artists, albums and file names. It plays them inside Emerus. 

**Artists.** After "play ...", Emerus checks what it heard against about 340 artist names, Indian and international, plus the artists in your music folder. If the words don't fit any of them, it listens to the recording a second time, comparing its sound with those names, so "Weeknd" doesn't turn into "warehouse". "Play Weeknd", "play some The Weeknd songs" and "play the latest Weeknd songs" all start songs by that artist.

**Spotify.** Say "on Spotify", or "open Spotify and play ...", and Emerus opens your Spotify app, searches for the song, and presses the play button that fits, as soon as Spotify shows it. "Open Spotify and play a song" goes on with what you had on last. If Spotify was closed, most of the wait is Spotify starting. If it can't read Spotify's buttons, it uses Spotify's own quick search (Ctrl+K) and starts the top result. When you asked for an artist, it checks who is playing, and pauses and tells you if it's someone else. Plain "play ..." tries your music folder first, then Spotify. Pause, resume, next and stop work on Spotify too; "volume up/down" changes the Windows volume. It needs the Spotify desktop app, signed in. Spotify comes to the front for a few seconds while it searches; if you click elsewhere during that time, Emerus stops and leaves the results open for you. Turn this off with the Spotify switch in **Features**.

## Settings

Settings are saved locally in `%USERPROFILE%\.emerus\emerus.db`. Change them in the Emerus window. Changes to the shortcut and music folder apply immediately. Changes to the wake word, microphone, voice or language model apply after you restart Emerus (right-click the tray icon > Quit, then start it again).

## Project layout

```
emerus/
  app.py               startup, tray, wiring, reminder scheduler
  screen_recorder.py   records the screen; screen_sound.py adds laptop sound and the microphone
  screenshot.py        one picture of the screen
  netguard.py          blocks outbound network from the Emerus process
  plugins.py           optional plugins: discovery, fingerprint approval, loading, matching
  handoff.py           phone handoff (hidden for now: AVAILABLE = False, never starts)
  paths.py             where data and models live
  compose/             optional: emails, messages and websites. session.py is the conversation, mailer.py the only code that
                       sends email, files.py finds attachments, whatsapp.py types into WhatsApp, sites.py the fixed list of websites
  control/             optional: using the app in front
    commands.py        what you can say ("click Reply", "type hello")
    safety.py          what is never touched, and what needs a yes
    screen.py          finding a button or box by its name
    forms.py           which of your details goes in which box
    handlers.py        checks, questions and replies
    windows.py         the Windows calls (UI Automation, keyboard, mouse)
  assistant/
    rules.py           fast built-in phrase matching
    llm.py             local Ollama client (loopback only, JSON schema output)
    actions.py         the fixed list of allowed actions and argument validation
    timeparse.py       deterministic date/time parsing; asks instead of guessing
    engine.py          request -> validated action -> reply; one pending follow-up in RAM
    checklist.py       the daily checklist: what you can say, and which task you mean
    features.py        optional deadline alerts, daily brief, do-not-disturb checks
    apps.py            optional app launcher: approved list, matching, launch
    usedapps.py        suggests your most-used apps for the launcher
    dictation.py       optional dictation: spoken edit/save phrases, safe file names, save confirmation
    recurrence.py      repeating reminders: "every weekday", next occurrence
    routines.py        optional routines: validation, matching by name, schedules
    tidy.py            sorting and moving files: the plan, the moves, putting them back
    filesearch.py      optional file search: index of approved folders, query parsing, safe opening
    pomodoro.py        optional Pomodoro timer and focus stats
  audio/
    pipeline.py        mic, wake word, recording, transcription, speaking (background thread)
    stt.py             whisper.cpp via pywhispercpp
    tts.py             Piper or Kokoro voice, with a backup
    wakeword.py        openWakeWord
  calendar/            optional calendar link: remote.py is the only code that goes online, secret.py encrypts the
                       link, service.py opens and closes the network guard, talk.py understands requests
  music/               player.py plays your folder, spotify.py works the Spotify app, now_playing.py says what's on, covers.py finds covers
  storage/db.py        SQLite: settings and reminders only
  storage/settings.py  defaults (network off)
  ui/                  popup (the shark), menu.py (right-click options), main window (extras.py: Focus page and the newer
                       Features cards), shared pieces (widgets.py), dictation pad, theme and fallback Inter font,
                       logo and mascot (art.py, mascot/), tray icons, global shortcut, desktop detection
plugins_examples/      two example plugins (coin flip and dice, countdown)
scripts/setup.ps1      one-time setup from source
packaging/             builds the Windows setup file
tests/                 unit tests for parsing, validation, reminders, network guard
```

## Running the tests

```powershell
.venv\Scripts\python.exe -m pip install pytest
```

```powershell
.venv\Scripts\python.exe -m pytest
```

The bark recordings for the dogs easter egg (`emerus/ui/barks/*.wav`) aren't in this repository. Without them the dogs still appear but make no sound, and `test_barks_are_over_in_time_with_no_long_silences` in `tests/test_dogs.py` fails. To get the sound back, add six short barks of your own there, named `1.wav` to `6.wav` (22050 Hz, mono, 16 bit, 0.2 to 0.6 seconds each, similar in loudness).

## Known limitations

- Wake word accuracy depends on your mic and room. If it triggers too often or not enough, adjust `wake_threshold` (default 0.5) or use Talk and the shortcut.
- Times without AM/PM ("at 9") always get a follow-up question. That's on purpose.
- Recurring deadlines ("every Monday") aren't supported yet. Recurring reminders are.
- The language model runs on your CPU or GPU through Ollama. On slower PCs, unusual requests can take several seconds. Common phrases skip the model and are instant.
- English only.
- The first start after an update makes a faster copy of the speech model (`ggml-base.en-q8_0.bin`, about 80 MB) next to the original. You can delete it; Emerus makes it again.
- Dictation uses the same speech model as commands. `ggml-base.en` is fine for short notes; for long brainstorming, `ggml-small.en` is noticeably more accurate but slower. Punctuation comes from the model and isn't always right.
- Dictation saves .txt only. Each pause of about 1.5 seconds ends a phrase, so very long pauses split sentences.
- Do not disturb doesn't silence Windows itself, only Emerus. The daily brief is skipped if do not disturb lasts past its 4-hour window.
- The app launcher opens what you picked with Windows' normal "open". A shortcut (.lnk) can carry its own arguments set in Windows; Emerus doesn't add any, but it also doesn't inspect what the shortcut points to.
- See PRIVACY.md for the privacy and security limits.

## Troubleshooting

- **"Speech model not found"**: run setup with `-DownloadModels`, or put a whisper.cpp `ggml-*.bin` file in `models\whisper` and set its name in the database setting `whisper_model_file`.
- **"Ollama is not running"**: start Ollama from the Start menu. Emerus keeps working with built-in phrases.
- **"Model ... is not installed"**: run `ollama pull llama3.2:3b`, or pick another local model in Settings.
- **Shortcut doesn't work**: another app owns it. Choose a different one in Settings.
- **No sound from replies**: check the Voice line in the popup's status list, and your default output device.

## Licence

Emerus is free software under the [GNU General Public License](LICENSE), version 3 or later. You may use, change and pass it on. If you pass it on, changed or not, the people who get it must also get the source code and the same rights. It comes without any warranty.

The setup file also contains other people's work. Their licences are in `THIRD-PARTY-NOTICES.txt` in the installed app's `_internal` folder.
