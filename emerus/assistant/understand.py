"""Understanding requests that aren't worded like a built-in phrase.

Four small steps around the fixed rules in rules.py, all on this computer:

1. fix_transcript(): repairs words the speech model tends to mishear
   ("sportify" -> "Spotify") and time formats it writes oddly ("6.30am").
2. plan(): splits one sentence into several actions ("open Spotify and play
   Starboy"). It splits only where BOTH sides are commands, so names such as
   "Rock and Roll" and reminder texts stay in one piece.
3. PhraseModel: a small text classifier trained at startup on the example
   phrases in phrases.json. It only picks actions that need no details and
   can't delete anything. When it's unsure, Emerus asks instead of acting.
4. Your own phrases, from the Commands page (myphrases.py) and from
   my_commands.json in the Emerus data folder.

Nothing here can add new abilities: every result is an Intent that goes
through actions.validate() like any other.
"""

from __future__ import annotations

import difflib
import json
import logging
import re
from pathlib import Path
from typing import Callable, Collection, Iterable, Optional

import numpy as np

from emerus.assistant import capture, checklist, dogs, mend, rules, slang, tidy, wordings
from emerus.assistant.actions import Intent
from emerus.assistant.artists import Artists, key, sound
from emerus.assistant.closeapp import COMMON
from emerus.assistant.myphrases import COMMANDS, MyPhrases
from emerus.compose import handlers as compose
from emerus.control import commands
from emerus.assistant.timeparse import WHEN_RE, spoken_times

log = logging.getLogger("emerus.understand")

PHRASES_FILE = Path(__file__).with_name("phrases.json")
MAX_STEPS = 5
ACT_AT = 0.60  # do it
ASK_AT = 0.38  # "Did you want me to ...?"
MAX_PROMPT_CHARS = 500

# Everything after these is the user's own words, so a later "and" usually belongs to them.
FREE_TEXT = {"create_reminder", "add_deadline", "find_files", "delete_reminder", "delete_deadline", "followup_move", "move_item"}

QUESTIONS = {
    "music_pause": "pause the music", "music_resume": "resume the music", "music_stop": "stop the music",
    "music_next": "skip to the next song", "music_volume:up": "turn the volume up",
    "music_volume:down": "turn the volume down", "get_time": "tell you the time", "help": "tell you what I can do",
    "daily_brief": "give you your daily brief", "list_reminders": "read your reminders",
    "list_deadlines": "list your deadlines", "lockin_on": "start lock-in mode", "lockin_off": "end lock-in mode",
    "dnd_on": "turn on do not disturb", "dnd_off": "turn off do not disturb", "pomodoro_start": "start a pomodoro",
    "pomodoro_status": "check the pomodoro", "focus_report": "read your focus stats",
    "start_dictation": "start dictation", "pause_listening": "stop listening",
}


ALIKE_AT = 0.86  # how much alike two sentences must sound before one stands for the other
# More ways to say the commands above, for telling what a misheard sentence was.
SOUND_TOO = ["scrap it", "cancel it", "quit lock in mode", "stop lock in", "exit lock in mode", "end lock in", "not this song", "skip this song", "skip this one",
             "skip it", "mic off", "mute the mic", "turn the volume up", "turn the volume down", "stop do not disturb", "do not disturb on", "snooze", "clear all deadlines",
             "clear all reminders", "what's due soon", "let's do a pomodoro", "stop the pomodoro", "skip the break",
             "hide the spotify island", "show the spotify island", "clip that", "what time is it", "what's the date today", "put them back", "clean up my documents"]
# Small words it writes differently, where only one reading makes sense.
_SLIPS = [
    (re.compile(r"^(?P<a>(?!.*\b(?:i|you|we|they|to|can|could|will|would|should|must|please)\b).*\w)[,.]? do (?=(?:on |by |this |next )?(?:mon|tues|wednes|thurs|fri|satur|sun)day\b|(?:today|tomorrow|tonight)\b)", re.I), r"\g<a> due "),
    (re.compile(r"\bad (?=(?:a |my )?(?:deadline|reminder)s?\b)", re.I), "add "),
    (re.compile(r"\bpost-pone", re.I), "postpone"),
    (re.compile(r"^quick (?=lock(?:ed)?[ -]in\b)", re.I), "quit "),
    (re.compile(r"\block and(?=(?: please)?[.!?]*$)", re.I), "lock in"),
    (re.compile(r"\b(\d{1,2}(?::\d\d)?)\s*([ap])\s*gm\b", re.I), r"\1 \2m"),
    (re.compile(r"\bwhat'?s the (?:date|day) to day\b", re.I), "what's the date today"),
    (re.compile(r"^(?P<a>(?:open|close|quit|exit|launch|start|stop) )what'?s up\b", re.I), r"\g<a>WhatsApp"),
    # Only right before the whole name: "often Spotify", "open, Spotify", "open a Spotify and".
    (re.compile(r"^(?!open spotify$)(?:oh |uh |um |yo )?(?:open|opens|opened|opening|often|hope in|up in|upon|happen|opel|oppen|and)[,.]? (?:a |the |up )?spotify(?: (?:bro|bruh|man|dude|and|then|yo))?[,.!? ]*$", re.I), "open Spotify"),
    (re.compile(r"^(?P<a>(?:sort|clean up|organi[sz]e|tidy) )(?:why|by|mine) (?=downloads|desktop|documents)", re.I), r"\g<a>my "),
    (re.compile(r"^spotify(?: please)?[.!? ]*$", re.I), "open Spotify"),
    # From here on: what the speech model really wrote for noisy recordings (tests/test_misheard.py).
    (re.compile(r"^(?:sneeze|snows|news|use|snooze|snoos|snoozed) (?:it|at|that|this)(?= for (?:\d+|an?|five|ten|fifteen|twenty|thirty) (?:min|hour))", re.I), "snooze it"),
    (re.compile(r"^(?:waking|wait|week|make|walk|wakes?) (?:me )?up (?=(?:at|in) \d)", re.I), "wake me up "),
    (re.compile(r"(?P<a>^(?:wake me up|set an alarm|remind me)\b.*\b(?:at|for) )(?P<h>\d{1,2}?):?(?P<m>\d\d)? (?P<p>[ap])\.?$", re.I),
     lambda m: f"{m['a']}{m['h']}{':' + m['m'] if m['m'] else ''} {m['p'].upper()}M"),
    (re.compile(r"^(?:set|said|sat|send|sent) (?:an?|and|in|the) (?:alarm|amount|arm|album|alum|alarmed|a lamb) (?=(?:for|at) \d)", re.I), "set an alarm "),
    (re.compile(r"^(?:set|said|sat|send|sent) (?:an?|and|the) (?:time|timer|timers|tire|dimer|diamond) (?:for|4|of) (?=(?:\d+|an?|half|five|ten|fifteen|twenty|thirty) (?:sec|min|hour))", re.I), "set a timer for "),
    (re.compile(r"^(?:remind you|remained me|remind(?:ed|s) me|remain me|rewind me|remined me) (?=(?:to|about|in|at|that)\b)", re.I), "remind me "),
    (re.compile(r"^(?P<a>remind me\b.*) everyday\b", re.I), r"\g<a> every day"),
    (re.compile(r"^(?P<a>(?:what|which|read|show|list|delete|cancel|clear|set|do i have)\b(?: (?:me|my|the|a|all|any))*) remainder(?=s?\b)", re.I), r"\g<a> reminder"),
    (re.compile(r"^move with (?:the )?(?=\d{1,2}(?::\d\d)? ?[ap]\.?m)", re.I), "move it to "),
    (re.compile(r"^(?:are|had|and|at|ad|added|adding) (?:the |a )?(?:deadlines?|dead lines?) for ", re.I), "add a deadline for "),
    (re.compile(r"\bwhat(?:'?s)? (?:that|the|dead|bed|red|head)[ -]?lines? do i have\b", re.I), "what deadlines do I have"),
    (re.compile(r"^what'?s (?:through|do|to|dew|too|you) (?=(?:this week|today|tomorrow|soon)[?.! ]*$)", re.I), "what's due "),
    (re.compile(r"^what(?:'?s| are| is) (?:up|in|at|and|on)?\s*my (?:calendars?|calenders?|colander|counter) (?=(?:today|tomorrow|this week)[?.! ]*$)", re.I), "what's on my calendar "),
    (re.compile(r"^(?P<a>(?:give me |read me |tell me |what'?s )?(?:my |the )?)daily (?:breath|breaths|break|breaks|breathe|free|beef|grief|breeze|bread|relief|leaf|briefs)(?=[?.! ]*$)", re.I), r"\g<a>daily brief"),
    (re.compile(r"^(?:review|assume|presume|resumed|resumes) (?=the music[?.! ]*$)", re.I), "resume "),
    (re.compile(r"^(?:paws|pose|paused|boss|pass|past|cause|post) (?=the (?:music|song)[?.! ]*$)", re.I), "pause "),
    (re.compile(r"^turn the (?:value|valume|volumes|column|volumn) (?=(?:up|down)[?.! ]*$)", re.I), "turn the volume "),
    (re.compile(r"^turn the volume on(?=[?.! ]*$)", re.I), "turn the volume up"),
    (re.compile(r"^(?:hi|high|hide|hides|hyde)(?: to| the| to the)? music (?:island|on it|iceland|ireland|highland|on land)(?=[?.! ]*$)", re.I), "hide the music island"),
    (re.compile(r"^(?:next|necks|neck|text) (?:sung|son|song|sum|sang|songs)(?=[?.! ]*$)", re.I), "next song"),
    (re.compile(r"^(?P<a>(?:show|bring back|open)(?: me)?(?: the)?) music (?:on it|on one|iceland|ireland|highland|on land)(?=[?.! ]*$)", re.I), r"\g<a> music island"),
    # "stop lock in" must never start it.
    (re.compile(r"^(?:stuff|stock|step|top|staff|stopped|stub|stopping|star|stab) (?=lock(?:ed)?[ -]in\b)", re.I), "stop "),
    (re.compile(r"^(?:started|start|stirred) (?:a |the )?(?:time|timer) for (?=\d)", re.I), "start a timer for "),
    (re.compile(r"^(?P<a>(?:read|show|list|tell)(?: me)?(?: my| the)?) deadline(?=[?.! ]*$)", re.I), r"\g<a> deadlines"),
    # Deleting always asks "Say yes to confirm" first, so a wrong guess here can't delete anything.
    (re.compile(r"^(?:diljit|dilip|dillip|the lead|the late|deleted|deleting|delayed)[, ]+(?=(?:all |my |the )+(?:reminders?|deadlines?)\b)", re.I), "delete "),
]
# Written for Indian English voices asking for each feature (tests/test_slang.py).
_SLIPS += [(re.compile(p, re.I), to) for p, to in (
    (r"^(?:take|takes|jack|check|checks|tech|tex|texts|next)[, ]+(?!an?\b|the\b|this\b|that\b|it\b|my\b|down\b|notes?\b)(?=\w[^,.]{1,40}?,? (?:saying|tell(?:ing)? (?:him|her|them))\b)", "text "),
    (r"^(?:method|massage|messaged|messages|missage)[, ]+(?=.+ (?:on|in|over|via) whats ?app\b)", "message "),
    (r"^turn of (?=\w)", "turn off "),  # "turn of lock in mode" must never start it
    (r"^(?:talk|drop|dock|docs|dot|stuck|top) (?:to )?(?=(?:the (?:music|song|recording|timer|pomodoro)|recording|locking|focus mode|lock(?:ed|ing)?[ -]?in|do not disturb|spotify|playing)\b)", "stop "),
    (r"^stop locking him(?=[?.! ]*$)", "stop locking in"),
    # "For an hour" heard as "for an off" would end lock-in instead of starting it.
    (r"(?P<a>\block(?:ed|ing)?[ -]?in(?: mode)? for (?:half )?(?:an?|one|the next)) (?:off|our|ower|oh|are)(?=(?: please| now)?[?.! ]*$)", r"\g<a> hour"),
    (r"^quid[ ,]*(?=\w)", "quit "),
    # "Type" before a soft H is written as part of the next word: "dipelo there", "TaiPelo Maya", "Tai Pi, how are you?"
    (r"^(?:dive|dip|die|tie|tai|dai|tight|tape|typed?|types),? (?=(?:hello|hi|hey)\b)", "type "),
    (r"^(?:di|die|dai|tai|ty|tie|ti|type)[ -]?(?:pel+ow?|pil+ow|pelo)(?=[ .!?,]|$)", "type hello"),
    (r"^dipelo(?:dex|deth?|dere?)\b", "type hello there"),
    (r"^(?:die|dai|tai|tie|ty|di)[ -]?pi[eh]?,? (?=how are you|there\b)", "type hi "),
    (r"^(?:taipei|type a|die pile|tie pile) will(?= be\b)", "type I'll"),
    (r"^fire of (?=\w+[.!]?$)", "fire up "),
    (r"^short (?=the (?:island|widgets?|dogs?)\b)", "show "),
    # "Back an hour" ends in a mumble.
    (r"^(?P<a>(?:push|move|bump|shift|put) .*\b(?:reminder|alarm|deadline|timer|it|that|one) back) and (?:up|ar|on|back|forth|our|are|out|hour)(?=[?.! ]*$)", r"\g<a> an hour"),
    (r"^(?:post[ -]?phone|postponed|post[ -]pone|both phone) (?=(?:the|my|it|that)\b)", "postpone "),
    (r"^(?P<a>(?:move|push|change|reschedule) .+?) (?:one|1) ?(?:-|to|two|2) ?(?=\d{1,2}(?::\d\d)? ?[ap]\.?m)", r"\g<a> one to "),
    (r"^(?P<a>(?:make|create|add|build|set up) (?:me )?(?:a|another|my) (?:new )?routine) (?:cold|call|cord|code|calls|named|gold|goal|coal|god|old) ", r"\g<a> called "),
    (r"^(?:film|phil|feel) (?=(?:in|out) (?:this|the|that|my) form\b)", "fill "),
    (r"^(?:pull|bring) up (?=(?:you ?tube|g-?mail)(?: please| now)?[?.! ]*$)", "open "),  # not "turn the volume up"
    (r"^(?P<a>(?:fill|filling) (?:in|out|up)? ?(?:this|the|that|my)) (?:phone|poem|film|foam|farm|from|forum|bone|bond|born|firm|fawn|warm)(?=(?: for me| please| now| with my .+)*[?.! ]*$)", r"\g<a> form"),
    # "Lofi" is written as "lock in", and playing music must never lock the laptop.
    (r"^(?P<a>(?:play|put on|put|find|search(?: for)?|look up|listen to|you ?tube|open you ?tube and (?:play|search(?: for)?))[ ,]+(?:a |some |the )?)lock[ -]?in\b(?: (?:week|beat|beats)\b)?", r"\g<a>lofi"),
    (r"^(?P<a>search .+?) for (?=(?:you ?tube|spotify|google)[?.! ]*$)", r"\g<a> on "),
    (r"^search for (?=(?:you ?tube|spotify|google) for \w)", "search "),
    (r"^(?P<a>(?:write|send|draft|type|drop|shoot|compose|put together|let'?s write|let'?s send)\b(?: \w+){0,2}?) and (?=e-?mail\b)", r"\g<a> an "),
    (r"^(?:begin|start|dive|type) (?:to|and be|and|on) (?:e-?mail|mailed) to\b", "write an email to"),
    (r"^fire (?:open|of|up) (?:an? )?(?=e-?mail\b)", "fire off an "),
    (r"^(?:choose|chose|shoes|shoot|should) (?:an?|the) (?=(?:message|text) to\b)", "shoot a "),
    (r"^(?:time for|dive an?|type for|draw for|drop for|drawer) (?=message to\b)", "type a "),
    (r"^(?:stay|se|they) (?:high|hi|hey) to (?=.+ on whats ?app\b)", "say hi to "),
    (r"^(?:bring|pin|being|paying) me (?=(?:at|in) (?:\d|an?\b).* to \w)", "ping me "),
    (r"^(?P<a>\d{1,2}(?::\d\d)? ?[ap]\.?m\.?) (?:alon|along|a lamb|alarmed|alan|allah?m)(?=[?.! ]*$)", r"\g<a> alarm"),
    (r"^(?:start|set|step) (?:at|with|for|up|the|of)(?: an?)? (?=\d+[ -](?:minutes?|hours?|seconds?) timer)", "set a "),
    (r"^step (?=(?:an?|the) (?:timer|alarm|reminder)\b)", "set "),
    (r"^what (?:alums|albums|arms|an answer|elms|alarm|a lamps?) (?=(?:do i have|are set)\b)", "what alarms "),
    (r"^(?:went|when|wins|one's) my next (?=(?:reminder|alarm|meeting|class|event)\b)", "when's my next "),
    (r"^(?:at|and|had|ad) (?:a|the) deadline (?=\w)", "add a deadline "),
    (r"\bis (?:you|view|dew|do|drew) (?=(?:on |by |this |next )?(?:mon|tues|wednes|thurs|fri|satur|sun)day\b)", "is due "),
    (r"^(?:news|use|snows|knows|snooze) for (?=\d+ minutes?[?.! ]*$)", "snooze for "),
    (r"^(?:dive|tie|tight|time) what (?=i (?:say|said)\b)", "type what "),
    (r"^(?:unused|on mute|a mute) (?=(?:my )?notifications\b)", "unmute "),
    (r"^(?:lem+|lamb|limb|lemn?o|let him) (?=(?:message|know at|listen|open|text|get|see|play|hear|search|email|set|check)\b)", "let me "),
    (r"\bd ?(?:&|and|n) ?d(?=[?.! ]*$)", "do not disturb"),
    (r"^at (?=[\w' ]*\b(?:assignment|homework|project|exam|test|essay)\b.*\b(?:due |on |by )?(?:mon|tues|wednes|thurs|fri|satur|sun)day\b)", "add "),
    (r"^close (?:the )?volume\b", "lower the volume"), (r"^(?:review|reduced|produce) (?=the volume\b)", "reduce "),
    # "Pause" is heard as "close", "post", "board" or "bose", and "reset" as "we set".
    (r"^(?:close|post|pose|point|bose|board|vote|what|poss|paws) (?:the |a )?(?=(?:music|song)[?.! ]*$)", "pause the "),
    (r"^(?:post|pose|bose|board|vote|poss|paws|boss)[,. ]+[\"“]?(?=spotify\b)", "pause "),
    (r"^(?:post|pose|bose|poss|paws|pours)(?=[?.! ]*$)", "pause"),
    (r"^(?:play set|we set|play sit|read it to|rathod|without|re-set|recent|receipt) the (?=(?:song|music|track)[?.! ]*$)", "reset the "),
    (r"^(?:we set|we sit|play sit|re-set)(?=[?.! ]*$)", "reset"),
    (r"^(?:next dom|nick thong|next\. next\. om|next thong)(?=[?.! ]*$)", "next song"), (r"^(?:licked|necks|nexts|skid)(?=[?.! ]*$)", "next"),
)]
# The wrong word, or the words in another order, said in a hurry (tests/test_mend.py).
_LONG = r"(?:\d+|an?|half an|one|two|three|five|ten|fifteen|twenty|thirty|forty[ -]five) (?:sec\w*|min\w*|hours?)"
_DAY = r"(?:(?:on |by |this |next )*(?:mon|tues|wednes|thurs|fri|satur|sun)day|today|tomorrow|tonight)\b"
_CLOCK = r"(?:\d{1,2}(?::\d\d)? ?[ap]\.?m\b|\d{1,2}:\d\d\b|\d{1,2} (?:o'?clock|in the (?:morning|afternoon|evening)|tomorrow|tonight)|noon|midnight)"
_SLIPS += [(re.compile(p, re.I), to) for p, to in (
    # Heard in more voices, some of them noisy.
    (rf"^(?:along|alone|alham|allah?m|alum|a lamb|alarmed|i learned|alarms) (?=(?:at|for) {_CLOCK})", "alarm "),
    (rf"^(?:start|set|started|said) (?:an? |the )?(?:uttam|autumn|atom|item|time|timing|attempt|at time|dime|tamer|tyre|timer's) for (?={_LONG})", "set a timer for "),
    (rf"^(?P<a>(?:start|begin|do) (?:an?|the) [pb]\w+) over (?={_LONG})", r"\g<a> for "),
    (r"^any deadlines? to ?move(?=[?.! ]*$)", "any deadlines tomorrow"),
    (r"^(?:at|ad|add|and|had) (?:an?|the) deadline[.,]+ (?=\w)", "add a deadline, "),
    (r"\bmy (?:must|not|mass|mats|mouths|mats'|moths|marks) (?=(?:assignment|homework|project|exam|test|class)\b)", "my maths "),
    (r"^close (?:this|the) (?:time|tap|type|top|tub|tabs|town)(?=[?.! ]*$)", "close this tab"),
    (r"^open (?:an?|the) new (?:time|tap|type|top|tub|tabs?|town)(?=[?.! ]*$)", "open a new tab"),
    (r"^do not (?:get there|deserve|the stop|this turn|the turn|this stop|the stub|just stop|get stop) (?=(?:for|until|till)\b)", "do not disturb "),
    (r"^(?:filming|feeling|filling|film in|fill in|feel in) (?:this|the) (?:song|one|foam|film)(?=[?.! ]*$)", "fill in this form"),
    (r"(?P<a>\block(?:ed|ing)?[ -]?in for (?:\d+|two|three|four)) (?:times|ours|our|hour's|powers)(?=[?.! ]*$)", r"\g<a> hours"),
    (r"^(?:use|view|viewed|mood|moot|meet) the volume(?=[?.! ]*$)", "mute the volume"),
    (r"(?P<a>\bmy )(?:light|like|lite|lied|licked|life|lights) songs?\b", r"\g<a>liked songs"),
    (r"^(?P<a>(?:play|put on|find|search(?: for)?)[ ,]+(?:a |some |the )?)(?:loffee|lo[ -]?fee|loafy|low[ -]fee|loffy|love fee|lofty)\b", r"\g<a>lofi"),
    (r"\b(?P<a>record(?:ing)? (?:my |the )?)(?:stream|scream|string|green|spring|skin)\b", r"\g<a>screen"),
    (r"^(?:we start|we started|restarted|re-start|this start) (?=(?:the|this) (?:song|music|track)[?.! ]*$)", "restart "),
    (r"^(?:news|snus|snows|sneeze|snus|snoop|snoose|noose|is news)(?=[?.! ]*$)", "snooze"),
    (r"^(?:news|snoop|noose|nose|snows|sneeze) (?:is|its|it's|it) (?=for \d+ min)", "snooze it "),
    (r"\b(?P<x>\d{1,2}(?::\d\d)?) ?p\.?m\.? (?=in the morning\b)", r"\g<x> "),
    (r"\b(?P<x>\d{1,2}(?::\d\d)?) ?a\.?m\.? (?=in the (?:evening|afternoon)\b)", r"\g<x> "),
    (r"^(?:get|give|keep|kip|skipped|escape|scape) the break(?=[?.! ]*$)", "skip the break"),
    (r"^(?:close|short|salt|sought|sword|shot) my (?=(?:desktop|downloads|documents)[?.! ]*$)", "sort my "),
    (r"^stop locking(?=[?.! ]*$)", "stop lock in"),
    (r"^what (?:an awesome|an alarm|alarms? (?:is|a)|arms are|elephants are) set(?=[?.! ]*$)", "what alarms are set"),
    (r"^(?:watch|what|which|wats|watching|what is|what's) (?:on |in |an |and )?my (?=calendar(?: (?:today|tomorrow|this week|for .+))?[?.! ]*$)", "what's on my "),
    (r"^(?P<a>(?:reminder|remind me|set a reminder)\b.* [ap]\.?m\.?(?: tomorrow| today)?[.,]? )jim(?=[?.! ]*$)", r"\g<a>gym"),
    (rf"^(?:alan|alon|alain|allen|elan|alam|a long|island) (?=(?:at|for) {_CLOCK})", "alarm "),
    (rf"^(?:time (?:up|out|off|or)|(?:tata|dot for|for|dot a|that|the) timer) for (?={_LONG})", "set a timer for "),
    (rf"^(?:other|are the|or the|our|are) deadlines?(?: for)?[,.]? (?=\w.*\b{_DAY})", "add a deadline for "),
    (r"^any deadline (?=(?:today|tomorrow|this week|soon)[?.! ]*$)", "any deadlines "),
    (rf"\bis (?:dewan|do on|2|two|to|too) (?=(?:on )?{_DAY})", "is due "),
    (rf"^what(?:'s| is) (?:2|two) (?=(?:today|tomorrow|this week)[?.! ]*$)", "what's due "),
    (r"^(?:when did|when it|went is|when's is) my next\b", "when is my next"),
    (r"^what do you (?=(?:tomorrow|today|this week)[?.! ]*$)", "what's due "),
    (r"^what do i have to (?:borrow|model|morrow)(?=[?.! ]*$)", "what do I have tomorrow"),
    (r"^press (?:the tape|at gate|the scape|his cape|a skate|a scape|the skate|is cape|the cape)(?=[?.! ]*$)", "press escape"),
    (r"^(?:drop|top|stuff) (?:play|playing|plain)(?=[?.! ]*$)", "stop playing"),
    (r"^do i have to be reminded(?=[?.! ]*$)", "do I have any reminders"),
    (r"^reminding me (?=every\b)", "remind me "),
    (r"^(?:need|knees|close|closed)(?: it)? (?=for \d+ minutes?[?.! ]*$)", "snooze it "),
    (r"^hit (?=(?:the|this) (?:song|track|break)[?.! ]*$)", "skip "),
    (r"^(?:put one|good on|foot on|but on) (?=some \w)", "put on "),
    (r"^(?:close|call|crawl|stroll) (?=to the (?:bottom|top)[?.! ]*$)", "scroll "),
    (r"^go (?P<x>up|down)(?: a (?:bit|little))?(?=[?.! ]*$)", r"scroll \g<x>"),
    (r"^and do (?=(?:that|it)[?.! ]*$)", "undo "), (r"^undo the (?:moon|mood|moves?|movie)(?=[?.! ]*$)", "undo the move"),
    (r"^open (?:via|the|by|a|fire)(?: an?| the)? explorer(?=[?.! ]*$)", "open file explorer"),
    (r"^open setting(?=[?.! ]*$)", "open settings"),
    (r"^(?:start|started|star) (?:vocal|pocket|local|focal|folks|focused|forecast) mode(?=[?.! ]*$)", "start focus mode"),
    (r"^(?:and|an|in|end|stop) (?:vocal|pocket|local|focal|folks|focused|forecast) mode(?=[?.! ]*$)", "end focus mode"),
    (r"^start (?:at|for|a) (?=(?P<n>\d+) minutes? (?:from|per|for) \w+[?.! ]*$)\d+ minutes? (?:from|per|for) \w+", r"start a \g<n> minute pomodoro"),
    (r"\b(?:p[ro]*mo the ro\w+|pamo the ro\w+|per mood\w+|commode a ro\w+|(?:up )?a motor ro\w+)", "a pomodoro"),
    (r"\ba a pomodoro\b|\bthe a pomodoro\b", "a pomodoro"), (r"\bminute a pomodoro\b", "minute pomodoro"),
    (r"^(?P<a>(?:clean(?: up)?|sort|organi[sz]e|tidy(?: up)?) (?:my |the ))(?:down(?!load)\w+|don loads|town loads)(?=[?.! ]*$)", r"\g<a>downloads"),
    (r"^(?:dil|del|till|tel|dell) (?=\w+[, ].* on whats ?app\b)", "tell "),
    # The wrong word, not a misheard one.
    (rf"^(?:set|start|put|keep|make|add) (?:an? |the )?timer (?:for|at|of|to) (?={_CLOCK})", "set an alarm for "),
    (r"^(?:remind me|reminder|set (?:me )?a reminder)(?: for| of| to set)? an alarm (?=(?:at|for|in|tomorrow|on)\b)", "set an alarm "),
    (r"^(?:remember|reminder|reminding|reminds) me (?=(?:to|about|at|in|that|on|tomorrow)\b)", "remind me "),
    (r"^(?:on|start|play) (?:the |my )?(?:music|songs?) (?:again|back)(?=[?.! ]*$)", "resume the music"),
    (r"^on (?:the |my )?(?:music|songs?)(?=[?.! ]*$)", "resume the music"),
    (r"^(?:next|forward|change|other) (?:the |this |my )?(?:music|track|song)(?=[?.! ]*$)", "next song"),
    (r"^(?:back|before|backward|rewind) (?:the |this |my )?(?:music|track|song)(?=[?.! ]*$)", "previous song"),
    (r"^(?:make|keep|turn|put|do) (?:the |my )?(?:volume|sound|music) (?:less|lesser|low|lower|small|smaller|slow|slower|soft|softer)(?=[?.! ]*$)", "turn the volume down"),
    (r"^(?:make|keep|turn|put|do) (?:the |my )?(?:volume|sound|music) (?:more|high|higher|loud|louder|big|bigger|full)(?=[?.! ]*$)", "turn the volume up"),
    (r"^(?:do|does|don'?t|no) (?:not )?disturb(?:ed|ing|s)?(?=[?.! ]*$)", "do not disturb"),
    (r"^(?:open|start) (?:the |my )?note ?pad dictation(?=[?.! ]*$)", "open dictation pad"),
    (r"^(?:take|get|grab) (?:a |the )?(?:screen|shot of (?:the |my )?screen|screen photo|screen pic(?:ture)?)(?=[?.! ]*$)", "take a screenshot"),
    (r"^(?:off|switch off|turn off) (?:the |my |this )?(?:screen )?recording(?=[?.! ]*$)", "stop recording"),
    (r"^(?:off|switch off) (?:the |my )?alarms?(?=[?.! ]*$)|^alarms? off(?=[?.! ]*$)", "cancel the alarm"),
    (rf"^(?P<a>cancel|delete|remove|off|switch off|turn off) (?:the |my )?alarm (?:of|for|at) (?P<x>{_CLOCK})(?=[?.! ]*$)", r"\g<a> the \g<x> alarm"),
    (r"^(?:do|put|drop|give|make) (?:a |an )?whats ?app(?: message| text)? to (?P<x>[\w' ]+?)(?=(?: saying| that|[?.!,]| *$))", r"send a message to \g<x> on WhatsApp"),
    (r"^(?:do|put|give|make) (?:a |an )?(?=(?:message|text) to \w)", "send a "),
    (r"^(?:do|put|give|make) (?:a |an )?(?=e?-?mail to \w)", "send an "),
    (r"^tell to (?=\w)", "tell "),
    (r"^(?:(?:the )?date(?: of)? today|which (?:day|date)(?: is)?(?: it)?(?: today)?|what (?:is|s) (?:today|todays|today's) (?:date|day)|today'?s? (?:date|day))(?=[?.! ]*$)", "what's the date today"),
)]
_YO = re.compile(r"^(?:you|your|you'll)[,.]? (?=(?:get rid of|let'?s|turn (?:on|off|up|down)|search|message|text|e-?mail|mail|open|close|play|pause|stop|skip|set|remind me|wake me|"
                 r"screen ?shot|take a|lock in|unlock|what'?s|what are|start|launch|put on)\b)", re.I)
_TO_EMERUS = re.compile(r"^(?:close|vote|board|boys)(?=[?.! ]*$)", re.I)  # "Hey Emerus, pause", and nothing after it
# Names of features. Not in a reminder or a deadline, because those are your own words.
_NAME_SLIPS = [
    (re.compile(r"\b(?P<a>(?:start|stop|begin|cancel|skip|end|run|kill|do|set|finish)\b(?: (?:an?|the|my))?(?: \d+[ -]minutes?)?) (?:[pb]r?[aeiou]m[aeiou]\w{0,3}[dt][aeiou]r\w{0,2}|[pb][aeou]m\w{1,4}d\w{1,4}|promoters?|komodo(?: room)?|primodero)(?=(?: timer)?(?: for .+| and .+| please)?[?.! ]*$)", re.I), r"\g<a> pomodoro"),
    (re.compile(r"\b(?:dictation (?:pet|pat|bad|bed|path|pack|part|pads|plan|plane|pan|pass|bag|back|pot|padded|box|time|page)|(?:(?<=the )station|depletion|dedication|deception|digitation) (?:pad|bag|pet|pat))(?=(?: and .+| please| now)?[?.! ]*$)", re.I), "dictation pad"),
    (re.compile(r"\b(?:to|the|two|you) not disturb(?=(?: mode)?(?: on| off| one| won| arm| for .+| until .+| till .+| and .+| please| now)?[?.! ]*$)", re.I), "do not disturb"),
    (re.compile(r"(?<=do not disturb) (?:one|won|arm)(?=[?.! ]*$)", re.I), " on"),
]
_YOURS = re.compile(r"\b(?:remind|reminders?|deadlines?|due)\b", re.I)
# Too far from the right words to act on, but close enough to ask "Did you mean ...?"
_UNSURE = [
    (re.compile(r"(?:walk|work|rock|block|clock|knock|luck|lack|log|look|lark)[ -]?(?:in|ing|and|it|on|him)(?: mode)?(?P<r> (?:for|until|till) .+)?", re.I),
     lambda m: "lock in" + (m["r"] or "")),
    (re.compile(r"turn (on|off) .*\b(?:not|knot|nasa|nut|know)\b.*\b(?:serve|serves|surf|surfs|disturbed|stir|server|just)", re.I),
     lambda m: f"turn {m[1].lower()} do not disturb"),
    (re.compile(r"do not disturb (?:bob|us|of|op|hop|oh|or)", re.I), lambda m: "do not disturb off"),
]
# Of those, what people say all day. Nobody is asked about these unless they said "Emerus".
_EVERYDAY = re.compile(r"(?:walk|work|rock|block|clock|knock|luck|lack|log|look|lark)[ -]?(?:ing|it|on|him|and)\b.*|(?:log|clock|look|work|knock)[ -]?in\b.*", re.I)
# Verbs to try in place of a first word that means nothing: "quick Spotify" -> "quit Spotify".
_VERBS = ["open", "close", "quit", "launch", "stop", "pause", "resume", "skip", "delete", "cancel", "postpone", "snooze", "hide", "show", "read",
          "sort", "organize", "clean up"]
VERB_AT = 0.6  # how much alike the two words must be
VERB_APP_AT = 0.5  # enough right before the name of an app: "watch Chrome" -> "launch Chrome"
WORD_AT = 0.5  # one wrong word in a command must sound this much like the right one
NEARLY_AT = 0.78  # sounds enough like a command to ask about it (ALIKE_AT is enough to do it)
# Never offered as a guess: these delete, close or move something.
_NOT_A_GUESS = {"followup_cancel", "delete_reminder", "delete_deadline", "close_app", "files_back", "move_files"}

# "End lock in" is also written as "And lock in", which starts it when it isn't on.
_END_LOCK_IN = re.compile(r"^(?:and|an|in|any|ant) (?=(?:lock(?:ed)?[ -]in(?: mode)?|focus mode)[?.! ]*$)", re.I)
# "Unlock" said on its own is often written as "And lock." Only while locked in, and only if nothing else was said.
_UNLOCK = re.compile(r"(?:(?:and|an|on|un)[ -]?lock|un-?luck|on luck|unlink(?: it)?|unlock(?:ed|s|ing))(?P<end>(?: please| now| it)?[.!? ]*)", re.I)

_THANKS = re.compile(r"(?:hey\s+)?(?:emerus\W+)?(?:(?:ok|okay|cool|great|nice|perfect|alright|awesome|no|nah|got it)\W+)*(?:thanks|thank you|thx|ty)(?:\s+(?:a lot|so much|bro|man|emerus|dude))*\W*", re.I)


def _load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        log.warning("Couldn't read %s: %s", path.name, e)
        return {}


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9' ]+", " ", text.lower())).strip()


class PhraseModel:
    """TF-IDF word and letter features with softmax regression, in plain numpy.

    Weight decay and a "none" class with unrelated sentences keep it from
    memorising the examples or forcing every sentence into some action.
    """

    def __init__(self, examples: dict[str, list[str]], epochs: int = 300, lr: float = 8.0, decay: float = 1e-4):
        self.labels = sorted(examples)
        texts = [(_clean(t), i) for i, lb in enumerate(self.labels) for t in examples[lb]]
        feats = [self._features(t) for t, _ in texts]
        df: dict[str, int] = {}
        for f in feats:
            for k in f:
                df[k] = df.get(k, 0) + 1
        self.vocab = {k: i for i, k in enumerate(sorted(df))}
        self.idf = np.array([np.log((1 + len(feats)) / (1 + df[k])) + 1 for k in sorted(df)])
        x = np.stack([self._vector(f) for f in feats])
        y = np.eye(len(self.labels))[[i for _, i in texts]]
        weight = 1.0 / y.sum(0)[y.argmax(1)]  # every action counts the same, however many examples it has
        weight /= weight.sum()
        self.w = np.zeros((x.shape[1], len(self.labels)))
        self.b = np.zeros(len(self.labels))
        for _ in range(epochs):
            g = (self._softmax(x @ self.w + self.b) - y) * weight[:, None]
            self.w -= lr * (x.T @ g + decay * self.w)
            self.b -= lr * g.sum(0)

    @staticmethod
    def _features(text: str) -> dict[str, float]:
        words = text.split()
        out: dict[str, float] = {}
        for w in words:
            out["w:" + w] = out.get("w:" + w, 0) + 1.0
            p = f"<{w}>"
            for n in (3, 4):
                for i in range(len(p) - n + 1):
                    out["c:" + p[i:i + n]] = out.get("c:" + p[i:i + n], 0) + 0.3
        for a, b in zip(["^"] + words, words + ["$"]):
            out[f"b:{a} {b}"] = out.get(f"b:{a} {b}", 0) + 0.8
        return out

    def _vector(self, feats: dict[str, float]) -> np.ndarray:
        v = np.zeros(len(self.vocab))
        for k, n in feats.items():
            i = self.vocab.get(k)
            if i is not None:
                v[i] = n * self.idf[i]
        norm = np.linalg.norm(v)
        return v / norm if norm else v

    @staticmethod
    def _softmax(z: np.ndarray) -> np.ndarray:
        e = np.exp(z - z.max(-1, keepdims=True))
        return e / e.sum(-1, keepdims=True)

    def guess(self, text: str) -> tuple[str, float]:
        feats = self._features(_clean(text))
        words = _clean(text).split()
        known = [w for w in words if "w:" + w in self.vocab]
        if not known:
            return "none", 1.0
        p = self._softmax(self._vector(feats) @ self.w + self.b)
        i = int(p.argmax())
        # Words it has never seen mean the sentence may be about something else.
        return self.labels[i], float(p[i]) * (0.5 + 0.5 * len(known) / len(words))


def intent_for(label: str) -> Intent:
    action, _, arg = label.partition(":")
    return Intent(action, {"direction": arg} if arg else {})


class Understanding:
    def __init__(self, phrases: Path = PHRASES_FILE, user_file: Optional[Path] = None,
                 mine: Optional[MyPhrases] = None):
        self.base = _load(phrases)
        self.user_file = user_file
        self.mine = mine or MyPhrases()
        self.installed: Callable[[str], bool] = lambda _n: False  # is this one of your approved apps?
        self.locked_in: Callable[[], bool] = lambda: False  # set by the engine: then "unlock" is expected
        self.recording: Callable[[], bool] = lambda: False  # set by the engine: then "cut" and "stop" are about that
        self.recorded: Callable[[], Collection[str]] = tuple  # the same: then "mic off" may be about the recording
        self.on_checklist: Callable[..., bool] = lambda _n, surely=False: False  # the same: is this one of your daily tasks?
        self.artists = Artists()
        self._apps: set[str] = set(COMMON)
        self._sounds: list[tuple[str, Optional[tuple], str]] = []
        self._user: dict = {}
        self._user_mtime: Optional[float] = None
        self.model = PhraseModel(self.base.get("examples") or {"none": ["hello"], "help": ["help"]})
        self._compile()

    # ------------------------------------------------------ your own phrases
    def _refresh(self) -> None:
        if self.user_file is None:
            return
        try:
            mtime = self.user_file.stat().st_mtime
        except OSError:
            mtime = None
        if mtime != self._user_mtime:
            self._user_mtime = mtime
            self._user = _load(self.user_file) if mtime is not None else {}
            mine = self._user.get("artists")
            self.artists.extra = [str(a) for a in mine] if isinstance(mine, list) else []
            self._compile()

    def _compile(self) -> None:
        def table(key: str) -> dict[str, str]:
            out: dict[str, str] = {}
            for src in (self.base, self._user):
                entries = src.get(key)
                for right, wrongs in (entries.items() if isinstance(entries, dict) else ()):
                    for w in wrongs if isinstance(wrongs, list) else [wrongs]:
                        if _clean(str(w)):
                            out[_clean(str(w))] = str(right)
            return out

        self._heard = table("heard_as")
        self._heard_apps = {**self._heard, **table("heard_as_app_name")}
        alts = "|".join(re.escape(w).replace(r"\ ", r"[\s,.]+") for w in sorted(self._heard, key=len, reverse=True))
        self._heard_re = re.compile(rf"\b(?:{alts})\b", re.I) if alts else None
        app_alts = "|".join(re.escape(w).replace(r"\ ", r"[\s,.]+") for w in sorted(self._heard_apps, key=len, reverse=True))
        # A name position: right after "open", or after "on/from/in" at the end of a music request.
        self._app_re = re.compile(
            rf"^(?P<a>(?:open(?:\s+up)?|close|quit|exit|kill|shut down|launch|lunch|start|fire up|pull up|bring up)\s+)(?P<x>{app_alts})"
            rf"(?=$|[\s,.]+(?:and|then|to|app|play|put)\b|[.!?]*$)", re.I) if app_alts else None
        self._on_re = re.compile(
            rf"(?P<a>\b(?:play|put on|put|listen to|throw on)\b.+\s(?:on|from|in|with)\s+)(?P<x>{app_alts})(?=[.!?\s]*$)",
            re.I) if app_alts else None
        self._commands = []
        for c in self._user.get("commands") or []:
            if isinstance(c, dict) and c.get("do"):
                says = c.get("say") or []
                for s in says if isinstance(says, list) else [says]:
                    if _clean(str(s)):
                        self._commands.append((_clean(str(s)), str(c["do"])))

    def own_command(self, text: str) -> Optional[str]:
        """The request one of your own phrases stands for, if this is one."""
        self._refresh()
        usual = self.mine.expand(text)
        if usual is not None:
            return usual
        t = _clean(rules.normalize(text))
        best = max(((difflib.SequenceMatcher(None, t, s).ratio(), do) for s, do in self._commands), default=(0, ""))
        return best[1] if best[0] >= 0.88 else None

    # ---------------------------------------------------------- mishearings
    def prompt(self, names: Iterable[str] = ()) -> str:
        """Words for the speech model to expect. Kept short: whisper only reads the end of a long prompt."""
        self._refresh()
        base = str(self.base.get("prompt") or "")
        if self.locked_in():  # the last words count most, and "unlock" alone is hard to hear
            base += " Unlock."
        room = MAX_PROMPT_CHARS - len(base)
        extra, seen = [], set()
        artists = [str(a) for src in (self._user, self.base) for a in (src.get("artists") or [])]
        for n in [*self.mine.names(), *names, *artists]:
            n = str(n).strip()
            if n and n.lower() not in seen and n.lower() not in base.lower() and len(n) + 2 <= room:
                seen.add(n.lower())
                extra.append(n)
                room -= len(n) + 2
        return (", ".join(extra) + ". " if extra else "") + base

    def music_request(self, query: str, more: Iterable[str] = ()) -> tuple[str, str]:
        """(what to search for, the artist it should be by or "") for "play ..."."""
        self._refresh()
        return self.artists.request(query, more)

    def fix_transcript(self, text: str, app_names: Iterable[str] = ()) -> str:
        self._refresh()
        t = re.sub(r"\b(\d{1,2})[.](\d{2})\s*([ap])\.?\s*m\b", r"\1:\2 \3m", spoken_times(text), flags=re.I)
        t = re.sub(r"\b(\d{1,2})[- ]([0-5]\d)(?= ?[ap]\.?m\b)", r"\1:\2", t, flags=re.I)
        t = re.sub(r"\b(at|for|by)\s+(\d{1,2})[.](\d{2})\b(?!\s*%)", r"\1 \2:\3", t, flags=re.I)
        lead = rules.WAKE_PREFIX.match(t)
        cut = lead.end() if lead else 0
        if cut:  # "Yo" is often written as "you", and "you" right after "Hey Emerus" is nobody else
            t = t[:cut] + _YO.sub("", t[cut:])
            t = t[:cut] + _TO_EMERUS.sub("pause", t[cut:])
        t = t[:cut] + mend.steady(t[cut:])
        yours = _YOURS.search(t) is not None
        for rx, right in _SLIPS if yours else _SLIPS + _NAME_SLIPS:
            t = t[:cut] + rx.sub(right, t[cut:])
        if self.locked_in():
            t = t[:cut] + _END_LOCK_IN.sub("end ", t[cut:])
            if m := _UNLOCK.fullmatch(t[cut:].strip()):
                t = t[:cut] + "unlock" + m["end"]

        def swap(m: re.Match) -> str:
            return self._heard_apps[_clean(m.group(0))].capitalize()

        if self._heard_re is not None:
            t = self._heard_re.sub(swap, t)
        lead = rules.WAKE_PREFIX.match(t)
        head, body = (t[:lead.end()], t[lead.end():]) if lead else ("", t)
        if (task := checklist.misheard(body)) and self.on_checklist(task, surely=True):
            return f"{head}uncheck {task}"
        loose = rules.loosen(body)
        if loose and body.lower().find(loose.lower()) > 0:  # "can you open sport event"
            cut = body.lower().find(loose.lower())
            head, body = head + body[:cut], body[cut:]
        names = {a.lower() for a in app_names}
        self._apps = {_clean(n) for a in [*app_names, *COMMON] for n in (a, a.split()[-1])}
        m = re.fullmatch(r"(?:clothes|clothe|closed|clause) (?P<x>.+?)[.!? ]*", body, re.I)
        if m and self.is_app(m["x"]):
            body = f"close {m['x']}"
        for rx in (self._app_re, self._on_re):
            if rx is not None:
                m = rx.search(body)
                if m and _clean(m.group("x")) not in names:  # an app really called that wins
                    right = self._heard_apps[_clean(m.group("x"))].capitalize()
                    body = body[:m.start("x")] + right + body[m.end("x"):]
        m = re.fullmatch(r"(?P<v>on|off) (?P<x>[^.!?]+)[.!? ]*", body, re.I)
        n = re.fullmatch(r"(?:(?:wait|which|with|witch|switched|switch|swift|stitch)(?: for)? (?:to|2|two|the)|(?P<c>close|quit|exit) to|(?P<q>quick|quiet|quite)) (?:the )?(?P<x>[^.!?]+)[.!? ]*", body, re.I)
        if n and self.is_app(n["x"]):  # "wait for 2 Chrome", "quick Spotify"
            body = f"{'quit' if n['q'] else 'close' if n['c'] else 'switch to'} {n['x']}"
        if m and self.is_app(m["x"]):  # "off Chrome"
            body = f"{'open' if m['v'].lower() == 'on' else 'close'} {m['x']}"
        return head + mend.meant(body, self.plan)

    @staticmethod
    def fix_app_name(name: str, known: Iterable[str]) -> str:
        """The known app this name almost certainly means, or the name unchanged."""
        known = list(known)
        low = _clean(name)
        if not low or any(_clean(k) == low for k in known):
            return name
        scored = sorted(((difflib.SequenceMatcher(None, low.replace(" ", ""), _clean(k).replace(" ", "")).ratio(), k)
                         for k in known), reverse=True)
        if scored and scored[0][0] >= 0.78 and (len(scored) == 1 or scored[0][0] - scored[1][0] > 0.08):
            return scored[0][1]
        return name

    # ---------------------------------------------------- several steps at once
    _JOIN = re.compile(r"(?:\s*[,.;!?]+\s+|\s+)(?P<word>and then|and also|after that|then|and|also)\s+|\s*[,.;!?]+\s+", re.I)

    def plan(self, text: str) -> list[Intent]:
        """The actions in this sentence, or [] if any part isn't a known command."""
        if _THANKS.fullmatch(text.strip()):
            return [Intent("dismiss")]
        t = rules.normalize(text)
        task = self._checklist(t)
        if task is not None:
            return [task]
        usual = slang.usual(t, self.is_app, self._is_artist)
        if usual and _THANKS.fullmatch(usual):
            return [Intent("dismiss")]
        if usual and (steps := self._plan(usual)):
            return steps
        if steps := self._plan(t):
            return steps
        m = re.fullmatch(r"check (?P<task>.+)", rules.loosen(t), re.I)
        if m and self.on_checklist(m["task"], surely=True):  # last, so "check my email" is still about your email
            return [Intent("checklist_mark", {"target": m["task"]})]
        task = checklist.match(rules.loosen(t))  # nothing else, so it's about a task you don't have
        return [task] if task is not None else []

    def _checklist(self, t: str) -> Optional[Intent]:
        hit = checklist.match(rules.loosen(t))
        return hit if hit is not None and (hit.args.get("sure") or self.on_checklist(hit.args["target"])) else None

    def _plan(self, t: str) -> list[Intent]:
        if (hit := capture.match(t, self.recording(), self.recorded())) is not None:  # "stop and save the recording" is one thing
            return [hit]
        if (hit := rules.asked_about(t)) is not None:
            return [hit]
        if dogs.said(t):
            return [Intent("dogs")]
        if dogs.teach(t):
            return [Intent("teach_dogs")]
        if steps := compose.plan(rules.loosen(t) if not re.match(r"(?:send|write|e-?mail|text|message)\b", t, re.I) else t, self.installed):
            return steps
        t = re.sub(r"^((?:open|launch|start)(?:\s+up)?\s+spotify)\s+(?=(?:play|put on|search)\b)", r"\1 and ", t, flags=re.I)
        steps = self._split(t, MAX_STEPS)
        return self._merge(steps) if steps else []

    def _match(self, text: str) -> Optional[Intent]:
        """rules.match(), for the many other ways to say the same thing too."""
        if (task := self._checklist(rules.normalize(text))) is not None:
            return task
        hit = self._by_wording(text)
        if hit is None or hit.action in ("open_app", "close_app") and not self.is_app(hit.args.get("name", "")) \
                or hit.action == "create_reminder" and "when_text" not in hit.args:
            words = wordings.by_name(rules.normalize(self.mine.expand(text) or text))  # "get me that dictation pad"
            hit = (rules.match(words) if words else None) or hit
        return hit

    def _by_wording(self, text: str) -> Optional[Intent]:
        t = rules.normalize(self.mine.expand(text) or text)
        if (hit := rules.match_move(t)) is not None:
            return hit
        for said in dict.fromkeys((t, rules.loosen(t))):
            if (hit := capture.match(said, self.recording(), self.recorded()) or tidy.match(said) or commands.match(said, self.is_app)) is not None:
                return hit
        t = wordings.durations(t)
        for said in dict.fromkeys((t, rules.loosen(t))):
            words = wordings.reword(said, self.is_app, self._is_artist)
            hit = rules.match(words) if words else None
            if hit is not None:
                return hit
        return rules.match(t)

    def is_app(self, name: str) -> bool:
        return _clean(name) in self._apps

    def _is_artist(self, name: str) -> bool:
        return self.artists.exactly(name)

    def _split(self, t: str, budget: int) -> list[Intent]:
        whole = self._match(t)
        if budget > 1:
            for m in self._JOIN.finditer(t):
                left_text, right_text = t[:m.start()], t[m.end():]
                left = self._match(left_text)
                if left is None or not right_text.strip():
                    continue
                if left.action in FREE_TEXT:
                    # "alarm for 7 am and play music" splits; "remind me to buy milk and play chess" doesn't.
                    spans = list(WHEN_RE.finditer(left_text))
                    bare_alarm = left.args.get("text") in ("Alarm", "Alarm: timer") and "when_text" in left.args
                    ends_with_time = bare_alarm or bool(spans) and spans[-1].end() >= len(left_text.rstrip(" .")) - 1
                    if not (ends_with_time or (m.group("word") or "").lower() in ("and then", "after that")):
                        continue
                right = self._split(rules.normalize(right_text), budget - 1)
                if not right:
                    continue
                if left.action == "screen_type" and right[0].action not in ("screen_click", "screen_key", "screen_type"):
                    continue  # "type I'll open the door and play music"
                if left.action == "music_play" and not self._clearly_separate(right[0], right_text):
                    continue
                return [left] + right
        return [whole] if whole is not None else []

    @staticmethod
    def _clearly_separate(nxt: Intent, words: str) -> bool:
        """After "play X and ...", is the rest a new command rather than part of the title?"""
        if len(words.split()) < 2 or nxt.action in ("music_play", "music_next", "music_stop", "music_pause", "music_resume"):
            return False
        if nxt.action == "close_app":  # "play X and close Chrome", but not "... and close your eyes"
            return all(n.lower() in COMMON for n in nxt.args.get("name", "").split(", "))
        return nxt.action != "open_app" or nxt.args.get("name", "").lower() == "spotify"

    @staticmethod
    def _merge(steps: list[Intent]) -> list[Intent]:
        """"Open Spotify" + "play Starboy" is one thing: play Starboy on Spotify."""
        out: list[Intent] = []
        for s in steps:
            prev = out[-1] if out else None
            if prev is not None and prev.action == "open_app" and prev.args.get("name", "").lower() == "spotify" \
                    and s.action in ("music_play", "find_files"):
                if s.args.get("playlist"):
                    out[-1] = s
                    continue
                query = re.sub(r"^for\s+", "", s.args.get("query", "music"), flags=re.I)
                out[-1] = Intent("music_play", {"query": query, "service": "spotify"})
                if query == "music":  # searching for a song brings Spotify's window up by itself
                    out[-1].args["show"] = True
            else:
                out.append(s)
        return out

    # ------------------------------------------------------------ looser wording
    _VERB = re.compile(r"\b(?:play|put on|open|launch|remind me|wake me|set (?:an?|my) (?:alarm|reminder|timer))\b.*", re.I)
    _NOT_A_REQUEST = re.compile(r"\b(?:don'?t|do not|didn'?t|never|not|who|why|how|when|what|which|did|does|was|were|he|she|they)\b", re.I)

    def tail_command(self, text: str, app_names: Iterable[str] = ("Spotify",)) -> list[Intent]:
        """"I'm so bored, play some Drake": the command after a short lead-in."""
        t = rules.normalize(text)
        m = self._VERB.search(t)
        if not m or m.start() == 0:
            return []
        lead = t[:m.start()].split()
        if len(lead) > 7 or self._NOT_A_REQUEST.search(" ".join(lead)) or \
                re.sub(r"\W", "", lead[-1].lower()) in {"to", "a", "an", "the", "can", "can't", "will", "good", "of", "in", "is", "my", "i"}:
            return []
        steps = self.plan(m.group(0))
        if steps and steps[0].action == "open_app" and steps[0].args.get("name", "").lower() not in {n.lower() for n in app_names}:
            return []  # "is the shop open on Sunday"
        if steps and steps[0].args.get("query", "").lower() in {"another one", "another", "another song", "something else"}:
            return [Intent("music_next")]
        return steps

    def better_than_open(self, steps: list[Intent], text: str, app_names: Iterable[str]) -> Optional[tuple[str, float]]:
        """"Start focusing" looks like opening an app called "focusing". If no such app is known
        and the example phrases point somewhere else, trust them instead."""
        if len(steps) != 1 or steps[0].action != "open_app":
            return None
        known = {n.lower() for n in app_names}
        if self.is_app(steps[0].args.get("name", "")):
            return None
        if self.fix_app_name(steps[0].args.get("name", ""), known).lower() in known:
            return None
        label, p = self.guess(text)
        return (label, p) if label and p >= ASK_AT else None

    def sounds_like(self, text: str) -> Optional[str]:
        """The command this rhymes with: "quick lock in mode" -> "quit lock in mode". Only for words said to
        Emerus that mean nothing else, and only commands that carry no words of your own."""
        return self._alike(text, ALIKE_AT)

    def might_mean(self, text: str, sure: bool = False) -> Optional[str]:
        """The command to ask about when this means nothing: "walk in" -> "lock in". A vague sound-alike never
        deletes or closes anything. `sure` is for words that may not have been said to Emerus."""
        t = rules.loosen(rules.normalize(text))
        if sure and _EVERYDAY.fullmatch(t):
            return None
        meant = next((say(m) for rx, say in _UNSURE if (m := rx.fullmatch(t))), None)
        if meant is None:
            meant = self._other_verb(t)
        if meant is None and not sure:
            meant = self._one_word_off(t)
        if meant is None:
            meant = self._alike(text, ALIKE_AT if sure else NEARLY_AT)
            if meant and self.plan(meant)[0].action in _NOT_A_GUESS:
                return None
        return meant if len(self.plan(meant or "")) == 1 else None

    def _one_word_off(self, t: str) -> Optional[str]:
        """The one command that has all of these words but one, if that one sounds a bit like it: "stop focus mood"."""
        if not wordings.said_to_emerus(t):  # "turn off the fan"
            return None
        self.get_ready()
        heard, found = _clean(t).split(), {}
        for _, act, phrase in self._sounds:
            words = _clean(phrase).split()
            if act is None or len(words) != len(heard) or len(words) < 3 or act[0] in _NOT_A_GUESS:
                continue
            off = [(a, b) for a, b in zip(heard, words) if a != b]
            if len(off) == 1 and difflib.SequenceMatcher(None, *(sound(key(w)) for w in off[0]), autojunk=False).ratio() >= WORD_AT:
                found.setdefault(act, phrase)
        return next(iter(found.values())) if len(found) == 1 else None

    def _other_verb(self, t: str) -> Optional[str]:
        """The same words after a verb that sounds alike, if that's a command about something Emerus knows."""
        first, _, rest = t.partition(" ")
        if not rest or len(rest.split()) > 8 or first.lower() in _VERBS:
            return None
        found = []
        for verb in _VERBS:
            like = max(difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()
                       for a, b in ((first.lower(), verb), (sound(key(first)), sound(key(verb)))))
            hit = rules.match(f"{verb} {rest}") if like >= VERB_APP_AT else None
            if hit is None:
                continue
            a, args = hit.action, hit.args
            known = (self.is_app(args.get("name", "")) if a in ("open_app", "close_app") else
                     re.search(r"\b(?:reminders?|deadlines?)\b", rest, re.I) if a in ("delete_reminder", "delete_deadline") else
                     a not in ("find_files", "followup_cancel", "followup_move", "chat", "music_play"))
            if known and (like >= VERB_AT or a in ("open_app", "close_app")):
                found.append((like, f"{verb} {rest}"))
        return max(found)[1] if found else None

    def get_ready(self) -> None:
        """How every command sounds, worked out once. Done when Emerus starts, or the first misheard request waits for it."""
        if self._sounds:
            return
        sounds: list = []
        says = [(p, label) for label, ps in (self.base.get("examples") or {}).items() for p in ps]
        says += [(p, c.key) for c in COMMANDS if c.more != "rest" for p in (c.do, f"{c.do} please")]
        says += [(p, "") for p in SOUND_TOO]
        for phrase, label in says:
            steps = [] if label == "none" else self.plan(phrase)
            if label == "none" or len(steps) == 1:
                act = (steps[0].action, tuple(sorted(steps[0].args.items()))) if steps else None
                sounds.append((sound(key(phrase)), act, phrase))
        self._sounds = sounds  # all at once: another thread may be looking

    def _alike(self, text: str, at: float) -> Optional[str]:
        t = rules.loosen(rules.normalize(text))
        heard = sound(key(t))
        if len(heard) < 5 or len(t.split()) > 7 or not wordings.said_to_emerus(t):  # "turn off the fan"
            return None
        self.get_ready()
        best: dict = {}
        for said, act, phrase in self._sounds:
            if abs(len(said) - len(heard)) <= 3:
                r = difflib.SequenceMatcher(None, heard, said, autojunk=False).ratio()
                if r > best.get(act, (0.0, ""))[0]:
                    best[act] = (r, phrase)
        order = sorted(((r, p, act) for act, (r, p) in best.items()), key=lambda x: -x[0])
        if not order or order[0][0] < at or order[0][2] is None or len(order) > 1 and order[0][0] - order[1][0] < 0.04:
            return None
        return order[0][1]

    def guess(self, text: str) -> tuple[Optional[str], float]:
        t = rules.loosen(rules.normalize(text))
        if len(t.split()) > 14:
            return None, 0.0
        label, p = self.model.guess(t)
        return (None, p) if label == "none" else (label, p)
