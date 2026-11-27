"""Rule-engine tests: intent mapping, slot extraction, and Arabic aliases."""

from __future__ import annotations

import pytest

from osphere.intents import Intent
from osphere.nlu import rules


@pytest.mark.parametrize(
    ("phrase", "intent"),
    [
        ("Open Firefox", Intent.OPEN_APP),
        ("launch my browser", Intent.OPEN_APP),
        ("open terminal", Intent.OPEN_APP),
        ("I want to browse the internet", Intent.OPEN_APP),
        ("open google.com", Intent.OPEN_WEBSITE),
        ("go to github", Intent.OPEN_WEBSITE),
        ("Show me the current date", Intent.SHOW_DATE),
        ("what time is it", Intent.SHOW_TIME),
        ("list files", Intent.LIST_FILES),
        ("what's in the folder", Intent.LIST_FILES),
        ("where am i", Intent.SHOW_CWD),
        ("how much disk space is left", Intent.DISK_USAGE),
        ("system info", Intent.SYSTEM_INFO),
        ("take a screenshot", Intent.TAKE_SCREENSHOT),
        ("lock the screen", Intent.LOCK_SCREEN),
        ("volume up", Intent.VOLUME),
        ("mute the audio", Intent.VOLUME),
        ("shutdown the system", Intent.SHUTDOWN),
        ("restart the computer", Intent.REBOOT),
        ("create a new folder", Intent.CREATE_FOLDER),
        ("make a file called notes.txt", Intent.CREATE_FILE),
        ("delete notes.txt", Intent.DELETE),
        ("read notes.txt", Intent.READ_FILE),
        ("cat notes.txt", Intent.READ_FILE),
        ("show me the contents of notes.txt", Intent.READ_FILE),
        ("write hello in notes.txt", Intent.WRITE_FILE),
        ("append done to notes.txt", Intent.WRITE_FILE),
        ("search for python tutorials", Intent.SEARCH_WEB),
        ("google python tutorials", Intent.SEARCH_WEB),
        ("rename a to b", Intent.RENAME),
        ("copy notes.txt to backup.txt", Intent.COPY),
        ("find notes", Intent.FIND_FILE),
        ("find files called report", Intent.FIND_FILE),
        ("battery status", Intent.BATTERY),
        ("ip address", Intent.NETWORK),
        ("memory usage", Intent.MEMORY_USAGE),
        ("brightness up", Intent.BRIGHTNESS),
        ("close firefox", Intent.CLOSE_APP),
        ("play music", Intent.MEDIA),
        ("pause", Intent.MEDIA),
        ("next song", Intent.MEDIA),
        ("open spotify", Intent.OPEN_APP),
        ("help", Intent.HELP),
    ],
)
def test_intent_mapping(phrase: str, intent: Intent) -> None:
    result = rules.classify(phrase)
    assert result is not None, phrase
    assert result.intent is intent, phrase


@pytest.mark.parametrize(
    ("phrase", "name"),
    [
        ("Create a folder called Projects", "Projects"),
        ('create a folder named "My Notes"', "My Notes"),
        ("make a folder called my project please", "my project"),
        ("create folder Demo", "Demo"),
    ],
)
def test_folder_name_extraction(phrase: str, name: str) -> None:
    result = rules.classify(phrase)
    assert result is not None
    assert result.intent is Intent.CREATE_FOLDER
    assert result.slots.get("name") == name


def test_delete_target_and_list_path() -> None:
    delete = rules.classify("delete the folder Projects")
    assert delete is not None and delete.intent is Intent.DELETE
    assert delete.slots["path"] == "Projects"

    listing = rules.classify("list files in Projects")
    assert listing is not None and listing.intent is Intent.LIST_FILES
    assert listing.slots["path"] == "Projects"


def test_missing_slot_still_reaches_command_layer() -> None:
    result = rules.classify("create a new folder")
    assert result is not None
    assert result.intent is Intent.CREATE_FOLDER
    assert result.slots == {}


@pytest.mark.parametrize(
    ("phrase", "intent"),
    [
        ("افتح المتصفح", Intent.OPEN_APP),
        ("اعمل فولدر اسمه Projects", Intent.CREATE_FOLDER),
        ("اعرض الملفات", Intent.LIST_FILES),
        ("ايه التاريخ", Intent.SHOW_DATE),
        ("اقفل الشاشه", Intent.LOCK_SCREEN),
        ("اطفي الجهاز", Intent.SHUTDOWN),
        ("احذف ملف notes.txt", Intent.DELETE),
        ("صوره الشاشه", Intent.TAKE_SCREENSHOT),
        ("اقرا notes.txt", Intent.READ_FILE),
        ("اكتب hello في notes.txt", Intent.WRITE_FILE),
        ("ابحث عن python", Intent.SEARCH_WEB),
        ("غير اسم a to b", Intent.RENAME),
        ("انسخ a to b", Intent.COPY),
        ("دور على notes", Intent.FIND_FILE),
        ("البطاريه", Intent.BATTERY),
        ("الذاكره", Intent.MEMORY_USAGE),
        ("الشبكه", Intent.NETWORK),
        ("السطوع", Intent.BRIGHTNESS),
        ("اقفل كروم", Intent.CLOSE_APP),
        ("شغل الموسيقى", Intent.MEDIA),
        ("افتح سبوتيفاي", Intent.OPEN_APP),
        # everyday phrasings from the demo script
        ("كم الساعة", Intent.SHOW_TIME),
        ("الساعه كام", Intent.SHOW_TIME),
        ("افتح جوجل", Intent.OPEN_WEBSITE),
        ("افتح يوتيوب", Intent.OPEN_WEBSITE),
        ("قائمة الملفات", Intent.LIST_FILES),
        ("اعرض لستة الملفات", Intent.LIST_FILES),
        ("اكتب ملف اسمه notes.txt", Intent.CREATE_FILE),
        ("مساحة الديسك", Intent.DISK_USAGE),
        ("كام مساحه فاضيه", Intent.DISK_USAGE),
        ("صور الشاشه", Intent.TAKE_SCREENSHOT),
        ("الاي بي بتاعي", Intent.NETWORK),
        ("نظام التشغيل ايه", Intent.SYSTEM_INFO),
        ("البروسيس", Intent.LIST_PROCESSES),
        ("اعد تسمية a ل b", Intent.RENAME),
        ("عايز مساعده", Intent.HELP),
    ],
)
def test_arabic_aliases(phrase: str, intent: Intent) -> None:
    result = rules.classify(phrase)
    assert result is not None, phrase
    assert result.intent is intent, phrase


def test_arabic_folder_name_is_extracted() -> None:
    result = rules.classify("اعمل فولدر اسمه Projects")
    assert result is not None
    assert result.slots["name"] == "Projects"


def test_new_slot_extraction() -> None:
    write = rules.classify("write hello world in notes.txt")
    assert write is not None and write.intent is Intent.WRITE_FILE
    assert write.slots == {"path": "notes.txt", "content": "hello world"}

    append = rules.classify("append done to notes.txt")
    assert append is not None and append.slots.get("mode") == "append"

    search = rules.classify("search for python tutorials")
    assert search is not None and search.slots == {"query": "python tutorials"}

    rename = rules.classify("rename a to b")
    assert rename is not None and rename.slots == {"source": "a", "target": "b"}

    find = rules.classify("find files called report")
    assert find is not None and find.slots == {"name": "report"}

    close = rules.classify("close firefox")
    assert close is not None and close.slots == {"app": "firefox"}


def test_arabic_slots_use_the_normalised_letters() -> None:
    # "ة" is normalised to "ه" and "ى" to "ي", so the aliases must use those.
    rename = rules.classify("اعادة تسمية notes.txt الى old.txt")
    assert rename is not None and rename.intent is Intent.RENAME
    assert rename.slots == {"source": "notes.txt", "target": "old.txt"}

    copy = rules.classify("انسخ notes.txt الي backup.txt")
    assert copy is not None and copy.slots == {"source": "notes.txt", "target": "backup.txt"}

    site = rules.classify("افتح جوجل")
    assert site is not None and site.slots == {"url": "https://www.google.com"}

    assert rules.classify("الاغنيه اللي بعدها").slots == {"action": "next"}
    assert rules.classify("الاغنيه اللي فاتت").slots == {"action": "previous"}


def test_quoted_write_content() -> None:
    result = rules.classify('write "hello world" to notes.txt')
    assert result is not None and result.intent is Intent.WRITE_FILE
    assert result.slots["content"] == "hello world"


def test_volume_direction() -> None:
    assert rules.classify("turn the volume up").slots["action"] == "up"
    assert rules.classify("lower the sound").slots["action"] == "down"
    assert rules.classify("unmute").slots["action"] == "unmute"


@pytest.mark.parametrize(
    "phrase",
    ["", "   ", "the weather is nice today", "blah blah"],
)
def test_unknown(phrase: str) -> None:
    result = rules.classify(phrase)
    assert result is None or result.intent is Intent.UNKNOWN
