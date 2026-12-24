"""Casual ways to ask, turned into the wording the other rules know.

    "yo hit up maya on whatsapp"  ->  "send a message to maya on whatsapp"
    "lemme get chrome open"       ->  "open chrome"
    "search up how to tie a tie"  ->  "google how to tie a tie"

Like wordings.py this only rewords, so it can't add an ability. What people say to each other
as easily ("hit up the gym", "bet") counts only after "Hey Emerus": see to_someone_else().
"""

from __future__ import annotations

import re
from typing import Callable, Optional

from emerus.assistant.timeparse import WHEN_RE

_NEVER = lambda _n: False  # noqa: E731
_MAIL = r"(?:e[ -]?mail|mail|gmail)"
_APP = r"(?:whats ?app|instagram|insta|telegram|discord|snap ?chat|snap|messenger|facebook)"
# A person or a group: not "the gym", "me", "less".
_WHO = (r"(?!(?:the|a|an|this|that|these|those|it|me|us|you|him|her|them|some|any|all|less|more|back|from|with|when|later|on|up|out|off|in|at|for|about|and|to)\b)"
        r"(?:my )?[\w'.&-]+(?: (?!(?:on|in|over|via|through|that|saying|and|with|by|up|a|an)\b)[\w'.&-]+){0,3}")
# "the physics squad group", "the gc called physics squad"
_GROUP = r"(?:group ?chat|group|g\.?c\.?)"
_IN_GROUP = rf"(?:(?:the|my|our) (?:[\w'.&-]+ ){{1,5}}?{_GROUP}|(?:the |my |our )?{_GROUP} (?:called |named )?(?!(?:on|in|over|via|that|saying)\b)[\w'.&-]+(?: (?!(?:on|in|over|via|that|saying)\b)[\w'.&-]+){{0,4}})(?!\w)"
_WHO = rf"(?:{_IN_GROUP}|{_WHO})"
_THAT = r"(?:[\s,]+(?:that|saying|saying that))?[\s,]+"
_WHEN = rf"(?:{WHEN_RE.pattern})"
_DAY = r"(?:(?:on |by |this |next |for )*(?:mon|tues|wednes|thurs|fri|satur|sun)day|today|tomorrow)"
_EXAM = r"(?:exam|test|quiz|viva|midterm|final|finals|paper|assignment|project|presentation|submission|homework|lab)"
_EVENT = r"(?:meeting|appointment|call|interview|class|lecture|party|dinner|lunch|event|practice|match)"
_INFO = r"(?:(?:saved|usual|own) )?(?:info|information|details|deets|stuff|data)"
_WANT = r"(?:(?:let me|let'?s|help me(?: to)?|i (?:just )?(?:need|have|want|got) to|i need you to) )?"
_FORM = r"(?:this|that|it|the|all(?: of)? (?:this|that|it)|everything|every ?thing here|this (?:whole )?(?:thing|one|bad boy|sucker|joint|page|sheet)|(?:this|that|the|my)(?: \w+)? (?:form|application|survey))"

# How it starts, when you're being casual.
_LEAD = [(re.compile(p, re.I), to) for p, to in (
    (r"^(?:(?:yo|ayo|ay|bro|bruh|dawg|dude|man|fam|gang|ok(?:ay)?|so|aight|alright|nah|my bad|like|um+|uh+|hey)\b[\s,.]*)+(?=\S)", ""),
    (r"^lemme\b", "let me"), (r"^gimme\b", "give me"),
    (r"^(?:i(?:'ve|'m)? )?(?:gotta|got to|finna|boutta|bouta|gon)\b", "i need to"),
    (r"^(?:i |do you )?wanna\b|^(?:i'?m |i am )?(?:tryna|trynna|trying to|looking to)\b", "i want to"),
)]
_TAIL = re.compile(r"[\s,]+(?:gang|fam|dawg|bruh|homie|g|asap|a\.s\.a\.p|rn|right quick|real quick|quickly|for me|bro|dude|yo|please)$", re.I)
_LETS = re.compile(r"^(?:let me|let'?s|i (?:just )?(?:need|have|want|got) to|i'?d like to|i would like to|can i|help me)\s+", re.I)
_TO_WRITE = re.compile(rf"^(?:let me|i (?:just )?(?:need|have|want|got) to|i'?d like to)\s+(?=(?:e-?mail|mail|text|message|msg|dm|whats ?app|reply|ping|"
                       rf"(?:send|write|drop|shoot|draft|type|compose|start)\b.*\b(?:{_MAIL}|text|message|dm|msg|{_APP}))\b)", re.I)

_RULES = [(re.compile(rf"(?:{p})[\s.!?]*", re.I | re.S), to) for p, to in (
    # ---- email
    (rf"(?:(?:put together|fire off|whip up|knock out|send off|send out|shoot off|open|get|drop|hit|pop|shoot|write up|start up)(?: me)?(?: (?:an?|new|another|quick|short))+|new|quick|another) {_MAIL}(?P<r>\s+(?:to|for|about|saying)\b.+)?",
     lambda m: "send an email" + (m["r"] or "")),
    (rf"(?:write|send|draft|type|compose|do)(?: (?:an?|the|new|quick|short|long|nice|formal|informal|polite|professional|proper|little|simple))+ {_MAIL}(?P<r>\s+(?:to|for|about|saying)\b.+)?",
     lambda m: "send an email" + (m["r"] or "")),
    (rf"e-?mail|{_MAIL} (?:please|time|someone|somebody)|(?:e-?mail|mail) (?:someone|somebody)|(?:send|write) (?:someone|somebody) an? {_MAIL}", "send an email"),
    (rf"(?:start|begin) (?:writing|typing|drafting) an? {_MAIL}(?P<r> .+)?", r"send an email\g<r>"),
    (rf"(?:write to|hit up|hit|message|contact|reach out to) (?P<w>{_WHO})(?: up)? (?:by|on|over|via|through|with) (?:an? )?{_MAIL}(?P<r>\s+(?:about|saying)\b.+)?",
     lambda m: f"send an email to {m['w']}{m['r'] or ''}"),
    (rf"open (?:up )?(?:my )?{_MAIL}(?:s|box)?,? and (?:then )?(?:write|send|e-?mail|mail|compose|draft)(?: an? {_MAIL})?(?: to)? (?P<w>{_WHO})(?P<r>\s+(?:about|saying)\b.+)?",
     lambda m: f"send an email to {m['w']}{m['r'] or ''}" if m["w"].lower() not in ("mail", "email") else "send an email"),
    (rf"(?:e-?mail|mail) (?P<w>{_WHO})[\s,]+that (?P<b>.+)", r"send an email to \g<w> saying \g<b>"),
    # ---- messages
    (rf"(?:(?:send|write|drop|shoot|fire off|type|new|start|compose|slide|open)\s+)?(?:(?:an?|the|new|quick|another)\s+)*(?:(?P<a>{_APP})\s+(?:message|text|msg|dm)|(?P<a2>{_APP})|message|text|msg|dm)(?: over)? (?:to|for) (?P<w>{_WHO})"
     rf"(?:\s+(?:on|in|over|via)\s+(?P<a3>{_APP}))?(?:{_THAT}(?P<b>.+))?",
     lambda m: _message(m["w"], m["a"] or m["a2"] or m["a3"], m["b"])),
    (rf"(?:text|message|msg|dm|(?P<a>whats ?app)) (?P<w>{_WHO})[\s,]+(?:that|to say|and say) (?P<b>.+)", lambda m: _message(m["w"], m["a"], m["b"])),
    (rf"(?:send|drop|shoot|write|give|hit) (?P<w>{_WHO})(?: with)? (?:an? )?(?P<a>whats ?app)(?:{_THAT}(?P<b>.+))?", lambda m: _message(m["w"], m["a"], m["b"])),
    (rf"(?:tell|text|message|let|inform|ask) (?P<w>{_WHO}?)(?: know)? (?:on|over|via|through) (?P<a>{_APP})[\s,]+(?:that |saying |to say )?(?P<b>.+)", lambda m: _message(m["w"], m["a"], m["b"])),
    (rf"(?:tell|let) (?P<w>(?:my )?[\w'-]+)(?: know)?[\s,]+(?:that )?(?P<b>.+?) (?:on|over|via|through) (?P<a>{_APP})", lambda m: _message(m["w"], m["a"], m["b"])),
    (rf"(?:send|say|text|drop) (?:a )?(?P<b>(?:hi+|hey+|hello|yo|good (?:morning|night)|happy birthday|thanks|thank you|sorry|ok(?:ay)?|yes|no|congrat\w*)\b[\w ]{{0,20}}?) to (?P<w>{_WHO})(?: (?:on|over|via) (?P<a>{_APP}))",
     lambda m: _message(m["w"], m["a"], m["b"])),
    (rf"(?:send|text) (?P<w>(?:my )?[\w'-]+) (?:a )?(?P<b>(?:hi+|hey+|hello|yo|good (?:morning|night)|happy birthday|thanks|thank you|sorry|congrat\w*)\b[\w ]{{0,20}}?)(?: (?:on|over|via) (?P<a>{_APP}))",
     lambda m: _message(m["w"], m["a"], m["b"])),
    (rf"(?:(?:hit|head|heat) up (?P<w>{_WHO}) (?:on|in|over|via) (?P<a0>{_APP})(?:{_THAT}(?P<b0>.+))?)", lambda m: _message(m["w"], m["a0"], m["b0"])),
    (rf"(?:hit up (?P<w>{_WHO})|hit (?P<w2>{_WHO}) up|slide into (?P<w3>[\w-]+)(?:'?s)? dms?|get at (?P<w4>{_WHO}))(?: (?:on|in|over|via) (?P<a>{_APP}))?(?:{_THAT}(?P<b>.+))?",
     lambda m: _message(m["w"] or m["w2"] or m["w3"] or m["w4"], m["a"], m["b"])),
    (rf"(?:send|write|type|draft|drop|start|compose|new)(?: (?:an?|the|new|quick))*(?: (?P<a>{_APP}))? (?:message|text|msg|dm)(?: (?:on|in|over|via) (?P<a2>{_APP}))?|send an? (?P<a3>{_APP})|(?:text|message|msg|whatsapp) (?:someone|somebody)",
     lambda m: _message("", m["a"] or m["a2"] or m["a3"], "")),
    (rf"(?:send|write|drop|shoot|post|type|put|say)(?: (?:an?|the|new|quick))*(?: something)?(?: (?P<a>{_APP}))?(?: (?:message|text|msg))? (?:in|into|inside|on|to) (?P<w>{_IN_GROUP})(?: (?:on|in|over|via) (?P<a2>{_APP}))?(?:{_THAT}(?P<b>.+))?",
     lambda m: _message(m["w"], m["a"] or m["a2"], m["b"])),
    (rf"(?:send|write|drop|shoot|new|start) an? (?P<a>whats ?app) to (?P<w>{_WHO})(?:{_THAT}(?P<b>.+))?", lambda m: _message(m["w"], m["a"], m["b"])),
    (rf"(?:tell|let|ask) (?P<w>{_IN_GROUP})(?: know)?(?: (?:on|over|via) (?P<a>{_APP}))?[\s,]+(?:that |to say )?(?P<b>.+)", lambda m: _message(m["w"], m["a"], m["b"])),
    # ---- reminders, alarms and timers
    (rf"(?:hit me with|slap|toss|bang|chuck|give me|let me (?:get|set|have)|drop|quick|throw)(?: on| in| up)?(?: (?:an?|the|quick|little))* (?:reminder|nudge|heads ?up)(?P<r> .+)", r"set a reminder\g<r>"),
    (r"(?:note to self|mental note|reminder to self)[\s,:.]+(?:to )?(?P<r>.+)", r"remind me to \g<r>"),
    (rf"(?P<x>(?!i |we )[\w' ]+?) (?P<w>{_WHEN})[\s,]+(?:so )?remind me", r"remind me to \g<x> \g<w>"),
    (r"(?:don'?t forget|do not forget|never forget|make sure|be sure) to (?P<r>(?:remind|wake) me .+)", r"\g<r>"),
    (r"wake (?:my (?:ass|butt|self)|me (?:the (?:hell|fuck) )?|yo ass )?up (?P<r>(?:at|by|for|in|tomorrow) .+)", r"wake me up \g<r>"),
    (r"(?P<a>(?:set|start|put|give)\b.*?\btimer) (?:real quick|quickly|rq) (?P<r>.+)", r"\g<a> \g<r>"),
    (r"i (?:need|want|have) to (?:be reminded|remember) to (?P<r>.+)", lambda m: f"remind me to {m['r']}" if WHEN_RE.search(m["r"]) else None),
    (rf"i (?:need|want|have) to (?:wake up|get up|be up|be awake) (?P<r>(?:at|by|for) .+)", r"wake me up \g<r>"),
    (r"(?:hit me with|slap|toss|give me|let me (?:get|set|have)|throw|hit|drop|run|start|set|put|chuck)(?: on| up| in)? (?:an? )?(?P<n>[\w. ]+?)[ -](?P<u>second|minute|hour)s? (?:timer|countdown|clock)(?: on)?",
     r"set a timer for \g<n> \g<u>s"),
    (r"(?:hit me with|slap|toss|give me|let me (?:get|set|have)|throw|hit|drop|chuck)(?: on| up| in)? (?:an? |the )?timer(?: on| up)? (?P<r>(?:for|of) .+)", r"set a timer \g<r>"),
    (r"(?:give me|put|throw|set) (?P<r>.+?(?:second|minute|hour)s?) on the clock", r"set a timer for \g<r>"),
    (r"(?:hit me with|slap|toss|give me|let me (?:get|set|have)|throw|drop|chuck)(?: on| up| in)? (?:an? |the |my )?alarm(?: on| up)? (?P<r>(?:for|at) .+)", r"set an alarm \g<r>"),
    (r"(?:when'?s|when is|what time is) (?:my |the )?next (?P<k>reminder|alarm)", "what are my reminders"),
    # ---- songs
    (r"search up (?P<x>.+) on (?P<s>spotify|you ?tube)", r"search \g<x> on \g<s>"),
    (r"play (?:sum|that|dat) (?P<x>(?!(?:song|one|track|again|last|playlist)\b).+?)(?: song)?", r"play \g<x>"),
    (r"(?:find|search|look|play|put on|get|queue|i want to hear|let me hear|let'?s hear)(?: me)?(?: up| for)?(?: me)? (?:the|a|that|this) (?:song|track|tune)(?: (?:called|named|titled))? (?P<x>(?!(?:by|from|again|that|of|in|on|for|next)\b).+?)(?: on spotify)?", r"play \g<x>"),
    (r"(?:start|open|run|find|pull up|bring up|get|queue up|cue up)(?: up)? (?P<x>(?!it\b|the app\b).+) on spotify", r"play \g<x> on spotify"),
    (r"(?:change|switch) (?:the |this )?(?:song|track|music) to (?P<x>.+)", r"play \g<x>"),
    (r"(?:let me|i want to|let'?s) (?:hear|listen to|bump|vibe to|jam to|blast) (?P<x>.+)", r"play \g<x>"),
    (r"(?:run|play) it back (?P<x>\S.+)", r"play \g<x>"),
    (r"(?:cue|queue) ?up (?P<x>.+)", r"queue up \g<x>"),
    (r"(?:drop|spin|play) (?:me )?(?:some|a few|those|the) (?:beats?|bangers|bops)", "play some music"),
    # Hindi in English letters, for typing: Emerus only hears English.
    (r"(?:gaana|gana|gaane|gane|music)(?: ko)? (?:band|bandh|bund) (?:karo|kar do|kardo|kar)|(?:gaana|gana|music) (?:roko|rok do)", "stop the music"),
    (r"(?:agla|dusra|doosra) (?:gaana|gana|song)(?: (?:chalao|lagao|bajao))?", "next song"),
    (r"(?:pichla|pichhla) (?:gaana|gana|song)(?: (?:chalao|lagao|bajao))?", "previous song"),
    (r"(?:chalao|bajao|lagao) (?P<x>.+?)(?: (?:ke|ka|ki) (?:gaane|gane|gaana|gana|songs?))?", r"play \g<x>"),
    (r"(?:abhi )?(?:kitne baje(?: hain?| hai| hue hain?)?|(?:time|samay) kya (?:hua|ho raha)(?: hai)?|kya time (?:hua|ho raha)(?: hai)?)", "what time is it"),
    (r"play that again|(?:play|run) that one again", "restart the song"),
    (r"(?:set |turn |put |crank )?(?:the |my |it |that )?(?:volume |sound )?(?:up )?(?:to|at) (?:full|max(?:imum)?|the max)(?: volume)?|(?:turn |put |crank )?(?:it |the volume |the sound |the music )?(?:up )?all the way up|(?:max(?:imum)?|full) volume|max out the volume", "set the volume to 100"),
    (r"(?:pull up|bring up|get me (?:in|on)?to|get me on) (?P<x>you ?tube|g-?mail|google|discord|spotify|whats ?app|chrome|steam)", r"open \g<x>"),
    (r"(?:i'?m )?locking in(?: now| rn| fr)*", "lock in"),
    (r"(?:can|could) (?:we|i) (?:have|get) some (?:music|tunes|songs)|drop the beat|(?:get|let'?s get) (?:some|the) (?:music|tunes) going|i (?:need|want) some (?:tunes|bangers)", "play some music"),
    (r"skip this (?:trash|garbage|crap|one|bs|mid)|run the next(?: one| song)?|on to the next(?: one| song)?|i(?:'m| am) not (?:feeling|vibing with) (?:this|it)(?: song| one)?|(?:this|the song)(?: song)?(?: is|'s) (?:mid|trash|ass|garbage|wack)(?:[\s,]*skip(?: it)?)?|next(?: one)?", "next song"),
    (r"(?:turn|crank|bump|pump) (?:that|this|it)(?: \w+)? up(?: a (?:bit|little|notch))?|crank it|pump up the (?:volume|jam)", "turn the volume up"),
    (r"(?:turn|bring) (?:that|this|it)(?: \w+)? down(?: a (?:bit|little|notch))?|lower (?:that|this|it)", "turn the volume down"),
    (r"(?P<a>pause|stop|resume|next|skip|previous|play|reset|restart)(?: (?:the )?(?:song|track|music))?(?: (?:on|in))? (?:my )?spotify|(?:on )?spotify[\s,]+(?P<b>pause|stop|resume|next|skip|previous|reset|restart)(?: (?:the )?(?:song|track|music|it))?",
     lambda m: _on_spotify((m["a"] or m["b"]).lower())),
    (r"(?:hit |do a |press )?(?:reset|re-?start|rewind)(?: (?:it|this|that|(?:the|this|that|my) (?:song|track|music|one)|song|track|music))?(?: (?:from|to) the (?:start|beginning|top))?|(?:from|back to|go back to|take it (?:from|back to)) the (?:start|beginning|top)|"
     r"(?:play|start) (?:the |this |that )?(?:song|track|it) (?:all )?over(?: again)?|run (?:it|that) back", "restart the song"),
    (r"(?:hold up|wait)[\s,]*pause(?: it| that| the music)?", "pause the music"),
    # ---- searching the web
    (r"(?:do a )?(?:search|google|look)(?: up)?(?: on)? (?:the )?(?:web|internet|net|online) (?:for )?(?P<x>.+)", r"google \g<x>"),
    (r"(?:do a )?google search(?: for)? (?P<x>.+)|google up (?P<y>.+)", lambda m: f"google {m['x'] or m['y']}"),
    (r"(?:search|look|find)(?: up| for)? (?P<x>(?:how|what|why|who|when|where|which|is|are|does|can)\b .+?)(?: (?:on google|online|on the internet))?", r"google \g<x>"),
    (r"look up (?P<x>(?!(?:my|the|it|at|to|from|this|that)\b)[^,]+?)(?: online| on the internet)?", lambda m: None if re.search(r"\b(?:on|in) \w+$", m["x"]) else f"google {m['x']}"),
    (r"(?:you ?tube|yt) search(?: for)? (?P<x>.+)", r"search youtube for \g<x>"),
    (r"(?:search )?(?:you ?tube|yt)[\s,]+(?:for )?(?P<x>(?!is\b|was\b|music\b|has\b|app\b|videos?\b|shorts\b)\S.*)", r"search youtube for \g<x>"),
    (r"(?:pull up|bring up|put|put on|show me|open(?: up)?|let me (?:watch|see)|i want to (?:watch|see)|get|throw on) (?P<x>.+?)(?: videos?)? (?:on|from) (?:you ?tube|yt)", r"search youtube for \g<x>"),
    (r"(?:go (?:on|to|onto)|take me to|hop on(?:to)?|get on|hit up|let me (?:on|see|check)|check) (?:my )?(?P<x>you ?tube|yt|gmail|google|instagram|insta|reddit|twitter|chat ?gpt|netflix)", r"open \g<x>"),
    # ---- lock in, dictation, screenshots
    (r"(?:i need to |let me |let'?s |time to )?lock (?:tf|the (?:fuck|hell|heck)|the f) in(?P<r> for .+)?", r"lock in\g<r>"),
    (r"(?:we|we'?re|we are|i'?m|i am) (?:about to (?:be )?)?lock(?:ing|ed)? in|(?:let me|i need to|help me) (?:focus|lock in)|(?:it'?s )?(?:grind|focus) time|time to grind", "lock in"),
    (r"let me out|unblock (?:everything|it all|my apps|all)|stop blocking(?: (?:my apps|everything|stuff))?|end (?:the|my|this) (?:lock[ -]?in )?session", "unlock"),
    (r"let me (?:dictate|type with my voice|voice type|talk it out|get the dictation(?: pad)?|jot (?:something|this) down)|(?:give me|get me) (?:the )?dictation(?: pad)?|dictation pad|type this (?:out|down)", "start dictation"),
    (r"(?:take |grab |get )?(?:an? )?(?:ss|screenie|screeny|snapshot|screen ?grab)(?: this| that| it| of (?:this|that|my screen|the screen))?|(?:snip|snap|print) (?:the |my )?screen", "take a screenshot"),
    # ---- forms, and what you saved for them
    (rf"{_WANT}(?:auto ?-?fill|pre ?-?fill)(?: (?:in|out|up))?(?: {_FORM})?(?: (?:in|out|up))?(?: with my {_INFO})?|{_WANT}(?:fill|filling)(?: (?:in|out|up))? {_FORM}(?: (?:in|out|up))?(?: with my {_INFO})?|"
     rf"(?:knock|bang|crank|smash|blast)(?: out)? (?:this|that|the) (?:\w+ )?(?:form|application|survey)(?: out)?|(?:do|handle|finish|sort(?: out)?|deal with|run through|speed ?run|cook) (?:this|that|the) (?:form|application|survey)|"
     rf"{_WANT}(?:get|have) {_FORM} (?:filled(?: (?:in|out|up))?|done)|"
     rf"(?:put|drop|throw|slap|plug|pop|chuck|stick|toss|get|run|use|dump|punch)(?: in)? (?:all )?my {_INFO}(?: (?:in|on|here|there|in here|in there|in (?:this|that|the) form|for (?:this|that|it)))?|"
     r"fill in the blanks", "fill in this form"),
    (r"(?:drop|throw|slap|plug|pop|chuck|stick|toss|bang|punch|dump|put)(?: in)? my (?P<x>[\w' -]{2,40}?)(?: (?:in|down))? (?:here|there|in here|in there|in (?:this|that) (?:box|field|one))", r"put my \g<x> here"),
    (r"(?:drop|throw|slap|plug|pop|chuck|stick|put|type) my (?P<x>(?:(?:full|first|last|phone|mobile|home|email|street) )?(?:name|e?mail|gmail|number|phone number|address|addy|github|git hub|linked ?in|insta(?:gram)?|birthday|dob|school)) in", r"put my \g<x> here"),
    # ---- your day and your work
    (r"what'?s (?:good|the (?:plan|move|agenda|deal)|happening|going on|planned|up)(?: for)? today|what (?:do )?(?:i|we) got (?:going on )?today|"
     r"(?:what'?s|how'?s) my day looking(?: like)?|(?:fill me in on|run me through) (?:my|the) day|give me the rundown|what'?s (?:planned|happening) today", "give me my daily brief"),
    (r"(?:am i (?:free|busy)|(?:what )?do i have (?:anything|something|stuff)(?: on)?|what (?:do i have|have i got|(?:do )?i got)|what'?s (?:on|happening|planned)(?: for)?|do i got anything) (?P<w>tomorrow(?: \w+)?|on \w+day|this weekend|next \w+)",
     r"what's on my calendar \g<w>"),
    (rf"i(?:'ve)? (?:have|got|have got) (?:an? |my )?(?P<x>(?!to\b)[\w ]*?\b{_EXAM}) (?:is )?(?:due )?(?P<w>{_DAY})", lambda m: f"add deadline {m['x']} on {re.sub(r'^(?:on|by|for) ', '', m['w'])}"),
    (rf"i need to (?:submit|finish|turn in|hand in|complete) (?P<x>.+?) (?P<w>by {_DAY})", r"add deadline \g<x> \g<w>"),
    (rf"(?:i(?:'ve)? (?:have|got|have got)|schedule|plan|fix|arrange|throw|drop|stick|at|had|and|ad)\s+(?:an?|the|my|us an?)?\s*(?P<x>(?!to\b)(?!.*\bremind)[\w ]*?\b{_EVENT}\b)(?P<r>.*)",
     lambda m: f"add a {m['x']}{m['r']}{'' if 'calendar' in m['r'].lower() else ' to my calendar'}" if re.search(r"\d|\bnoon\b|calendar", m["r"]) and WHEN_RE.search(m["r"]) else None),
    (r"(?:hit|run|do|let'?s (?:do|run|hit)|let me (?:do|run|start)) (?:an?|the|one|another) (?:pomodoro|pomo)", "start a pomodoro"),
    (r"(?:do i have|have i got|i got|is there) (?:any|some) (?:homework|assignments|work due|deadlines)|what homework (?:do )?i (?:got|have)", "what are my deadlines"),
    (r"(?:take off|take away|scrap|ditch|drop|lose) (?:the|my|that) (?P<x>(?:reminder|alarm|deadline)\b.*)", r"delete the \g<x>"),
    # ---- done
    (r"bet|ok(?:ay)? bet|say less|we(?:'re)? good|(?:i'?m|all|it'?s) good|aight|never ?mind(?: then)?|nvm", "never mind"),
    (r"thanks|thank you|thx|ty|appreciate (?:it|you|that)|good looks|preciate (?:it|you)", "thanks"),
)]

# Around the name of an app Emerus knows.
_OPEN = re.compile(r"(?:(?:pop|throw|crack|swing|flip)(?: me)? open|(?:pop|throw|crack|spin|whip|fire|boot|load|pull|bring|get|hit) (?:up|out|open)|let me (?:get|have|see|on|on to|onto|in|into|use|open)|"
                   r"give me|get me|get(?: on| in)?|hop (?:on|onto|in|into)|go on|i (?:want|need) to (?:open|use|get on|go on|go to|be on|start)|let'?s (?:open|get on|go on|use|hop on))"
                   r" (?:the |my |that )?(?P<x>.+?)(?: (?:open|up|going|running|real quick|app))*", re.I)
_CLOSE = re.compile(r"(?:(?:get|hop|come|back) (?:off|out)(?: of)?|x(?: out)?(?: of)?|nuke|dip (?:out )?(?:of|from)|dead|ditch|yeet|murder|smoke|cut|kill off) (?:the |my |that )?(?P<x>.+?)(?: app)?"
                    r"|(?:get|take) (?P<y>.+?) (?:out of here|off my screen|off the screen|outta here)", re.I)
_SOME = re.compile(r"(?:run|spin|bump|pump|blast|fire up|toss on|slap on|slap|throw on|throw|drop|let me (?:get|have)|give me|hit me with|put me on(?:to)?|get me|put on|cue|lay on)(?: up)?(?: (?:me|some|sum|a little|a bit of|that))* (?P<x>.+)", re.I)

# Said to other people just as easily.
_TO_OTHERS = re.compile(
    rf"(?:hit up|hit \S+ up|get at|tell|let|ask|say|send|give|drop|shoot|text|message|mail|new message|message to)\b(?!.*\b(?:{_APP}|{_MAIL}|messages?|texts?|dms?|reminder|alarm|timer)\b).*|"
    r"(?:new|got an?|check your|check the|get the|open the) (?:message|mail|e-?mail)s?\b(?! to\b).*|"
    r"(?:bet|aight|ok bet|say less|we(?:'re)? good|(?:i'?m|all|it'?s) good|thanks|thank you|appreciate .*|ty|next one|let me out|grind time|it'?s (?:grind|focus) time|time to grind|"
    r"what'?s (?:good|the move|the plan|the deal|up|going on|happening).*|(?:turn|bring|crank|bump|pump) (?:that|this|it)\b.*|crank it|drop the beat|(?:this|that|it)(?: \w+)?(?: is|'s) (?:mid|trash|ass|garbage|wack).*|"
    r"fill (?:it|that|this|the|all of it|everything)(?: up| in| out)?|(?:put|use|get|drop|throw|run|dump) my (?:stuff|data)\b.*|(?:do|handle|finish|sort(?: out)?|deal with) (?:this|that|the) \w+|"
    r"spin (?:the wheel|around)|fire up the \w+|search (?:me|party.*)|get me out of here|can you hear me|drop it|"
    r"note to self.*|look up .*|(?:search|look|find)(?: up| for)? (?:how|what|why|who|when|where|which|is|are|does|can)\b.*|what (?:do |have )?(?:i|we) (?:got|have).*|am i .*|end the session|stop blocking.*|"
    r"i(?:'ve)? (?:have|got|had|gotta)\b(?!.*\b(?:remind|spotify|music|songs?|lock)\b).*|(?:at|had|and|plan|fix|arrange|throw|drop|stick)\b.*)", re.I | re.S)


def _on_spotify(what: str) -> Optional[str]:
    return {"play": None, "next": "next song", "skip": "next song", "previous": "previous song",
            "reset": "restart the song", "restart": "restart the song"}.get(what, f"{what} the music")


def _message(who: Optional[str], app: Optional[str], body: Optional[str]) -> str:
    who = re.sub(r"\s+(?:real quick|quickly|asap|rn|please|bro|for me)$", "", (who or "").strip(" ,"), flags=re.I)
    if not who:
        return f"write a message{' on ' + app if app else ''}"
    return f"send a message to {who}{' on ' + app if app else ''}{' saying ' + body.strip() if body and body.strip() else ''}"


# Times without their "at" or "in": "reminder tonight 9", "10 minute reminder".
_BARE_TIMES = [(re.compile(p, re.I), to) for p, to in (
    (r"^one (?=reminder\b)", "a "),
    (r"\b(?P<d>tonight|(?:tomorrow |this )?(?:morning|afternoon|evening|night)) (?P<h>1[0-2]|[1-9])(?=$|[\s,.]+(?!(?:am|pm|a\.m|p\.m|o'?clock|min\w*|hour\w*|hrs?|sec\w*|day\w*|week\w*|to|people|of|or|and)\b)[a-z])", r"\g<d> at \g<h>"),
    (r"^(?:(?:put|set|give me|make|add|an?) )*(?P<n>\d+|five|ten|fifteen|twenty|thirty)[ -](?P<u>minute|hour|day)s? reminder\b(?: (?:for|to|about))?", r"remind me in \g<n> \g<u>s to"),
    (r"^(?P<a>(?:(?:put|set|give me|make|add|an?) )*(?:reminder|remind me)) (?P<n>\d+|five|ten|fifteen|twenty|thirty) (?P<u>minute|hour)s? (?=(?!before|after|of|from|late|early|long)\w)", r"\g<a> in \g<n> \g<u>s "),
)]

# "chai reminder 1pm", "1pm tomorrow remind me chai", "remind chai at 3 pm": the time and the word are there, in any order.
_A_REMINDER = re.compile(r"\b(?:remind me|reminder|remind)\b(?: (?:for|to|about|of|that|at|on|by)\b)?", re.I)
_NOT_NEW = re.compile(r"^(?:(?:remind me|reminder)\b|(?:please )?(?:put|set|make|create|add|new|give|get|i|he|she|it|they|we|you|the|my|that|this|there|his|her|their|our|your|"
                      r"what|which|when|where|who|why|how|did|do|does|is|are|was|were|has|have|had|can|could|will|would|if|show|list|read|tell|check|see|open|"
                      r"delete|cancel|remove|clear|drop|scrap|ditch|lose|move|push|change|shift|edit|reschedule|snooze|forget|turn|stop|mute|got|no|not|don'?t|never|need|want|"
                      r"quick|another|slap|toss|throw|hit|bang|chuck|let|send|leave|schedule|place|note|start|text|message|email|mail|play|search|google|just|"
                      r"lock[ -]?in|unlock|pause|resume|skip|next|"
                      r"remind (?:him|her|them|us|you|everyone|my|the))\b)", re.I)


def _reminder(t: str) -> Optional[str]:
    m = _A_REMINDER.search(t)
    if m is None or len(t.split()) > 12 or _NOT_NEW.match(t) or re.search(r"\b(?:an?|the|my|this|that|one|another|new)\s*$", t[:m.start()], re.I) or len(_A_REMINDER.findall(t)) > 1:
        return None
    before = WHEN_RE.sub(" ", t[:m.start()]).strip(" ,.")
    if re.search(r"\b(?:and|then|also|but|so|because)\b", before, re.I) or before and re.search(r" (?:to|that|about)$", m.group(0), re.I):
        return None  # "pause the music and remind me to stretch": two requests
    rest = re.sub(r"\s+", " ", f"{t[:m.start()]} {t[m.end():]}")
    when = " ".join(x.group(0).strip() for x in WHEN_RE.finditer(rest))
    what = re.sub(r"^(?:to|for|about|and)\s+|[\s,]+(?:to|for|about|and|at|on|by)$", "", re.sub(r"\s+", " ", re.sub(r"\b(?:for|at) *$|\bfor (?= )", " ", WHEN_RE.sub(" ", rest))).strip(" ,."), flags=re.I).strip(" ,.")
    if not when or not what or re.search(r"\b(?:was|is|came|went|said|got|didn'?t|from|has|had)\b", what, re.I):
        return None
    return f"remind me to {what} {when}"


def plain_lead(text: str) -> str:
    """"yo lemme" -> "let me", "gotta" -> "i need to". Only at the start: later words may be your own."""
    t = text.strip()
    for rx, to in _LEAD:
        new = rx.sub(to, t, count=1).strip()
        t = new if re.search(r"\w", new) else t
    return t


def usual(text: str, is_app: Callable[[str], bool] = _NEVER, is_artist: Callable[[str], bool] = _NEVER) -> Optional[str]:
    """The same request in the usual words, or None if this isn't slang for anything."""
    first = re.sub(r"\s+", " ", text.strip(" .!?,"))
    t = plain_lead(first)
    while (shorter := _TAIL.sub("", t)) != t and shorter:
        t = shorter
    t = _TO_WRITE.sub("", t).strip(" ,")
    if is_app(re.sub(r"\s+(?:app|now)$", "", t, flags=re.I)):
        return f"open {t}"
    if (m := _CLOSE.fullmatch(t)) and is_app(m["x"] or m["y"]):
        return f"close {m['x'] or m['y']}"
    if (m := _OPEN.fullmatch(t)) and is_app(m["x"]):
        return f"open {m['x']}"
    if (m := _SOME.fullmatch(t)) and is_artist(m["x"]):
        return f"play {m['x']}"
    if re.search(r"\bremind(?:er)?\b", t, re.I):
        for rx, to in _BARE_TIMES:
            t = rx.sub(to, t)
        if (r := _reminder(t)) is not None:
            return r
    for rx, to in _RULES:
        if (m := rx.fullmatch(t)) is None:
            continue
        new = to(m) if callable(to) else re.sub(r"\\g<(\w+)>", lambda g: m[g[1]] or "", to)
        if new:
            return re.sub(r"\s+", " ", new).strip()
    return t if t.lower() != first.lower() else None


def to_someone_else(text: str) -> bool:
    """Could this just as well be said to a person in the room? Then it needs "Hey Emerus"."""
    return _TO_OTHERS.fullmatch(plain_lead(text.strip(" .!?,"))) is not None
