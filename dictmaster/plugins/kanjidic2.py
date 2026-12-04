# This file is part of dictmaster
# Copyright (C) 2026 Muntashir Al-Islam
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

import gzip
import html
import io

from lxml import etree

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

SOURCE_URL = "https://www.edrdg.org/pub/Nihongo/kanjidic2.xml.gz"
DICTIONARY_ID = "dev.muntashir.dictionary.kanjidic2.ja"
LICENSE_URL = "https://www.edrdg.org/edrdg/licence.html"
LICENSE_NAME = "EDRDG General Dictionary Licence (CC BY-SA 4.0)"


def _text(element):
    if element is None or element.text is None:
        return ""
    return element.text.strip()


def _escape(value):
    return html.escape(str(value), quote=False)


def _unique_text(elements):
    return list(dict.fromkeys(value for element in elements if (value := _text(element))))


def _render_reading_meaning(reading_meaning):
    sections = []

    for group in reading_meaning.findall("rmgroup"):
        readings = {"ja_on": [], "ja_kun": []}
        for reading in group.findall("reading"):
            reading_type = reading.get("r_type")
            value = _text(reading)
            if reading_type in readings and value and value not in readings[reading_type]:
                readings[reading_type].append(value)

        meanings = []
        for meaning in group.findall("meaning"):
            # An absent m_lang denotes the default English meaning.
            if meaning.get("m_lang") in (None, "en"):
                value = _text(meaning)
                if value and value not in meanings:
                    meanings.append(value)

        lines = []
        if readings["ja_on"]:
            lines.append(
                "<div><b>On’yomi:</b> "
                + _escape("、".join(readings["ja_on"]))
                + "</div>"
            )
        if readings["ja_kun"]:
            lines.append(
                "<div><b>Kun’yomi:</b> "
                + _escape("、".join(readings["ja_kun"]))
                + "</div>"
            )
        if meanings:
            lines.append(
                "<div><b>Meanings:</b> "
                + _escape("; ".join(meanings))
                + "</div>"
            )
        if lines:
            sections.append('<div class="reading-group">' + "".join(lines) + "</div>")

    nanori = _unique_text(reading_meaning.findall("nanori"))
    if nanori:
        sections.append(
            "<div><b>Name readings:</b> " + _escape("、".join(nanori)) + "</div>"
        )

    return "".join(sections)


def _render_entry(character):
    literal = _text(character.find("literal"))
    if not literal:
        return None, None

    details = []
    misc = character.find("misc")
    if misc is not None:
        strokes = _unique_text(misc.findall("stroke_count"))
        if strokes:
            details.append("Strokes: " + strokes[0])

        grade = _text(misc.find("grade"))
        if grade:
            if grade in {"1", "2", "3", "4", "5", "6"}:
                grade_label = "school grade " + grade
            elif grade == "8":
                grade_label = "remaining Jōyō kanji"
            elif grade in {"9", "10"}:
                grade_label = "Jinmeiyō (name-use) kanji"
            else:
                grade_label = "grade " + grade
            details.append("Grade: " + grade_label)

        frequency = _text(misc.find("freq"))
        if frequency:
            details.append("Frequency rank: " + frequency)

    radical = character.find("radical")
    if radical is not None:
        classical = next(
            (
                _text(value)
                for value in radical.findall("rad_value")
                if value.get("rad_type") == "classical" and _text(value)
            ),
            "",
        )
        if classical:
            details.append("Classical radical: " + classical)

    body = [
        "<div class='kanjidic2'>",
        "<div class='character'><b>" + _escape(literal) + "</b></div>",
    ]
    if details:
        body.append(
            '<div class="details">'
            + " · ".join(_escape(detail) for detail in details)
            + "</div>"
        )

    reading_meaning = character.find("reading_meaning")
    if reading_meaning is not None:
        body.append(_render_reading_meaning(reading_meaning))

    body.append("</div>")
    return literal, "".join(body)


class Plugin(BasePlugin):
    dictname = "KANJIDIC2 (Japanese Kanji)"
    enumerate = False
    slob_tags = {
        TAG_LABEL: dictname,
        TAG_URI: DICTIONARY_ID,
        TAG_COPYRIGHT: (
            "KANJIDIC2 data © Electronic Dictionary Research and Development "
            "Group (EDRDG). Licensed under CC BY-SA 4.0. Includes only the "
            "Japanese readings, English meanings, and core character metadata. "
            "Source and license: " + LICENSE_URL
        ),
        TAG_SOURCE: "https://www.edrdg.org/kanjidic/",
        TAG_LICENSE_NAME: LICENSE_NAME,
        TAG_LICENSE_URL: LICENSE_URL,
    }

    def __init__(self, dirname, popts=None):
        super().__init__(dirname)
        self.stages["Fetcher"] = Fetcher(self)
        self.stages["Processor"] = Kanjidic2Processor(self)

    def get_content_type(self, word, definition):
        return "text/html; charset=utf-8"

    def post_setup(self, cursor):
        self.set_name(self.dictname, cursor=cursor)
        cursor.execute(
            "INSERT INTO raw (uri, flag) VALUES (?, ?)",
            (SOURCE_URL, FLAGS["RAW_FETCHER"]),
        )


class Kanjidic2Processor(Processor):
    """Stream KANJIDIC2 XML into one formatted SLOB entry per character."""

    def __init__(self, plugin):
        super().__init__(plugin, auto_synonyms=False)
        self._loaded = False

    def process(self):
        if self._loaded:
            return

        compressed = self._curr_row["data"]
        with gzip.GzipFile(fileobj=io.BytesIO(compressed), mode="rb") as source:
            context = etree.iterparse(
                source,
                events=("end",),
                tag="character",
                resolve_entities=False,
                no_network=True,
                load_dtd=False,
            )
            for _event, character in context:
                term, definition = _render_entry(character)
                if term and definition:
                    self.append(term, definition)

                parent = character.getparent()
                if parent is not None:
                    while character.getprevious() is not None:
                        del parent[0]
                character.clear()

                if self._canceled:
                    break

        self._loaded = True
