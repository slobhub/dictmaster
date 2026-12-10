# This file is part of dictmaster
# Copyright (C) 2026 Muntashir Al-Islam
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

import html
import struct
from pathlib import Path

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

VERSION = "1.3.5"
SOURCE_URL = (
    "https://github.com/open-greek/lemma/releases/download/"
    f"v{VERSION}/lemma_greek_en_stardict_v{VERSION}.zip"
)
DICTIONARY_ID = "dev.muntashir.dictionary.opengreek.el-en"
LICENSE_URL = "https://creativecommons.org/licenses/by-sa/4.0/"
SOURCE_REPO = "https://github.com/open-greek/lemma"

_LICENSE_TEXT = """OpenGreek Lemma is a Modern Greek–English dictionary generated from English Wiktionary data. The dictionary content is licensed under the Creative Commons Attribution-ShareAlike 4.0 International License (CC BY-SA 4.0).

Source data: English Wiktionary, provided in machine-readable form by Kaikki.org. Inflection data and Greek morphology are provided by Dilemma and its cited sources. Frequency ranking data, where used, comes from FrequencyWords (MIT License; OpenSubtitles 2018). OpenGreek Lemma combines and formats this material; this SLOB was converted from its StarDict release by dictmaster.

Attribution and source links:
OpenGreek Lemma: https://github.com/open-greek/lemma
English Wiktionary: https://en.wiktionary.org/wiki/Wiktionary:Main_Page
Kaikki.org: https://kaikki.org/dictionary/Greek/
Dilemma: https://github.com/open-greek/dilemma
FrequencyWords: https://github.com/hermitdave/FrequencyWords (MIT license: https://github.com/hermitdave/FrequencyWords/blob/master/LICENSE)
CC BY-SA 4.0: https://creativecommons.org/licenses/by-sa/4.0/

FrequencyWords frequency data is Copyright (c) 2016 Hermit Dave and is licensed under the MIT License. License text: https://github.com/hermitdave/FrequencyWords/blob/master/LICENSE"""


def _parse_ifo(path):
    metadata = {}
    with path.open("r", encoding="utf-8") as source:
        header = source.readline().rstrip("\r\n")
        if header != "StarDict's dict ifo file":
            raise ValueError(f"Invalid StarDict .ifo header in {path.name}")
        for line in source:
            line = line.rstrip("\r\n")
            if not line or "=" not in line:
                continue
            key, value = line.split("=", 1)
            metadata[key] = value
    if metadata.get("version") != "2.4.2":
        raise ValueError(f"Unsupported StarDict version: {metadata.get('version')!r}")
    if metadata.get("sametypesequence") != "h":
        raise ValueError("OpenGreek bundle must declare HTML entries (sametypesequence=h)")
    return metadata


def _parse_idx(data):
    """Read StarDict .idx records as (headword, byte offset, byte size)."""
    entries = []
    offset = 0
    while offset < len(data):
        end = data.find(b"\0", offset)
        if end < 0 or end + 9 > len(data):
            raise ValueError("Malformed or truncated StarDict .idx file")
        try:
            word = data[offset:end].decode("utf-8")
        except UnicodeDecodeError as error:
            raise ValueError("StarDict .idx contains a non-UTF-8 headword") from error
        data_offset, size = struct.unpack_from(">II", data, end + 1)
        entries.append((word, data_offset, size))
        offset = end + 9
    return entries


def _parse_syn(data, entry_count):
    """Read StarDict .syn records and group aliases by .idx record number."""
    aliases = [[] for _ in range(entry_count)]
    offset = 0
    while offset < len(data):
        end = data.find(b"\0", offset)
        if end < 0 or end + 5 > len(data):
            raise ValueError("Malformed or truncated StarDict .syn file")
        try:
            alias = data[offset:end].decode("utf-8")
        except UnicodeDecodeError as error:
            raise ValueError("StarDict .syn contains a non-UTF-8 alias") from error
        target = struct.unpack_from(">I", data, end + 1)[0]
        if target >= entry_count:
            raise ValueError(f"StarDict synonym points outside .idx: {target}")
        aliases[target].append(alias)
        offset = end + 5
    return aliases


class Plugin(BasePlugin):
    dictname = "Lemma: Modern Greek to English Dictionary"
    enumerate = False
    slob_tags = {
        TAG_LABEL: dictname,
        TAG_URI: DICTIONARY_ID,
        TAG_COPYRIGHT: (
            "OpenGreek Lemma dictionary content derived from English Wiktionary, "
            "© Wiktionary contributors; CC BY-SA 4.0. Includes inflection data "
            "from Dilemma and related sources."
        ),
        TAG_SOURCE: SOURCE_REPO,
        TAG_LICENSE_NAME: (
            "CC BY-SA 4.0 (dictionary content); MIT (frequency data)"
        ),
        TAG_LICENSE_URL: LICENSE_URL,
    }

    def __init__(self, dirname, popts=None):
        super().__init__(dirname)
        self.stages["Fetcher"] = ZipFetcher(self)
        self.stages["Unzipper"] = Unzipper(self)
        self.stages["Processor"] = OpenGreekProcessor(self)

    def get_content_type(self, word, definition):
        return "text/html; charset=utf-8"

    def post_setup(self, cursor):
        self.set_name(self.dictname, cursor=cursor)
        cursor.execute(
            "INSERT INTO raw (uri, flag) VALUES (?, ?)",
            (SOURCE_URL, FLAGS["ZIP_FETCHER"]),
        )


class OpenGreekProcessor(Processor):
    """Convert the release StarDict files without altering its HTML or aliases."""

    def __init__(self, plugin):
        super().__init__(plugin, auto_synonyms=False)
        self._loaded = False

    def process(self):
        source = Path(self._curr_row["uri"])
        if source.suffix != ".ifo" or self._loaded:
            return

        metadata = _parse_ifo(source)
        stem = source.stem
        idx_path = source.parent / f"{stem}.idx"
        dict_path = source.parent / f"{stem}.dict"
        syn_path = source.parent / f"{stem}.syn"
        for path in (idx_path, dict_path, syn_path):
            if not path.is_file():
                raise ValueError(f"OpenGreek StarDict bundle is missing {path.name}")

        entries = _parse_idx(idx_path.read_bytes())
        aliases = _parse_syn(syn_path.read_bytes(), len(entries))
        if int(metadata.get("wordcount", -1)) != len(entries):
            raise ValueError("OpenGreek .ifo wordcount does not match its .idx file")
        if int(metadata.get("synwordcount", -1)) != sum(map(len, aliases)):
            raise ValueError("OpenGreek .ifo synwordcount does not match its .syn file")

        dictionary = dict_path.read_bytes()
        license_entry_added = False
        for index, (word, offset, size) in enumerate(entries):
            end = offset + size
            if end > len(dictionary):
                raise ValueError(f"StarDict .idx record for {word!r} exceeds .dict size")
            try:
                content = dictionary[offset:end].decode("utf-8")
            except UnicodeDecodeError as error:
                raise ValueError(f"StarDict entry {word!r} is not UTF-8 HTML") from error
            self.append(word, content, alts=aliases[index])
            if self._canceled:
                break

        if not self._canceled:
            self.append(
                "Lemma: Modern Greek to English Dictionary License",
                "<b>Lemma: Modern Greek to English Dictionary License and Attribution</b><br/><p>"
                + html.escape(_LICENSE_TEXT, quote=False).replace("\n\n", "</p><p>")
                + "</p>",
            )
            license_entry_added = True

        self._loaded = license_entry_added or self._canceled
