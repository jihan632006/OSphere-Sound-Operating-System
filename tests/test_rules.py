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
