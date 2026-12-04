# This file is part of dictmaster
# Copyright (C) 2026 Muntashir Al-Islam
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

import html
import re
from collections import OrderedDict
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

SOURCE_URL = (
    "https://github.com/gugray/HanDeDict/archive/"
    "284ace0984807bbb094613080c60aa7f3db934e6.zip"
)
DICTIONARY_ID = "dev.muntashir.dictionary.handedict.zh-de"
_ENTRY_RE = re.compile(r"^(.+?) +(.+?) +\[([^\]]+)\] +/(.*)/$")
_HAN = r"\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3005\u3007\u303b"
_REF_RE = re.compile(
    rf"(?P<trad>[{_HAN}A-Za-z0-9·-]+)"
    rf"(?:\|(?P<simp>[{_HAN}A-Za-z0-9·-]+))?"
    r"\[(?P<pinyin>[a-zA-ZüÜ:0-9 ]+)\]"
)
_REF_PAIR_RE = re.compile(
    rf"(?P<trad>[{_HAN}A-Za-z0-9·-]+)"
    rf"\|(?P<simp>[{_HAN}A-Za-z0-9·-]+)"
)

_STYLES = (
    "<style>"
    ".handedict p{margin:.35em 0}"
    ".handedict .forms{font-size:1.1em}"
    ".handedict .traditional{opacity:.75}"
    ".handedict .pinyin{font-style:italic;opacity:.78;margin:.12em 0 .3em}"
    ".handedict ol{margin:.25em 0;padding-left:1.5em}"
    ".handedict li{margin:.16em 0}"
    ".handedict .ref-reading{font-size:.9em;opacity:.75}"
    "</style>"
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
    if vowel not in _TONE_MARKS:
        return body
    result = body[:index] + _TONE_MARKS[vowel][int(tone) - 1] + body[index + 1:]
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
        reading = (
            f' <span class="ref-reading">[{html.escape(_tone_pinyin(pinyin), quote=False)}]</span>'
            if pinyin else ""
        )
        parts.append(f'<a href="bword://{quote(simplified, safe="-._~")}">{visible}</a>' + reading)
        offset = match.end()
    parts.append(html.escape(definition[offset:], quote=False))
    return "".join(parts)


def _definitions(glosses):
    return [
        item.replace(r"\/", "/").strip()
        for item in re.split(r"(?<!\\)/", glosses)
        if item.strip()
    ]


def _render_article(simplified, senses):
    forms = '<span class="simplified"><b>' + html.escape(simplified, quote=False) + "</b></span>"
    traditional = list(dict.fromkeys(record[0] for record in senses if record[0] != simplified))
    if traditional:
        forms += ' <span class="traditional">(' + html.escape("; ".join(traditional), quote=False) + ")</span>"

    groups = OrderedDict()
    for trad, pinyin, definition in senses:
        groups.setdefault((trad, pinyin), []).append(definition)

    body = []
    for (_trad, pinyin), definitions in groups.items():
        body.append('<div class="pinyin">' + html.escape(_tone_pinyin(pinyin), quote=False) + "</div><ol>")
        body.extend("<li>" + _render_definition(definition) + "</li>" for definition in definitions)
        body.append("</ol>")
    return _STYLES + '<div class="handedict"><div class="forms">' + forms + "</div>" + "".join(body) + "</div>"


class Plugin(BasePlugin):
    dictname = "HanDeDict (Chinese–German)"
    enumerate = False
    slob_tags = {
        TAG_LABEL: dictname,
        TAG_URI: DICTIONARY_ID,
        TAG_COPYRIGHT: (
            "HanDeDict contributors, as identified in the source revision history; "
            "published by Gábor L. Ugray. Licensed under Creative Commons "
            "Attribution-ShareAlike 3.0 Unported. Source: https://handedict.zydeo.net/en/download"
        ),
        TAG_SOURCE: "https://handedict.zydeo.net/en/download",
        TAG_LICENSE_NAME: "Creative Commons Attribution-ShareAlike 3.0 Unported",
        TAG_LICENSE_URL: "https://creativecommons.org/licenses/by-sa/3.0/",
    }

    def __init__(self, dirname, popts=None):
        super().__init__(dirname)
        self.stages["Fetcher"] = ZipFetcher(self)
        self.stages["Unzipper"] = Unzipper(self)
        self.stages["Processor"] = HanDeDictProcessor(self)

    def get_content_type(self, word, definition):
        return "text/html; charset=utf-8"

    def post_setup(self, cursor):
        self.set_name(self.dictname, cursor=cursor)
        cursor.execute(
            "INSERT INTO raw (uri, flag) VALUES (?, ?)",
            (SOURCE_URL, FLAGS["ZIP_FETCHER"]),
        )


class HanDeDictProcessor(Processor):
    """Read current HanDeDict records, skipping archived legacy snapshots."""

    def __init__(self, plugin):
        super().__init__(plugin, auto_synonyms=False)
        self._loaded = False

    def process(self):
        source = Path(self._curr_row["uri"])
        if source.name != "handedict.u8" or "legacy" in {parent.name for parent in source.parents} or self._loaded:
            return

        records = OrderedDict()
        for line_number, line in enumerate(self._curr_row["data"].decode("utf-8-sig").splitlines(), start=1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            match = _ENTRY_RE.fullmatch(line)
            if match is None:
                print(f"Skipping malformed HanDeDict line {line_number}: {line[:160]}")
                continue
            traditional, simplified, pinyin, glosses = match.groups()
            records.setdefault(simplified, []).extend(
                (traditional, pinyin, definition)
                for definition in _definitions(glosses)
            )

        for simplified, senses in records.items():
            traditional = list(dict.fromkeys(record[0] for record in senses))
            self.append(
                simplified,
                _render_article(simplified, senses),
                alts=traditional,
            )
            if self._canceled:
                break
        self._loaded = True
