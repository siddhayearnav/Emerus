"""The many ways to ask for a picture or a video of the screen.

    "ss this", "snip that", "flick my screen"     ->  screenshot
    "roll the tape", "screen rec", "film this"    ->  record_start
    "cut", "that's a wrap", "kill the recording"  ->  record_stop
    "pull up the recording"                       ->  record_show
    "record my screen with my mic"                ->  record_start, sound "+mic"
    "turn off the laptop sound"                   ->  record_sound "-laptop", while recording

Only whole sentences count, so "he recorded a song" or "cut the cake" isn't one. Words that stop
anything ("stop", "cut", "that's a wrap") count only while the screen is being recorded.
"""

from __future__ import annotations

import re
from typing import Collection, Optional

from emerus.assistant.actions import Intent

_THIS = r"(?:this|that|it|dis|dat|everything|(?:(?:the|my|this|that) )?(?:whole |entire |full |current )?(?:screen|page|window|display|desktop|laptop|monitor|tab|chat|convo|conversation))"
_ASK = r"(?:(?:take|get|grab|make|do|snap|save|give|hit|send|catch|need|want|i (?:need|want|got to|need to get))(?: me)?(?: with)? )?"
_ONE = r"(?:(?:a|an|the|another|one more|one|some) )?(?:(?:quick|new|full|little|whole|lil) )*"
_SS = r"(?:s\.? ?s\.?|screen ?-?(?:shot|shots|grab|grabs|cap|caps|capture|snap|snip|pic|picture)|screenshots?|screen(?:ie|y)|snapshot|snippy)"
_NOW = r"(?: (?:now|quick|quickly|rq|real quick|right quick|right now|rn|asap|fast|for me|bro|please))*"

_SCREENSHOT = [
    rf"{_ASK}{_ONE}{_SS}(?: (?:of |on )?{_THIS})?",
    rf"(?:snip|snap|capture|clip|cap|flick|shoot|grab|copy|freeze|print|get) (?:the |my |this )?(?:whole |entire |full )?screen",
    rf"(?:snip|snap|capture|clip|cap|flick) {_THIS}",
    rf"{_ASK}{_ONE}(?:pic|picture|photo|image|shot|flick|snap|snip|cap|clip|still) of (?!it\b){_THIS}",
    r"(?:prt|print|prnt) ?(?:sc|scr|scrn|screen)|freeze ?frame",
]

_REC = r"(?:(?:the|a|an|my|this|that|another|new|quick|screen|video) ?)*(?:screen ?)?(?:recording|recorder|record|rec|screen ?cast|capture recording)"
_WHAT = rf"(?:{_THIS}|(?:the |my )?(?:screen|laptop|pc|computer)|what(?:'s| is) (?:on|happening on) (?:the|my) screen|what i'?m doing|what i am doing|(?:a |the |another )?(?:video|clip|vid|demo)(?: of {_THIS})?)"
_START = [
    rf"(?:record|rec|film|videotape|video|screen ?-?(?:record|rec|cast|capture video)(?: of)?) {_WHAT}",
    r"screen ?-?(?:record|rec|recording|cast)(?: on)?|(?:record|rec)(?: now)?",
    rf"(?:start|begin|hit|do|run|make|take|get|grab|turn on|switch on|fire up|kick off|launch|open|press|i (?:want|need)|give me|let'?s (?:start|get|do|make)|start up|get going)(?: on| with)? {_REC}(?: (?:of |on )?{_WHAT})?(?: on)?",
    rf"(?:start|begin|get|let'?s start|let'?s get|keep) (?:recording|filming|rolling|taping|screen ?-?recording|capturing)(?: {_WHAT})?",
    rf"(?:take|get|make|shoot|grab|capture|start|do)(?: me)? (?:a |another |the )?(?:quick |new |short )?(?:screen )?(?:video|vid|footage)(?: (?:of|on) {_WHAT})?",
    rf"(?:turn|switch|put) {_REC} on",
    rf"(?:get|catch|capture|put) {_THIS} on (?:video|tape|camera|film|recording)",
    r"(?:roll|start|run) (?:the |that )?(?:tape|tapes|camera|cameras|footage|film|clip)|(?:we(?:'re| are) )?rolling|roll it|(?:lights?,? )?camera,? action|recording on",
]
_STOP = [
    rf"(?:stop|end|finish|quit|kill|cut|cancel|close|exit|turn off|switch off|shut off|wrap|wrap up|finish up|save|stop and save|end and save|dead|halt|pause) {_REC}(?: (?:of |on )?{_WHAT})?(?: off)?",
    rf"(?:stop|end|finish|quit|done|i'?m done|i am done|we'?re done|cut|cease)(?: with)?(?: the)? (?:recording|filming|rolling|taping|screen ?-?recording|capturing|record|rec)(?: {_WHAT})?",
    rf"(?:turn|switch|shut|cut) {_REC} off",
    rf"(?:stop|end|cut|kill) (?:the |that )?(?:tape|camera|cameras|footage|video|vid|screen ?-?(?:record|rec|cast))|recording off|don'?t record(?: (?:anymore|any more|this|it))?",
]
_STOP_WHILE = [  # these mean a hundred other things when nothing is being recorded
    r"(?:and |okay |ok |alright |aight )?(?:stop|cut|cut it|cut it (?:off|out|there)|stop it|stop that|stop now|stop there|end it|kill it|end that|wrap it(?: up)?|wrap|wrap up|(?:and )?(?:that'?s|that is|it'?s) a wrap|i'?m done|done|we'?re done|"
    r"all done|finish|finished|save it|save that|got it|that'?s (?:enough|good)|good enough|you can stop(?: now)?|and scene|scene)",
]
_SHOW = [
    r"(?:show|open|play|find|pull up|bring up|see|watch|get|view|where(?:'s| is| are)|let me (?:see|watch)|go to|run back|check)(?: me)?(?: back)?(?: up)? (?:the |my |that |this )?(?:last |latest |newest |recent |new |screen )*(?:recordings?|screen ?casts?|screen ?recs?)(?: (?:back|folder|video|i (?:just )?made))?",
]


# ---- the sound of a recording
_MIC = r"(?:(?:the |my |a )?(?:mic|mike|mick|microphone)(?: (?:sound|audio))?|my (?:own )?voice|voice ?over|me talking)"
_LAPTOP = (r"(?:(?:the |my |its )?(?:(?:laptop|computer|system|pc|desktop|device|internal|game|speaker|screen|app)(?:'s)? )(?:sounds?|audio)|"
           r"(?:the )?(?:sounds?|audio))")
_BOTH = r"(?:both(?: (?:the )?(?:sounds?|audios?|of them))?|all (?:the )?(?:sounds?|audio))"
_SOUND = rf"(?:{_BOTH}|{_MIC}|{_LAPTOP})"
_SOUNDS = rf"{_SOUND}(?:(?: and| plus|,)(?: with)? {_SOUND})?"
_WITH = re.compile(rf"(?P<rest>.+?),? (?:with|plus|including|and|w)(?: the)? (?P<on>{_SOUNDS})(?: (?:on|too|as well|included))?{_NOW}", re.I)
_WITHOUT = re.compile(rf"(?P<rest>.+?),? (?:(?:without|with no|no|minus)(?: any)? (?P<off>{_SOUNDS})|with (?P<off2>{_SOUNDS}) off|on mute|muted|silently|in silence){_NOW}", re.I)
_IN_IT = r"(?: (?:in|on|to|from|of|for) (?:the |this |my )?(?:recording|video|clip|rec))"
_ADD = re.compile(rf"(?:(?:turn|switch|put) on (?P<a>{_SOUNDS})|(?:turn|switch|put) (?P<b>{_SOUNDS}) (?:back )?on|(?P<c>{_SOUNDS}) (?:back )?on|"
                  rf"(?:unmute|add|include|(?:start )?record(?:ing)?(?! my (?:own )?voice$)|enable|bring back|i want) (?P<d>{_SOUNDS})(?: (?:too|as well|back))?){_IN_IT}?{_NOW}", re.I)
_DROP = re.compile(rf"(?:(?:turn|switch|cut|shut) off (?P<a>{_SOUNDS})|(?:turn|switch|shut|cut) (?P<b>{_SOUNDS}) off|(?P<c>{_SOUNDS}) off|no (?:more )?(?P<e>{_SOUNDS})|"
                   rf"(?:mute|remove|disable|kill|cut|drop|leave out|take out|stop recording|don'?t record) (?P<d>{_SOUNDS})){_IN_IT}?{_NOW}", re.I)


_PLAIN = re.compile(r"(?:the )?(?:sounds?|audio)", re.I)


def _which(said: str) -> list[str]:
    if re.search(_BOTH, said, re.I):
        return ["laptop", "mic"]
    mic = re.search(_MIC, said, re.I)
    other = re.sub(_MIC, "", said, flags=re.I)
    return ["laptop"] * bool(re.search(r"sound|audio", other, re.I)) + ["mic"] * bool(mic)


def _change(sign: str, said: str) -> str:
    return ",".join(sign + name for name in _which(said))


def _sound(t: str, recorded: Collection[str]) -> Optional[Intent]:
    """During a recording: which sound to record. "Mic off" still tells Emerus to stop listening, and
    "sound off" still turns the volume down, unless that is what's being recorded."""
    says_so = re.search(r"\b(?:recording|video|clip|rec|record)\b", t, re.I)
    for rx, sign in ((_ADD, "+"), (_DROP, "-")):
        if m := rx.fullmatch(t):
            said = next(filter(None, m.groups()))
            sure = says_so or not _PLAIN.fullmatch(said) and (sign == "+" or set(_which(said)) <= set(recorded))
            return Intent("record_sound", {"sound": _change(sign, said)}) if sure else None
    return None


def _any(parts: list[str]) -> re.Pattern:
    return re.compile(rf"(?:{'|'.join(parts)}){_NOW}", re.I)


_LEAD = re.compile(r"^(?:i (?:just )?(?:need|want|have|got) to|i'?d like to|let'?s|let me|go ahead and|just)\s+", re.I)
_SCREENSHOT_RX, _START_RX, _STOP_RX, _STOP_WHILE_RX, _SHOW_RX = map(_any, (_SCREENSHOT, _START, _STOP, _STOP_WHILE, _SHOW))


def match(text: str, recording: bool = False, recorded: Collection[str] = ()) -> Optional[Intent]:
    """What to do with the screen, or None if this isn't about that. `recording`: is it being recorded right now?
    `recorded`: with "laptop" sound, "mic" sound, both or neither?"""
    t = re.sub(r"\s+", " ", text.replace("’", "'")).strip(" .!?,")
    t = _LEAD.sub("", t)
    if recording and _STOP_WHILE_RX.fullmatch(t):
        return Intent("record_stop")
    if recording and (hit := _sound(t, recorded)):
        return hit
    if (m := _WITHOUT.fullmatch(t)) and _START_RX.fullmatch(m["rest"]):
        off = m["off"] or m["off2"] or "both"
        return Intent("record_start", {"sound": _change("-", "both" if _PLAIN.fullmatch(off) else off)})
    if (m := _WITH.fullmatch(t)) and _START_RX.fullmatch(m["rest"]):
        return Intent("record_start", {"sound": _change("+", m["on"])})
    for rx, action in ((_SHOW_RX, "record_show"), (_STOP_RX, "record_stop"), (_START_RX, "record_start"), (_SCREENSHOT_RX, "screenshot")):
        if rx.fullmatch(t):
            return Intent(action)
    return None


def names_the_screen(text: str) -> bool:
    """"Record my screen" is for Emerus. "Record this" may be said to a friend holding a phone."""
    return re.search(r"\b(?:screen|recording|laptop|desktop|window|rec)\b", text, re.I) is not None
