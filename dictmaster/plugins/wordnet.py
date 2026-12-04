# This file is part of dictmaster
# Copyright (C) 2026 Muntashir Al-Islam
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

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

SOURCE_URL = "https://en-word.net/static/english-wordnet-2025.zip"
DICTIONARY_ID = "dev.muntashir.dictionary.wordnet.en"

_WORDNET_LICENSE = """Open English WordNet 2025 is copyright 2019-present by the Open English WordNet Team and is licensed under the Creative Commons Attribution 4.0 International License (CC BY 4.0). Attribute the Open English WordNet Team and link to https://github.com/globalwordnet/english-wordnet. This release was converted from GWA XML to the WNDB format for processing by dictmaster.

This resource is derived from Princeton WordNet 3.1. The following notice and disclaimer from the Princeton WordNet license must be retained on all copies, including modified versions:

Permission to use, copy, modify and distribute this software and database and its documentation for any purpose and without fee or royalty is hereby granted, provided that you agree to comply with the following copyright notice and statements, including the disclaimer, and that the same appear on all copies of the software, database and documentation, including modifications that you make for internal use or for distribution.

WordNet 3.1 Copyright 2011 by Princeton University. All rights reserved.

THIS SOFTWARE AND DATABASE IS PROVIDED \"AS IS\" AND PRINCETON UNIVERSITY MAKES NO REPRESENTATIONS OR WARRANTIES, EXPRESS OR IMPLIED. BY WAY OF EXAMPLE, BUT NOT LIMITATION, PRINCETON UNIVERSITY MAKES NO REPRESENTATIONS OR WARRANTIES OF MERCHANTABILITY OR FITNESS FOR ANY PARTICULAR PURPOSE OR THAT THE USE OF THE LICENSED SOFTWARE, DATABASE OR DOCUMENTATION WILL NOT INFRINGE ANY THIRD PARTY PATENTS, COPYRIGHTS, TRADEMARKS OR OTHER RIGHTS.

The name of Princeton University or Princeton may not be used in advertising or publicity pertaining to distribution of the software and/or database. Title to copyright in this software, database and any associated documentation shall at all times remain with Princeton University and LICENSEE agrees to preserve same.

CC BY 4.0 license: https://creativecommons.org/licenses/by/4.0/
Open English WordNet 2025 source and license: https://github.com/globalwordnet/english-wordnet/tree/2025-edition"""


class Plugin(BasePlugin):
    dictname = "Open English WordNet"
    enumerate = False
    slob_tags = {
        TAG_LABEL: dictname,
        TAG_URI: DICTIONARY_ID,
        TAG_COPYRIGHT: (
            'Open English WordNet 2025, copyright 2019-present by the Open '
            'English WordNet Team, licensed under CC BY 4.0. Derived from '
            'Princeton WordNet 3.1, copyright 2011 by Princeton University. '
            'Attribution and the complete license notices are included in the '
            '<a href="Open English WordNet 2025 License">license entry</a>.'
        ),
        TAG_SOURCE: "https://github.com/globalwordnet/english-wordnet/releases/tag/2025-edition",
        TAG_LICENSE_NAME: "CC BY 4.0 and Princeton WordNet License",
        TAG_LICENSE_URL: "https://github.com/globalwordnet/english-wordnet/blob/2025-edition/LICENSE.md",
    }

    def __init__(self, dirname, popts=None):
        super().__init__(dirname)
        self.stages["Fetcher"] = ZipFetcher(self)
        self.stages["Unzipper"] = Unzipper(self)
        self.stages["Processor"] = WordNetProcessor(self)

    def get_content_type(self, word, definition):
        return "text/html; charset=utf-8"

    def post_setup(self, cursor):
        self.set_name(self.dictname, cursor=cursor)
        cursor.execute(
            "INSERT INTO raw (uri, flag) VALUES (?, ?)",
            (SOURCE_URL, FLAGS["ZIP_FETCHER"]),
        )


class WordNetProcessor(Processor):
    """Convert WordNet synsets while keeping each headword in article content."""

    def __init__(self, plugin):
        super().__init__(plugin, auto_synonyms=False)
        self._loaded = False

    def process(self):
        source = Path(self._curr_row["uri"])
        if source.name != "index.noun" or self._loaded:
            return

        # PyGlossary's WordNet reader already combines senses across parts of
        # speech. Its default omits the title from the article body, so opt in.
        from pyglossary.plugins.wordnet.reader import WordNet

        wordnet = WordNet(str(source.parent), gram_color="green", word_title=True)
        wordnet.title_template = "<b>%s</b><br/>"
        wordnet.prepare()
        for word, definition in wordnet.process():
            self.append(word, definition)
            if self._canceled:
                break

        if not self._canceled:
            self.append(
                "Open English WordNet 2025 License",
                "<b>Open English WordNet 2025 License</b><br/><p>"
                + _WORDNET_LICENSE.replace("\n\n", "</p><p>")
                + "</p>",
            )
        self._loaded = True
