# This file is part of dictmaster
# Copyright (C) 2026 Muntashir Al-Islam
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

import html
import io
import re
import tarfile
import tempfile
from pathlib import Path

from lxml import html as lxml_html

from dictmaster.plugin import BasePlugin
from dictmaster.slob_tags import (
    TAG_COPYRIGHT,
    TAG_LABEL,
    TAG_LICENSE_NAME,
    TAG_SOURCE,
    TAG_URI,
)
from dictmaster.stages.fetcher import Fetcher
from dictmaster.stages.processor import Processor
from dictmaster.util import FLAGS

SOURCE_URL = (
    "https://archive.ubuntu.com/ubuntu/pool/main/d/dict-moby-thesaurus/"
    "dict-moby-thesaurus_1.0-6.4_all.deb"
)
DICTIONARY_ID = "dev.muntashir.dictionary.moby-thesaurus.en"
_HEADWORD_PREFIX = re.compile(
    r'^\s*([0-9]+) Moby Thesaurus words for "(.*?)":<br\s*/>\s*',
    re.IGNORECASE,
)
_METADATA_TERMS = {
    "00-database-info",
    "00-database-short",
    "00-database-url",
}


def _deb_data_archive(package):
    """Return the data.tar member from a Debian ar package."""
    if not package.startswith(b"!<arch>\n"):
        raise ValueError("Moby source is not a Debian package")

    offset = 8
    while offset < len(package):
        header = package[offset:offset + 60]
        if len(header) != 60 or header[58:60] != b"`\n":
            raise ValueError("Moby Debian package has an invalid ar header")
        try:
            size = int(header[48:58].decode("ascii").strip())
        except ValueError as error:
            raise ValueError("Moby Debian package has an invalid member size") from error
        start = offset + 60
        end = start + size
        if end > len(package):
            raise ValueError("Moby Debian package is truncated")
        name = header[:16].decode("ascii", "replace").strip().rstrip("/")
        if name.startswith("data.tar"):
            return package[start:end]
        offset = end + (size % 2)

    raise ValueError("Moby Debian package has no data archive")


def _read_dict_files(data_archive):
    """Read the DICT index and compressed data without extracting paths."""
    with tarfile.open(fileobj=io.BytesIO(data_archive), mode="r:*") as archive:
        index_member = data_member = None
        for member in archive:
            name = member.name.removeprefix("./").lstrip("/")
            if name == "usr/share/dictd/moby-thesaurus.index":
                index_member = member
            elif name == "usr/share/dictd/moby-thesaurus.dict.dz":
                data_member = member
        if index_member is None or data_member is None:
            raise ValueError("Moby package is missing its DICT index or data file")
        index_stream = archive.extractfile(index_member)
        data_stream = archive.extractfile(data_member)
        if index_stream is None or data_stream is None:
            raise ValueError("Could not read Moby DICT files")
        return index_stream.read(), data_stream.read()


def _clean_html_fragment(fragment):
    """Collapse DICT line wrapping while retaining safe links and markup."""
    parent = lxml_html.fragment_fromstring(fragment, create_parent="div")
    for line_break in parent.xpath(".//br"):
        line_break.drop_tag()
    for element in parent.iter():
        if element.text:
            element.text = re.sub(r"\s+", " ", element.text)
        if element.tail:
            element.tail = re.sub(r"\s+", " ", element.tail)

    pieces = [html.escape(parent.text, quote=False)] if parent.text else []
    pieces.extend(
        lxml_html.tostring(child, encoding="unicode", method="html")
        for child in parent
    )
    return "".join(pieces).strip()


class Plugin(BasePlugin):
    dictname = "Moby Thesaurus II"
    enumerate = False
    slob_tags = {
        TAG_LABEL: dictname,
        TAG_URI: DICTIONARY_ID,
        TAG_COPYRIGHT: (
            "Moby Thesaurus II by Grady Ward, edition 1.0. Public domain material "
            "by grant from the author, January 2001. Source: Project Gutenberg "
            "eBook 3202."
        ),
        TAG_SOURCE: "https://www.gutenberg.org/ebooks/3202",
        TAG_LICENSE_NAME: "Public domain material by grant from the author",
    }

    def __init__(self, dirname, popts=None):
        super().__init__(dirname)
        self.stages["Fetcher"] = Fetcher(self)
        self.stages["Processor"] = MobyProcessor(self)

    def get_content_type(self, word, definition):
        return "text/html; charset=utf-8"

    def post_setup(self, cursor):
        self.set_name(self.dictname, cursor=cursor)
        cursor.execute(
            "INSERT INTO raw (uri, flag) VALUES (?, ?)",
            (SOURCE_URL, FLAGS["RAW_FETCHER"]),
        )


class MobyProcessor(Processor):
    """Convert DICT records into entries with visible headwords."""

    def __init__(self, plugin):
        super().__init__(plugin, auto_synonyms=False)
        self._loaded = False

    def process(self):
        if self._loaded:
            return

        index_data, compressed_data = _read_dict_files(
            _deb_data_archive(self._curr_row["data"])
        )

        from pyglossary.glossary_v2 import Glossary
        from pyglossary.plugins.dict_org.reader import Reader

        if not Glossary.plugins:
            Glossary.init()

        with tempfile.TemporaryDirectory(prefix="dictmaster-moby-") as temp_dir:
            index_path = Path(temp_dir) / "moby-thesaurus.index"
            data_path = Path(temp_dir) / "moby-thesaurus.dict.dz"
            index_path.write_bytes(index_data)
            data_path.write_bytes(compressed_data)

            glossary = Glossary()
            reader = Reader(glossary)
            reader.open(str(index_path))
            try:
                for entry in reader:
                    term = entry.s_word.strip()
                    if not term or term.casefold() in _METADATA_TERMS:
                        continue

                    sections = re.split(
                        r"(?:<br\s*/>\s*)*<hr\s*/?>\s*(?:<br\s*/>\s*)*",
                        entry.defi,
                        flags=re.IGNORECASE,
                    )
                    synonym_groups = []
                    for section in sections:
                        if not section.strip():
                            continue
                        match = _HEADWORD_PREFIX.match(section)
                        if not match or match.group(2).casefold() != term.casefold():
                            raise ValueError(
                                f"Unexpected Moby definition header for {term!r}"
                            )
                        synonyms = _clean_html_fragment(section[match.end():])
                        if synonyms:
                            synonym_groups.append(synonyms)
                    if not synonym_groups:
                        continue

                    definition = (
                        '<div style="margin-bottom:.3em"><b>'
                        + html.escape(term, quote=False)
                        + "</b></div>"
                    )
                    if len(synonym_groups) == 1:
                        definition += "<div>" + synonym_groups[0] + "</div>"
                    else:
                        definition += '<ol style="margin-top:.2em">' + "".join(
                            "<li>" + group + "</li>" for group in synonym_groups
                        ) + "</ol>"
                    self.append(term, definition)
                    if self._canceled:
                        break
            finally:
                reader.close()

        self._loaded = True
