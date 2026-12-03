# This file is part of dictmaster
# Copyright (C) 2018 Thomas Vogt
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.

import logging
from pathlib import Path

from pyquery import PyQuery as pq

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
    "https://github.com/Tekl/openthesaurus-deutsch/releases/download/"
    "v2026.03.07/OpenThesaurus_Deutsch_dictionaryfile.zip"
)


class Plugin(BasePlugin):
    def __init__(self, dirname, popts=None):
        self.dictname = "OpenThesaurus (German)"
        self.slob_tags = {
            TAG_LABEL: self.dictname,
            TAG_URI: "dev.muntashir.dictionary.openthesaurus.de",
            TAG_COPYRIGHT: (
                "Dictionary content © 2003–2025 Daniel Naber, based on "
                "OpenThesaurus.de; distributed in OpenThesaurus Deutsch "
                "v2026.03.07 by Wolfgang Kreutz and Daniel Naber."
            ),
            TAG_SOURCE: "https://www.openthesaurus.de/",
            TAG_LICENSE_NAME: "GNU LGPL or Creative Commons Attribution-ShareAlike 4.0",
            TAG_LICENSE_URL: "https://www.openthesaurus.de/about/index",
        }
        super().__init__(dirname)
        self.stages["Fetcher"] = ZipFetcher(self)
        self.stages["Unzipper"] = Unzipper(self)
        self.stages["Processor"] = OpenThesaurusProcessor(self)

    def post_setup(self, cursor):
        self.set_name(self.dictname, cursor=cursor)
        cursor.execute(
            "INSERT INTO raw (uri, flag) VALUES (?, ?)",
            (SOURCE_URL, FLAGS["ZIP_FETCHER"]),
        )


class OpenThesaurusProcessor(Processor):
    """Read the Apple Dictionary package and omit its repeated footer."""

    def __init__(self, plugin):
        super().__init__(plugin, auto_synonyms=False)
        self._loaded = False

    def process(self):
        source_file = Path(self._curr_row["uri"])
        if source_file.name != "Body.data" or self._loaded:
            return

        package = next(
            (parent for parent in source_file.parents if parent.name.endswith(".dictionary")),
            None,
        )
        if package is None:
            raise ValueError(f"Could not find Apple Dictionary package for {source_file}")

        from pyglossary.glossary import Glossary

        if not Glossary.plugins:
            Glossary.init()

        logging.getLogger("pyglossary").setLevel(logging.ERROR)
        glossary = Glossary()
        glossary.read(str(package), format="AppleDictBin", progressbar=False)

        for entry in glossary._data:
            if entry.isData():
                filename = entry.getFileName()
                if filename:
                    self.append(filename, entry.data, content_type=self._resource_type(filename))
                continue

            terms = entry.l_word
            if isinstance(terms, str):
                terms = [terms]
            if not terms:
                continue

            definition = entry.defi
            if isinstance(definition, bytes):
                definition = definition.decode("utf-8", errors="replace")
            if entry.defiFormat in ("h", "html"):
                document = pq(definition)
                document("div.c").remove()
                definition = document.outerHtml()
            self.append(terms[0], definition, alts=terms[1:])

        self._loaded = True

    @staticmethod
    def _resource_type(filename):
        extension = Path(filename).suffix.lower()
        return {
            ".css": "text/css",
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".gif": "image/gif",
            ".svg": "image/svg+xml",
        }.get(extension, "application/octet-stream")
