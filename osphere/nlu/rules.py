"""Rule-based intent understanding (stage 3, offline path).

Rules are deliberately boring and readable: they give a deterministic,
test-friendly baseline that works with no API key.  Anything the rules are not
confident about can be escalated to an LLM by :mod:`osphere.nlu.classifier`.
"""

from __future__ import annotations

import re
import unicodedata

from osphere.intents import Intent, Understanding

STRONG = 0.93
GOOD = 0.85
WEAK = 0.62

# App names the OPEN_APP rule recognises on its own (registry resolves aliases).
_APP_PATTERN = (
    r"(?:firefox|browser|web browser|chrome|google chrome|terminal|console|shell|"
    r"file manager|files|nautilus|calculator|settings|control center|text editor|"
    r"editor|gedit|vs code|visual studio code|code)"
)

# Common sites: "open google" is a website, not an application.
_SITE_ALIASES = {
    "google": "https://www.google.com",
    "youtube": "https://www.youtube.com",
    "github": "https://github.com",
    "gmail": "https://mail.google.com",
    "facebook": "https://www.facebook.com",
    "chatgpt": "https://chat.openai.com",
    "stack overflow": "https://stackoverflow.com",
    "stackoverflow": "https://stackoverflow.com",
    "whatsapp": "https://web.whatsapp.com",
}

# --- normalisation -----------------------------------------------------------

_AR_DIACRITICS = re.compile(r"[\u064B-\u0652\u0670]")
_AR_LETTER_MAP = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي"})

# Arabic aliases are normalised first (no hamza, ة -> ه), then replaced with the
# English word the rules already understand.  One rule set, two languages.
_ARABIC_ALIASES = {
    "افتح الملفات": "open files",
    "اقفل الشاشه": "lock screen",
    "قفل الشاشه": "lock screen",
    "اغلاق الجهاز": "shutdown",
    "اطفي الجهاز": "shutdown",
    "اقفل الجهاز": "shutdown",
    "اعاده تشغيل": "reboot",
    "اعد تشغيل": "reboot",
    "صوره الشاشه": "screenshot",
    "لقطه الشاشه": "screenshot",
    "سكرين شوت": "screenshot",
    "معلومات النظام": "system info",
    "معلومات الجهاز": "system info",
    "الصفحه الرئيسيه": "home directory",
    "المتصفح": "browser",
    "براوزر": "browser",
    "فايرفوكس": "firefox",
    "جوجل كروم": "chrome",
    "كروم": "chrome",
    "الطرفيه": "terminal",
    "ترمنال": "terminal",
    "تيرمنال": "terminal",
    "الحاسبه": "calculator",
    "حاسبه": "calculator",
    "الاعدادات": "settings",
    "اعدادات": "settings",
    "المساحه": "disk space",
    "المساعده": "help",
    "مساعده": "help",
    "العمليات": "processes",
    "التاريخ": "date",
    "تاريخ": "date",
    "الوقت": "time",
    "وقت": "time",
    "مجلد": "folder",
    "فولدر": "folder",
    "ملف": "file",
    "الملفات": "files",
    "ملفات": "files",
    "اسمه": "called",
    "اسمها": "called",
    "باسم": "called",
    "افتح": "open",
    "افتحي": "open",
    "شغل": "open",
    "شغلي": "open",
    "اعرض": "show",
    "انشئ": "create",
    "اعمل": "create",
    "اضف": "create",
    "احذف": "delete",
    "امسح": "delete",
    "الصوت": "volume",
    "صوت": "volume",
    "زود": "up",
    "اعلي": "up",
    "ارفع": "up",
    "قلل": "down",
    "اقلل": "down",
    "اخفض": "down",
    "اكتم": "mute",
    "كتم": "mute",
    "اطفي": "shutdown",
    "ريستارت": "reboot",
}

_SORTED_ALIASES = sorted(_ARABIC_ALIASES.items(), key=lambda kv: -len(kv[0]))

_NOISE_RE = re.compile(r"[^\w\s'\"\.\-:/?=&@_+]", re.UNICODE)
_SPACE_RE = re.compile(r"\s+")
_QUOTED_RE = re.compile(r"[\"']([^\"']{1,80})[\"']")
_CALLED_RE = re.compile(
    r"\b(?:called|named|name it|with (?:the )?name|as)\s+(.+)$", re.IGNORECASE
)
_AFTER_KEYWORD_RE = re.compile(
    r"\b(?:folder|directory|dir|file)\s+(?:called\s+|named\s+)?([^,]+)$", re.IGNORECASE
)
_DELETE_VERB_RE = re.compile(r"\b(?:delete|remove|erase|trash)\b", re.IGNORECASE)
_LIST_PATH_RE = re.compile(r"\b(?:in|inside|inside of|at)\s+(.+)$", re.IGNORECASE)

_VERB = r"(?:open|launch|start|run|execute|show me)"
_VERB_ANY = r"(?:open|launch|start|run|execute|show me|go to|goto|visit|browse to|navigate to|take me to)"
_OPEN_APP_RE = re.compile(rf"\b{_VERB}\b(?: the| my| a)?\s+(?P<app>{_APP_PATTERN})\b")
_OPEN_GENERIC_RE = re.compile(rf"^{_VERB_ANY}(?: the| my| a)?\s+(?P<app>[a-z0-9][a-z0-9 ._+-]{{1,40}})$")
_BROWSE_RE = re.compile(r"\b(?:browse|surf)(?: the)? (?:internet|web|online)\b")
_WEBSITE_RE = re.compile(
    rf"\b(?:{_VERB_ANY})\b"
    r".*?(?P<url>https?://[^\s]+|(?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*"
    r"\.(?:com|org|net|io|dev|edu|gov|co|me|app|ai|info|ly)(?:/[^\s]*)?)"
)

_INTENT_WORDS = {
    Intent.SHUTDOWN: re.compile(
        r"\b(?:shut ?down|power ?off|power ?down|turn off (?:the )?(?:computer|system|pc|laptop|machine))\b"
    ),
    Intent.REBOOT: re.compile(
        r"\b(?:reboot|restart (?:the )?(?:computer|system|pc|laptop|machine)|restart now)\b|^restart$"
    ),
    Intent.LOCK_SCREEN: re.compile(r"\block (?:the |my )?(?:screen|session|computer|machine)\b|^lock$|^lock screen$"),
    Intent.TAKE_SCREENSHOT: re.compile(
        r"\b(?:screenshot|screen shot|take a (?:screen ?shot|picture of the screen)|capture (?:the )?screen)\b"
    ),
    Intent.CREATE_FOLDER: re.compile(r"\b(?:create|make|new|add)\b.*\b(?:folder|directory|dir)\b"),
    Intent.CREATE_FILE: re.compile(r"\b(?:create|make|new|add|touch)\b.*\bfile\b"),
    Intent.DELETE: re.compile(r"\b(?:delete|remove|erase|trash)\b"),
    Intent.LIST_FILES: re.compile(
        r"\b(?:list|show)(?: me)?(?: all)?(?: the)? (?:files|folder contents|directory contents|contents)\b"
        r"|\bwhat(?:'s| is) in (?:this|the|my) (?:folder|directory)\b|\bls\b"
    ),
    Intent.SHOW_CWD: re.compile(
        r"\b(?:where am i|current (?:directory|folder|path)|present working directory|pwd)\b"
    ),
    Intent.DISK_USAGE: re.compile(
        r"\b(?:disk (?:space|usage)|free space|storage|how much space|hard drive space|home directory space)\b"
    ),
    Intent.SYSTEM_INFO: re.compile(
        r"\b(?:system info|system information|about (?:this|the) (?:system|computer)|kernel version|"
        r"os version|ubuntu version|uname|architecture)\b"
    ),
    Intent.LIST_PROCESSES: re.compile(
        r"\b(?:running processes|processes|task manager|cpu usage|list tasks|top processes)\b"
    ),
    Intent.SHOW_DATE: re.compile(r"\b(?:what(?:'s| is)? (?:the )?(?:date|day)|date|today'?s date|what day is it)\b"),
    Intent.SHOW_TIME: re.compile(r"\b(?:what(?:'s| is)? (?:the )?time|time|what time is it|current time|clock)\b"),
    Intent.HELP: re.compile(r"^(?:help|help me|what can you do|what can i say|commands|list commands|capabilities)$"),
}

_VOLUME_RE = re.compile(r"\b(?:volume|sound|audio|mute|unmute)\b")
_VOLUME_UP_RE = re.compile(r"\b(?:up|increase|raise|louder|higher|boost)\b")
_VOLUME_DOWN_RE = re.compile(r"\b(?:down|decrease|lower|quieter|reduce)\b")
_VOLUME_MUTE_RE = re.compile(r"\b(?:mute|silence)\b")
_VOLUME_UNMUTE_RE = re.compile(r"\bunmute\b")


def _normalise(text: str, *, lowercase: bool = True) -> str:
    """Normalise for matching; ``lowercase=False`` keeps the user's casing."""
    text = unicodedata.normalize("NFKC", text or "")
    text = _AR_DIACRITICS.sub("", text).translate(_AR_LETTER_MAP)
    text = text.replace("’", "'").replace("“", '"').replace("”", '"')
    if lowercase:
        text = text.lower()
    text = _apply_arabic_aliases(text.lower()) if lowercase else _apply_arabic_aliases(text)
    text = _NOISE_RE.sub(" ", text)
    text = _SPACE_RE.sub(" ", text).strip()
    return text.strip(" ?.!,")


def _apply_arabic_aliases(text: str) -> str:
    padded = f" {text} "
    for arabic, english in _SORTED_ALIASES:
        padded = padded.replace(f" {arabic} ", f" {english} ")
    return padded.strip()


def _clean_tail(value: str) -> str:
    value = _SPACE_RE.sub(" ", value).strip(" \"'.,;:!?")
    value = re.sub(r"\s+(?:please|now|thanks|for me)$", "", value, flags=re.IGNORECASE)
    return value.strip()


def _extract_name(text: str) -> str | None:
    """Pull a file/folder name out of a sentence, in order of reliability."""
    quoted = _QUOTED_RE.search(text)
    if quoted:
        return _clean_tail(quoted.group(1)) or None

    called = _CALLED_RE.search(text)
    if called:
        value = _clean_tail(called.group(1))
        if value:
            return value

    after = _AFTER_KEYWORD_RE.search(text)
    if after:
        value = _clean_tail(after.group(1))
        if value and value.lower() not in {"please", "folder", "file"}:
            return value

    return None


def _delete_target(text: str) -> str | None:
    parts = _DELETE_VERB_RE.split(text, maxsplit=1)
    if len(parts) < 2:
        return None
    value = _clean_tail(parts[1])
    value = re.sub(r"^(?:the|a|my)\s+", "", value, flags=re.IGNORECASE)
    value = re.sub(r"^(?:file|folder|directory|dir)\s*", "", value, flags=re.IGNORECASE)
    value = re.sub(r"^(?:called|named)\s+", "", value, flags=re.IGNORECASE)
    value = re.sub(r"\s+(?:folder|directory|file)$", "", value, flags=re.IGNORECASE)
    return _clean_tail(value) or None


def _list_path(text: str) -> str | None:
    match = _LIST_PATH_RE.search(text)
    return _clean_tail(match.group(1)) or None if match else None


def _volume_action(text: str) -> str | None:
    if _VOLUME_UNMUTE_RE.search(text):
        return "unmute"
    if _VOLUME_MUTE_RE.search(text):
        return "mute"
    if _VOLUME_UP_RE.search(text):
        return "up"
    if _VOLUME_DOWN_RE.search(text):
        return "down"
    return None


def classify(text: str) -> Understanding | None:
    """Return an :class:`Understanding`, or ``None`` when no rule matched."""
    raw = text or ""
    norm = _normalise(raw)
    if not norm:
        return None

    # Slots keep the speaker's casing ("Projects" stays "Projects").
    case_text = _normalise(raw, lowercase=False)

    if _INTENT_WORDS[Intent.HELP].match(norm):
        return Understanding(Intent.HELP, {}, STRONG, raw, "rules")

    # Dangerous/system-wide intents first: never let "shutdown" be read as an app.
    for intent in (Intent.SHUTDOWN, Intent.REBOOT, Intent.LOCK_SCREEN, Intent.TAKE_SCREENSHOT):
        if _INTENT_WORDS[intent].search(norm):
            return Understanding(intent, {}, STRONG, raw, "rules")

    if _VOLUME_RE.search(norm):
        action = _volume_action(norm)
        if action:
            return Understanding(Intent.VOLUME, {"action": action}, GOOD, raw, "rules")

    # File operations before information intents, so "create a folder called
    # date" is a folder and not a date query.
    if _INTENT_WORDS[Intent.CREATE_FOLDER].search(norm):
        name = _extract_name(case_text)
        slots = {"name": name} if name else {}
        return Understanding(Intent.CREATE_FOLDER, slots, STRONG, raw, "rules")

    if _INTENT_WORDS[Intent.CREATE_FILE].search(norm):
        name = _extract_name(case_text)
        slots = {"name": name} if name else {}
        return Understanding(Intent.CREATE_FILE, slots, STRONG, raw, "rules")

    if _INTENT_WORDS[Intent.DELETE].search(norm):
        target = _delete_target(case_text)
        slots = {"path": target} if target else {}
        return Understanding(Intent.DELETE, slots, STRONG, raw, "rules")

    if _INTENT_WORDS[Intent.LIST_FILES].search(norm):
        path = _list_path(case_text)
        slots = {"path": path} if path else {}
        return Understanding(Intent.LIST_FILES, slots, GOOD, raw, "rules")

    for intent in (
        Intent.SHOW_CWD,
        Intent.DISK_USAGE,
        Intent.SYSTEM_INFO,
        Intent.LIST_PROCESSES,
        Intent.SHOW_DATE,
        Intent.SHOW_TIME,
    ):
        if _INTENT_WORDS[intent].search(norm):
            return Understanding(intent, {}, GOOD, raw, "rules")

    if _BROWSE_RE.search(norm):
        return Understanding(Intent.OPEN_APP, {"app": "browser"}, GOOD, raw, "rules")

    website = _WEBSITE_RE.search(norm)
    if website:
        return Understanding(Intent.OPEN_WEBSITE, {"url": website.group("url")}, STRONG, raw, "rules")

    known_app = _OPEN_APP_RE.search(norm)
    if known_app:
        return Understanding(Intent.OPEN_APP, {"app": known_app.group("app")}, STRONG, raw, "rules")

    generic = _OPEN_GENERIC_RE.match(norm)
    if generic:
        app = _clean_tail(generic.group("app"))
        if app in _SITE_ALIASES:
            return Understanding(Intent.OPEN_WEBSITE, {"url": _SITE_ALIASES[app]}, GOOD, raw, "rules")
        if app:
            # Low confidence: the registry may reject it, or an LLM may do better.
            return Understanding(Intent.OPEN_APP, {"app": app}, WEAK, raw, "rules")

    if len(norm.split()) == 1 and norm in _SITE_ALIASES:
        return Understanding(Intent.OPEN_WEBSITE, {"url": _SITE_ALIASES[norm]}, WEAK, raw, "rules")

    return None
