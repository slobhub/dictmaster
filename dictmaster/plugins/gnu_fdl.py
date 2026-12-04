# This file is part of dictmaster
# Copyright (C) 2026 Muntashir Al-Islam
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

import html
import os
import re
import textwrap
from collections import Counter, defaultdict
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
from dictmaster.stages.fetcher import Fetcher
from dictmaster.stages.processor import Processor
from dictmaster.util import FLAGS

SOURCE_REVISION = "2c1f072749b67128f209c939c2d17d6cb26a7215"
SOURCE_BASE = (
    "https://raw.githubusercontent.com/jiri-one/easydict/"
    f"{SOURCE_REVISION}/data/en-cs"
)
SOURCE_URL = f"{SOURCE_BASE}/en-cs.txt"
HEADER_URL = f"{SOURCE_BASE}/_header"
LICENSE_URL = f"{SOURCE_BASE}/LICENCE"

_STYLES = (
    "<style>"
    ".gfdl .head{margin:0 0 .3em}"
    ".gfdl .entry{margin:.22em 0}"
    ".gfdl .notes{font-size:.92em;opacity:.76;margin-left:.25em}"
    ".gfdl .special{margin:.12em 0 .3em 1em}"
    ".gfdl .authors{white-space:pre-wrap}"
    "</style>"
)
_REFERENCE_RE = re.compile(r"\{(cs en|cs|en)\s+([^{}]+)\}", re.IGNORECASE)


def _esc(value):
    return html.escape(value, quote=False)


def _render_special(value):
    escaped = _esc(value)

    def link(match):
        term = match.group(2).strip()
        href = quote(term, safe="-._~")
        return f'<a href="bword://{href}">{_esc(term)}</a>'

    return _REFERENCE_RE.sub(link, escaped)


def _license_notice(header, authors):
    author_list = "\n".join(textwrap.wrap(", ".join(authors), width=72))
    notice = header.decode("utf-8").splitlines()
    notice = "\n".join(line[1:].strip() if line.startswith("#") else line for line in notice)
    notice = notice.replace("@@@YEAR@@@", "2021")
    notice = notice.replace("@@@DATE@@@", "2026-12-03")
    notice = notice.replace("@@@AUTHORS@@@", author_list)
    modifications = (
        "Copyright (c) 2020–2026 Jiří Němec and the contributors of EasyDict,\n"
        "https://github.com/jiri-one/easydict (modifications).\n"
        "Copyright (c) 2026 Muntashir Al-Islam (SLOB conversion)."
    )
    position = notice.index("Permission is granted")
    return (notice[:position] + modifications + "\n" + notice[position:]).strip()


class GnuFdlProcessor(Processor):
    def __init__(self, plugin):
        super().__init__(plugin, auto_synonyms=False)
        self._loaded = False

    def process(self):
        if self._loaded or not self._curr_row["uri"].endswith("/en-cs.txt"):
            return

        resources = {
            row["uri"]: row["data"]
            for row in self._c.execute(
                "SELECT uri, data FROM raw WHERE data IS NOT NULL"
            )
        }
        header = resources.get(HEADER_URL)
        license_text = resources.get(LICENSE_URL)
        if header is None or license_text is None:
            raise ValueError("The GNU/FDL dictionary header or license was not fetched")

        entries = defaultdict(list)
        authors = Counter()
        line_count = 0
        for line_number, line in enumerate(
            self._curr_row["data"].decode("utf-8").splitlines(), 1
        ):
            if not line or line.startswith("#"):
                continue
            fields = line.split("\t")
            if len(fields) != 5:
                raise ValueError(
                    f"Invalid GNU/FDL record at line {line_number}: expected 5 tab-separated columns"
                )
            english, czech, notes, special, author = fields
            if not english or not czech:
                continue
            headword, translation = (
                (english, czech) if self.plugin.direction == "en-cs" else (czech, english)
            )
            entries[headword].append((translation, notes, special))
            for name in author.split("; "):
                if name.strip():
                    authors[name.strip()] += 1
            line_count += 1
            if self._canceled:
                return

        if not line_count:
            raise ValueError("The GNU/FDL source contained no translated records")

        for headword, translations in entries.items():
            body = [
                _STYLES,
                '<div class="gfdl"><div class="head"><b>',
                _esc(headword),
                "</b></div>",
            ]
            seen = set()
            for translation, notes, special in translations:
                row = (translation, notes, special)
                if row in seen:
                    continue
                seen.add(row)
                body.append('<div class="entry">' + _esc(translation))
                if notes:
                    body.append('<span class="notes">' + _esc(notes) + '</span>')
                if special:
                    body.append('<div class="special">' + _render_special(special) + '</div>')
                body.append('</div>')
            body.append('</div>')
            self.append(headword, "".join(body))

        authors_sorted = sorted(authors, key=lambda name: (-authors[name], name))
        notice = _license_notice(
            header, authors_sorted + ["Muntashir Al-Islam (SLOB conversion)"]
        )
        self.append("GNU FDL copyright and attribution notice", _STYLES + "<pre>" + _esc(notice) + "</pre>")
        self.append(
            "GNU Free Documentation License",
            _STYLES + "<pre>" + _esc(license_text.decode("utf-8")) + "</pre>",
        )
        self._loaded = True



POPTS_DEFAULT = ["en-cs"]
DIRECTIONS = {
    "en-cs": {
        "label": "GNU/FDL English–Czech Dictionary",
        "dictionary_id": "dev.muntashir.dictionary.gnu-fdl.en-cs",
    },
    "cs-en": {
        "label": "GNU/FDL Czech–English Dictionary",
        "dictionary_id": "dev.muntashir.dictionary.gnu-fdl.cs-en",
    },
}


class Plugin(BasePlugin):
    enumerate = False

    def __init__(self, dirname, popts=POPTS_DEFAULT):
        if len(popts) != 1 or popts[0] not in DIRECTIONS:
            raise ValueError("GNU/FDL direction must be en-cs or cs-en")
        self.direction = popts[0]
        self.direction_info = DIRECTIONS[self.direction]
        self.dictname = self.direction_info["label"]
        self.slob_tags = {
            TAG_LABEL: self.dictname,
            TAG_URI: self.direction_info["dictionary_id"],
            TAG_COPYRIGHT: (
                "Svobodný anglicko-český slovník (GNU/FDL English–Czech "
                "Dictionary), copyright © 2001–2003 Milan Svoboda and "
                "contributors; later modifications © 2020–2026 Jiří Němec "
                "and EasyDict contributors. Distributed under GNU Free "
                "Documentation License 1.1 or later. The complete license and "
                "attribution notice are included as entries."
            ),
            TAG_SOURCE: "https://github.com/jiri-one/easydict/tree/main/data/en-cs",
            TAG_LICENSE_NAME: "GNU Free Documentation License 1.1 or later",
            TAG_LICENSE_URL: "https://www.gnu.org/licenses/old-licenses/fdl-1.1.html",
        }
        super().__init__(os.path.join(dirname, self.direction))
        self.stages["Fetcher"] = Fetcher(self)
        self.stages["Processor"] = GnuFdlProcessor(self)

    def post_setup(self, cursor):
        self.set_name(self.dictname, cursor=cursor)
        cursor.executemany(
            "INSERT INTO raw (uri, flag) VALUES (?, ?)",
            [
                (url, FLAGS["RAW_FETCHER"])
                for url in (SOURCE_URL, HEADER_URL, LICENSE_URL)
            ],
        )
