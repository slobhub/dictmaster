# This file is part of dictmaster
# Copyright (C) 2026 Muntashir Al-Islam
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

import html
import re
from pathlib import Path
from urllib.parse import quote

from dictmaster.plugin import BasePlugin
from dictmaster.slob_tags import (
    TAG_COPYRIGHT,
    TAG_LABEL,
    TAG_LICENSE_NAME,
    TAG_LICENSE_URL,
    TAG_SOURCE,
    TAG_URI,
)
from dictmaster.stages.fetcher import ZipFetcher
from dictmaster.stages.processor import Processor
from dictmaster.stages.unzipper import Unzipper
from dictmaster.util import FLAGS

SOURCE_URL = "https://www.mdbg.net/chinese/export/cedict/cedict_1_0_ts_utf-8_mdbg.zip"
DICTIONARY_ID = "dev.muntashir.dictionary.cc-cedict.zh-en"

_STYLES = (
    "<style>"
    ".cedict p{margin:.35em 0}"
    ".cedict .forms{font-size:1.1em}"
    ".cedict .traditional{opacity:.75}"
    ".cedict .pinyin{font-style:italic;opacity:.78;margin:.12em 0 .3em}"
    ".cedict ol{margin:.25em 0;padding-left:1.5em}"
    ".cedict li{margin:.16em 0}"
    ".cedict .ref-reading{font-size:.9em;opacity:.75}"
    "</style>"
)

_ENTRY_RE = re.compile(r"^(\S+)\s+(\S+)\s+\[([^\]]+)\]\s+/(.*)/$")
_HAN = r"\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3005\u3007\u303b"
_REF_RE = re.compile(
    rf"(?P<trad>[{_HAN}A-Za-z0-9·-]+)"
    rf"(?:\|(?P<simp>[{_HAN}A-Za-z0-9·-]+))?"
    r"\[(?P<pinyin>[^\]]+)\]"
)
_REF_PAIR_RE = re.compile(
    rf"(?P<trad>[{_HAN}A-Za-z0-9·-]+)"
    rf"\|(?P<simp>[{_HAN}A-Za-z0-9·-]+)"
)
_TONE_MARKS = {
    "a": "āáǎà", "e": "ēéěè", "i": "īíǐì", "o": "ōóǒò",
    "u": "ūúǔù", "ü": "ǖǘǚǜ",
}


def _mark_syllable(syllable):
    syllable = syllable.replace("u:", "ü").replace("U:", "Ü")
    if not syllable or syllable[-1] not in "12345":
        return syllable
    tone = syllable[-1]
    body = syllable[:-1]
    if tone == "5":
        return body

    lower = body.lower()
    if "a" in lower:
        index = lower.index("a")
    elif "e" in lower:
        index = lower.index("e")
    elif "ou" in lower:
        index = lower.index("o")
    elif "iu" in lower:
        index = lower.rindex("u")
    elif "ui" in lower:
        index = lower.rindex("i")
    else:
        vowels = [i for i, char in enumerate(lower) if char in "aeiouü"]
        if not vowels:
            return body
        index = vowels[-1]

    vowel = lower[index]
    marked = _TONE_MARKS.get(vowel)
    if marked is None:
        return body
    result = body[:index] + marked[int(tone) - 1] + body[index + 1:]
    if body[0].isupper():
        result = result[0].upper() + result[1:]
    return result


def _tone_pinyin(pinyin):
    return " ".join(_mark_syllable(part) for part in pinyin.split())


def _render_definition(definition):
    parts = []
    offset = 0
    while offset < len(definition):
        candidates = [
            match for match in (
                _REF_RE.search(definition, offset),
                _REF_PAIR_RE.search(definition, offset),
            ) if match is not None
        ]
        if not candidates:
            break
        match = min(candidates, key=lambda item: (item.start(), -item.end()))
        between = definition[offset:match.start()]
        if between == ",":
            between = ", "
        parts.append(html.escape(between, quote=False))
        traditional = match.group("trad")
        simplified = match.group("simp") or traditional
        visible = html.escape(simplified, quote=False)
        if traditional != simplified:
            visible += ' <span class="traditional">(' + html.escape(traditional, quote=False) + ")</span>"
        pinyin = match.groupdict().get("pinyin")
        reading_html = (
            f' <span class="ref-reading">[{html.escape(_tone_pinyin(pinyin), quote=False)}]</span>'
            if pinyin else ""
        )
        parts.append(
            f'<a href="bword://{quote(simplified, safe="-._~")}">{visible}</a>'
            + reading_html
        )
        offset = match.end()
    parts.append(html.escape(definition[offset:], quote=False))
    return "".join(parts)


def _render_article(simplified, traditional, pinyin, definitions):
    forms = '<span class="simplified"><b>' + html.escape(simplified, quote=False) + "</b></span>"
    if traditional != simplified:
        forms += ' <span class="traditional">(' + html.escape(traditional, quote=False) + ")</span>"
    definitions_html = "".join(
        "<li>" + _render_definition(definition) + "</li>"
        for definition in definitions
        if definition.strip()
    )
    return (
        _STYLES
        + '<div class="cedict"><div class="forms">'
        + forms
        + '</div><div class="pinyin">'
        + html.escape(_tone_pinyin(pinyin), quote=False)
        + "</div><ol>"
        + definitions_html
        + "</ol></div>"
    )


class Plugin(BasePlugin):
    dictname = "CC-CEDICT (Chinese–English)"
    enumerate = False
    slob_tags = {
        TAG_LABEL: dictname,
        TAG_URI: DICTIONARY_ID,
        TAG_COPYRIGHT: (
            "CC-CEDICT, based on CEDICT © 1997, 1998 Paul Andrew Denisowski; "
            "maintained by MDBG and contributors. CC BY-SA 4.0. Source: "
            "https://www.mdbg.net/chinese/dictionary?page=cc-cedict"
        ),
        TAG_SOURCE: "https://cc-cedict.org/editor/editor.php?handler=Download",
        TAG_LICENSE_NAME: "Creative Commons Attribution-ShareAlike 4.0 International",
        TAG_LICENSE_URL: "https://creativecommons.org/licenses/by-sa/4.0/",
    }

    def __init__(self, dirname, popts=None):
        super().__init__(dirname)
        self.stages["Fetcher"] = ZipFetcher(self)
        self.stages["Unzipper"] = Unzipper(self)
        self.stages["Processor"] = CedictProcessor(self)

    def get_content_type(self, word, definition):
        return "text/html; charset=utf-8"

    def post_setup(self, cursor):
        self.set_name(self.dictname, cursor=cursor)
        cursor.execute(
            "INSERT INTO raw (uri, flag) VALUES (?, ?)",
            (SOURCE_URL, FLAGS["ZIP_FETCHER"]),
        )


class CedictProcessor(Processor):
    """Render CC-CEDICT records with both headword forms and linked references."""

    def __init__(self, plugin):
        super().__init__(plugin, auto_synonyms=False)
        self._loaded = False

    def process(self):
        source = Path(self._curr_row["uri"])
        if source.name != "cedict_ts.u8" or self._loaded:
            return

        for line_number, line in enumerate(
            self._curr_row["data"].decode("utf-8").splitlines(), start=1
        ):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            match = _ENTRY_RE.fullmatch(line)
            if match is None:
                print(f"Skipping malformed CC-CEDICT line {line_number}: {line[:160]}")
                continue

            traditional, simplified, pinyin, glosses = match.groups()
            definitions = [gloss.replace(r"\/", "/") for gloss in re.split(r"(?<!\\)/", glosses)]
            definition = _render_article(simplified, traditional, pinyin, definitions)
            self.append(simplified, definition, alts=[traditional])
            if self._canceled:
                break

        self._loaded = True
