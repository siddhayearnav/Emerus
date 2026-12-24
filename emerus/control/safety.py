"""What Emerus must not touch, and what it must ask about first."""

from __future__ import annotations

import re

# Never controlled, whatever you say. Names of programs without .exe, in lower case.
GAMES = {"valorant", "valorant-win64-shipping", "riotclientservices", "riot client", "riotclientux", "vgc", "vgtray", "leagueclient", "leagueclientux",
         "league of legends", "cs2", "csgo", "r5apex", "fortniteclient-win64-shipping", "easyanticheat", "beservice", "eadesktop", "faceit", "gta5",
         "rainbowsix", "overwatch", "cod", "pubg", "tslgame", "rustclient", "destiny2", "robloxplayerbeta", "marvel-win64-shipping", "deadlock"}
COMMAND_WINDOWS = {"cmd", "powershell", "pwsh", "powershell_ise", "windowsterminal", "wt", "conhost", "openconsole", "bash", "wsl", "ubuntu", "mintty",
                   "alacritty", "wezterm-gui", "putty", "hyper", "tabby", "conemu", "conemu64", "kitty", "warp", "ghostty", "termius"}
SYSTEM = {"consent", "credentialuibroker", "logonui", "lockapp", "regedit", "mmc", "taskmgr", "searchhost", "startmenuexperiencehost",
          "shellexperiencehost", "securityhealthsystray", "sechealthui", "gpedit", "msconfig", "securityhealthui",
          "store:windows security"}  # "store:" and its title, because Windows hides the program behind Store apps
PASSWORDS = {"1password", "bitwarden", "keepass", "keepassxc", "lastpass", "dashlane", "nordpass", "protonpass", "proton pass"}

RISKY = re.compile(
    r"\b(?:send\w*|submit\w*|delete\w*|remove\w*|erase|discard\w*|clear|empty|reset\w*|wipe|format|uninstall|install|buy|purchase\w*|pay|payment|"
    r"check ?out|order|add to (?:cart|basket)|bid|donate|subscribe|unsubscribe|upgrade|renew|book|reserve|rent|post|publish\w*|tweet|reply all|share|"
    r"upload|transfer\w*|withdraw|deposit|trade|sell|confirm\w*|approve\w*|accept\w*|agree\w*|decline|reject|allow|authorize|grant|sign (?:out|up)|log ?out|"
    r"sign|leave|block|report|unfriend|unfollow|deactivate|close (?:account|anyway)|cancel (?:\w+ )?(?:subscription|order|plan|booking|membership)|end|"
    r"kick|ban|call|merge|deploy|apply|finish|complete|place|replace|overwrite|don'?t save|move to (?:bin|trash)|trash|archive|restart|shut ?down|"
    r"turn off|yes|ok|okay|continue anyway|proceed|run|hand in|turn in|start (?:trial|free trial))\b", re.I)
SECRET = re.compile(r"\b(?:passwords?|passcodes?|pass ?phrase|pin|cvv2?|cvc2?|security code|card(?:holder)?(?: |-)?(?:number|no|details)|card|credit|debit|"
                    r"expiry|expiration|iban|account number|routing number|sort code|otp|one[- ]time|verification code|2fa|"
                    r"social security|ssn|aadhaar|passport)\b", re.I)
# Enter does nothing lasting in these boxes, or in a plain text document.
LOOKUP = re.compile(r"\b(?:search|find|address and search|address bar|filter|go to|url|location)\b", re.I)
WRITERS = {"notepad", "winword", "onenote", "wordpad", "powerpnt", "excel", "notion", "obsidian"}


def off_limits(exe: str, cls: str = "") -> str:
    """Why this program is never controlled, or ""."""
    e = exe.lower()
    if e in GAMES:
        return "I don't touch games, because anti-cheat could mistake it for cheating."
    if e in COMMAND_WINDOWS or e == "explorer" and cls == "#32770":  # the Run box
        return "I don't use command windows, because anything typed there can run."
    if e in PASSWORDS:
        return "I don't touch password managers."
    if e in SYSTEM:
        return "I don't use that part of Windows."
    return ""


def risky(*names: str) -> bool:
    """Could pressing this be hard to undo? `names` are everything the button calls itself."""
    said = [re.sub(r"(?<=[a-z])(?=[A-Z])|[_\-]+", " ", n) for n in names if n]
    return not said or any(RISKY.search(n) for n in said)


def secret(*names: str) -> bool:
    return any(SECRET.search(re.sub(r"(?<=[a-z])(?=[A-Z])|[_\-]+", " ", n)) for n in names if n)
