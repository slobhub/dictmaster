# This file is part of dictmaster
# Copyright (C) 2018 Thomas Vogt
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

from pathlib import Path
import re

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
    "https://www.ebooksgratuits.com/stardict/"
    "stardict-dico_result_38.xdxf-2.4.2.tar.bz2"
)
DICTIONARY_ID = "dev.muntashir.dictionary.academie.fr-1935"
DICTIONARY_NAME = "Dictionnaire de l’Académie française (8e édition, 1935)"

SEE_REFERENCE_BREAK_RE = re.compile(
    r"""(?is)\b(voyez)\s*<br\s*/?>\s*(<a\b[^>]*class=["']kref["'][^>]*>.*?</a>)"""
)


class Plugin(BasePlugin):
    def __init__(self, dirname, popts=None):
        self.dictname = DICTIONARY_NAME
        self.slob_tags = {
            TAG_LABEL: self.dictname,
            TAG_URI: DICTIONARY_ID,
            TAG_COPYRIGHT: (
                "Dictionnaire de l’Académie française, 8e édition (1932–1935), "
                "texte du domaine public. StarDict conversion by C. Durville, "
                "based on the digitization by Ebooks libres et gratuits."
            ),
            TAG_SOURCE: "https://www.ebooksgratuits.com/details.php?book=1609",
            TAG_LICENSE_NAME: "Public domain text; Ebooks libres et gratuits permits non-commercial use",
            TAG_LICENSE_URL: "https://www.ebooksgratuits.com/",
        }
        super().__init__(dirname)
        self.stages["Fetcher"] = ZipFetcher(self)
        self.stages["Unzipper"] = AcadfranUnzipper(self)
        self.stages["Processor"] = AcadfranProcessor(self)

    def post_setup(self, cursor):
        self.set_name(self.dictname, cursor=cursor)
        cursor.execute(
            "INSERT INTO raw (uri, flag) VALUES (?, ?)",
            (SOURCE_URL, FLAGS["ZIP_FETCHER"]),
        )


class AcadfranUnzipper(Unzipper):
    _extensions = {".ifo", ".idx", ".syn", ".dz"}

    def zfile_filter(self, filename):
        return Path(filename).suffix.casefold() in self._extensions


class AcadfranProcessor(Processor):
    def __init__(self, plugin):
        super().__init__(plugin, auto_synonyms=False)
        self._loaded = False

    def process(self):
        source = Path(self._curr_row["uri"])
        if source.suffix.casefold() != ".ifo" or self._loaded:
            return

        from pyglossary.glossary import Glossary

        if not Glossary.plugins:
            Glossary.init()
        glossary = Glossary()
        glossary.read(str(source), format="Stardict", progressbar=False)

        for entry in glossary._data:
            if entry.isData():
                continue

            terms = entry.l_word
            if isinstance(terms, str):
                terms = [terms]
            if not terms or not terms[0]:
                continue

            definition = entry.defi
            if isinstance(definition, bytes):
                definition = definition.decode("utf-8", errors="replace")
            if not definition:
                continue
            definition = SEE_REFERENCE_BREAK_RE.sub(r"\1 \2", definition)

            content_type = (
                "text/html; charset=utf-8"
                if entry.defiFormat in ("h", "html", "x")
                else "text/plain; charset=utf-8"
            )
            self.append(
                terms[0],
                definition,
                alts=terms[1:],
                content_type=content_type,
            )

        self._loaded = True
