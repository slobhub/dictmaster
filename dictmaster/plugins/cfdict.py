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

from dictmaster.plugin import BasePlugin
from dictmaster.slob_tags import (
    TAG_COPYRIGHT,
    TAG_LABEL,
    TAG_LICENSE_NAME,
    TAG_LICENSE_URL,
    TAG_SOURCE,
    TAG_URI,
)
from dictmaster.stages.fetcher import Fetcher
from dictmaster.stages.processor import Processor
from dictmaster.util import FLAGS

SOURCE_URL = "https://chine.in/assets/cfdict/cfdict.u8"
DICTIONARY_ID = "dev.muntashir.dictionary.cfdict.zh-fr"
_ENTRY_RE = re.compile(r"^(.+?) +(.+?) +\[([^\]]+)\] +/(.*)/$")

_STYLES = (
    "<style>"
    ".cfdict p{margin:.3em 0}"
    ".cfdict .forms{font-size:1.1em}"
    ".cfdict .traditional{opacity:.75}"
    ".cfdict .pinyin{font-style:italic;opacity:.78;margin:.12em 0 .3em}"
    ".cfdict ol{margin:.25em 0;padding-left:1.5em}"
    ".cfdict li{margin:.16em 0}"
    "</style>"
)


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

    marks = {"a": "āáǎà", "e": "ēéěè", "i": "īíǐì", "o": "ōóǒò", "u": "ūúǔù", "ü": "ǖǘǚǜ"}
    vowel = lower[index]
    if vowel not in marks:
        return body
    result = body[:index] + marks[vowel][int(tone) - 1] + body[index + 1:]
    if body[0].isupper():
        result = result[0].upper() + result[1:]
    return result


def _tone_pinyin(pinyin):
    return " ".join(_mark_syllable(part) for part in pinyin.split())


def _definitions(glosses):
    return [item.replace(r"\/", "/").strip() for item in re.split(r"(?<!\\)/", glosses) if item.strip()]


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
        body.extend("<li>" + html.escape(definition, quote=False) + "</li>" for definition in definitions)
        body.append("</ol>")
    return _STYLES + '<div class="cfdict"><div class="forms">' + forms + "</div>" + "".join(body) + "</div>"


class Plugin(BasePlugin):
    dictname = "CFDICT (Chinese–French)"
    enumerate = False
    slob_tags = {
        TAG_LABEL: dictname,
        TAG_URI: DICTIONARY_ID,
        TAG_COPYRIGHT: (
            "CFDICT, founded by David Houstin and maintained by Chine Informations "
            "and contributors. Licensed under Creative Commons Attribution-ShareAlike 3.0 Unported. "
            "Source: https://chine.in/mandarin/dictionnaire/CFDICT/"
        ),
        TAG_SOURCE: "https://chine.in/mandarin/dictionnaire/CFDICT/",
        TAG_LICENSE_NAME: "Creative Commons Attribution-ShareAlike 3.0 Unported",
        TAG_LICENSE_URL: "https://creativecommons.org/licenses/by-sa/3.0/",
    }

    def __init__(self, dirname, popts=None):
        super().__init__(dirname)
        self.stages["Fetcher"] = Fetcher(self)
        self.stages["Processor"] = CfdictProcessor(self)

    def get_content_type(self, word, definition):
        return "text/html; charset=utf-8"

    def post_setup(self, cursor):
        self.set_name(self.dictname, cursor=cursor)
        cursor.execute(
            "INSERT INTO raw (uri, flag) VALUES (?, ?)",
            (SOURCE_URL, FLAGS["RAW_FETCHER"]),
        )


class CfdictProcessor(Processor):
    """Render CFDICT EDICT2 records, grouping senses under each headword."""

    def __init__(self, plugin):
        super().__init__(plugin, auto_synonyms=False)
        self._loaded = False

    def process(self):
        if self._loaded:
            return

        records = OrderedDict()
        lines = self._curr_row["data"].decode("utf-8").splitlines()
        line_index = 0
        while line_index < len(lines):
            line_number = line_index + 1
            line = lines[line_index].strip()
            line_index += 1
            if not line or line.startswith("#"):
                continue

            match = _ENTRY_RE.fullmatch(line)
            # A few records wrap a slash-delimited gloss onto continuation
            # lines. Join those lines while they begin with the next gloss
            # separator, keeping the source record intact.
            if match is None and re.match(r"^.+? +.+? +\[[^]]+\] +/", line):
                while line_index < len(lines) and not line.endswith("/"):
                    continuation = lines[line_index].strip()
                    if not continuation.startswith("/"):
                        break
                    line += continuation
                    line_index += 1
                match = _ENTRY_RE.fullmatch(line)

            if match is None:
                print(f"Skipping malformed CFDICT line {line_number}: {line[:160]}")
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
