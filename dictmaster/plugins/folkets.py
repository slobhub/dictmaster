# This file is part of dictmaster
# Copyright (C) 2018 Thomas Vogt
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

from html import escape, unescape
from io import BytesIO
import logging
import os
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
from dictmaster.stages.fetcher import Fetcher
from dictmaster.stages.processor import Processor
from dictmaster.util import FLAGS

POPTS_DEFAULT = ["sv-en"]
DIRECTIONS = {
    "sv-en": {
        "label": "Folkets lexikon (Swedish–English)",
        "source_language": "sv",
        "url": "https://folkets-lexikon.csc.kth.se/folkets/folkets_sv_en_public.xml",
        "copyright": (
            "Folkets lexikon Swedish–English content, based on and extended "
            "from the former Lexin Swedish–English dictionary."
        ),
    },
    "en-sv": {
        "label": "Folkets lexikon (English–Swedish)",
        "source_language": "en",
        "url": "https://folkets-lexikon.csc.kth.se/folkets/folkets_en_sv_public.xml",
        "copyright": (
            "Folkets lexikon English–Swedish content, based on and extended "
            "from the former Lexin English–Swedish dictionary."
        ),
    },
}

LICENSE_URL = "https://creativecommons.org/licenses/by-sa/2.5/"

TAG_NAMES = {
    "en": {
        "example": "Exempel",
        "idiom": "Idiom",
        "phonetic": "Uttal",
        "definition": "Definition",
        "synonym": "Synonymer",
        "use": "Användning",
        "derivation": "Avledningar",
        "paradigm": "Böjningar",
        "explanation": "Förklaring",
        "see": "Se",
        "grammar": "Grammatikkommentar",
        "variant": "Variantform",
        "related": "Relaterade ord",
        "compound": "Sammansättningar",
    },
    "sv": {
        "example": "Example",
        "phonetic": "Pronunciation",
        "see": "See",
        "definition": "Definition",
        "idiom": "Idiom",
        "explanation": "Explanation",
        "synonym": "Synonyms",
        "derivation": "Derivations",
        "paradigm": "Inflections",
        "use": "Use",
        "grammar": "Grammar comment",
        "variant": "Variant",
        "related": "Related words",
        "compound": "Compounds",
    },
}

# Folkets uses Swedish abbreviations for parts of speech in both XDXF files.
# The historical dictmaster output labels them in the dictionary's target
# language: English in sv-en and Swedish in en-sv.
WORD_CLASS = {
    "en": {
        "pp": "preposition",
        "nn": "substantiv",
        "ab": "adverb",
        "jj": "adjektiv",
        "abbrev": "förkortning",
        "pn": "pronomen",
        "vb": "verb",
        "in": "interjektion",
        "rg": "grundtal",
        "prefix": "förled",
        "suffix": "suffix",
        "ie": "infinitivmärke",
        "article": "artikel",
        "pm": "egennamn",
        "kn": "konjunktion",
        "hp": "frågande/relativt pronomen",
        "ps": "possessiv",
        "sn": "subjunktion",
        "pc": "particip",
        "hjälpverb": "hjälpverb",
        "latin": "latin",
        "ro": "ordningstal",
    },
    "sv": {
        "sn": "subordinating conjunction",
        "pp": "preposition",
        "nn": "noun",
        "ab": "adverb",
        "jj": "adjective",
        "abbrev": "abbreviation",
        "pn": "personal and indefinite pronoun",
        "vb": "verb",
        "in": "interjection",
        "rg": "cardinal number",
        "prefix": "prefix in compound",
        "kn": "conjunction",
        "ie": "infinitival marker",
        "article": "article",
        "pm": "proper noun",
        "suffix": "suffix",
        "hp": "wh-pronoun",
        "ps": "possessive pronoun",
        "pc": "participle",
        "ro": "ordinal number",
        "latin": "latin",
        "hjälpverb": "auxiliary verb",
    },
}


class Plugin(BasePlugin):
    def __init__(self, dirname, popts=POPTS_DEFAULT):
        if len(popts) != 1 or popts[0] not in DIRECTIONS:
            raise ValueError("Folkets direction must be sv-en or en-sv")
        self.direction = popts[0]
        self.direction_info = DIRECTIONS[self.direction]
        self.dictname = self.direction_info["label"]
        self.slob_tags = {
            TAG_LABEL: self.dictname,
            TAG_URI: f"dev.muntashir.dictionary.folkets.{self.direction}",
            TAG_COPYRIGHT: self.direction_info["copyright"],
            TAG_SOURCE: "https://folkets-lexikon.csc.kth.se/folkets/",
            TAG_LICENSE_NAME: "Creative Commons Attribution-ShareAlike 2.5 Generic",
            TAG_LICENSE_URL: LICENSE_URL,
        }
        super().__init__(os.path.join(dirname, self.direction))
        self.stages["Fetcher"] = Fetcher(self)
        self.stages["Processor"] = FolketsProcessor(self)

    def post_setup(self, cursor):
        self.set_name(self.dictname, cursor=cursor)
        cursor.execute(
            "INSERT INTO raw (uri, flag) VALUES (?, ?)",
            (self.direction_info["url"], FLAGS["RAW_FETCHER"]),
        )


class FolketsProcessor(Processor):
    """Render Folkets XML data in an XDXF-like article layout."""

    def __init__(self, plugin):
        super().__init__(plugin, auto_synonyms=False)
        self._loaded = False

    def process(self):
        if self._loaded:
            return

        from lxml import etree

        direction = self.plugin.direction
        source_language = self.plugin.direction_info["source_language"]
        heading_language = source_language
        context = etree.iterparse(
            BytesIO(self._curr_row["data"]), events=("end",), tag="word"
        )
        entries_by_term = {}
        for _, word in context:
            term = word.get("value", "").strip()
            if term:
                pos_key, pos_label, sense = self._render_word(
                    word,
                    direction=direction,
                    source_language=source_language,
                    heading_language=heading_language,
                )
                entries_by_term.setdefault(term, {}).setdefault(
                    pos_key, {"label": pos_label, "senses": []}
                )["senses"].append(sense)
            word.clear()
            parent = word.getparent()
            if parent is not None:
                while word.getprevious() is not None:
                    del parent[0]

        for term, pos_groups in entries_by_term.items():
            ordered_groups = sorted(
                pos_groups.items(),
                key=lambda item: (
                    not bool(item[0]),
                    item[1]["label"].casefold(),
                ),
            )
            body = []
            for group_index, (_, group) in enumerate(ordered_groups):
                if group["label"]:
                    spacing = ' style="margin-top:0.75em"' if group_index else ""
                    body.append(
                        f'<div class="pos-group"{spacing}><div class="pos">'
                        f'<span style="color: green">{escape(group["label"])}</span></div>'
                    )
                for sense in group["senses"]:
                    body.append(
                        '<div class="sense" style="margin-top:0.5em">'
                        + sense
                        + "</div>"
                    )
                if group["label"]:
                    body.append("</div>")
            definition = (
                '<div class="article"><div class="k"><b>'
                + escape(term)
                + "</b></div><div>"
                + "".join(body)
                + "</div></div>"
            )
            self.append(term, definition)

        self._loaded = True

    def _render_word(self, word, direction, source_language, heading_language):
        target_language = "en" if direction == "sv-en" else "sv"
        class_codes = [
            code.strip()
            for code in word.get("class", "").split(",")
            if code.strip()
        ]
        class_names = [
            WORD_CLASS.get(source_language, {}).get(code.strip(), code.strip())
            for code in class_codes
        ]
        class_names.sort(key=str.casefold)
        pos_key = tuple(label.casefold() for label in class_names)
        pos_label = ", ".join(class_names)
        sense = []
        if word.get("comment"):
            sense.append(
                '<div class="sense-comment"><i>('
                + escape(unescape(word.get("comment", "")))
                + ")</i></div>"
            )

        sections = []
        translations = []
        for translation in word.findall("translation"):
            value = translation.get("value", "")
            if not value:
                continue
            rendered = self._language_text(value, target_language)
            if translation.get("comment"):
                rendered += ' <i>(' + escape(unescape(translation.get("comment", ""))) + ")</i>"
            translations.append(rendered)
        if translations:
            sections.append('<div class="translations">' + "; ".join(translations) + "</div>")

        phonetics = [
            "[" + escape(unescape(item.get("value", ""))) + "]"
            for item in word.findall("phonetic")
            if item.get("value")
        ]
        if phonetics:
            sections.append(self._section("phonetic", ", ".join(phonetics), heading_language))

        inflections = [
            self._language_text(item.get("value", ""), source_language)
            for item in word.findall("paradigm/inflection")
            if item.get("value")
        ]
        if inflections:
            sections.append(self._section("paradigm", ", ".join(inflections), heading_language))

        section_order = (
            "synonym", "use", "definition", "grammar", "variant", "explanation",
            "example", "idiom", "derivation", "compound", "related",
        )
        for tag in section_order:
            if tag == "example":
                for item in word.findall("example"):
                    value = item.get("value", "")
                    translations = item.findall("translation")
                    translated = translations[0].get("value", "") if translations else ""
                    parts = []
                    if value:
                        parts.append(self._language_text(value, source_language, True))
                    if translated:
                        parts.append(self._language_text(translated, target_language, True))
                    if parts:
                        sections.append(
                            '<div class="example" style="margin-left:20px">'
                            + " ".join(parts)
                            + "</div>"
                        )
                continue
            values = []
            for item in word.findall(tag):
                value = item.get("value", "")
                if not value:
                    continue
                rendered = self._language_text(value, source_language)
                translations = item.findall("translation")
                if translations:
                    translated = translations[0].get("value", "")
                    if translated:
                        rendered += " " + self._language_text(
                            translated, target_language, True
                        )
                values.append(rendered)
            if values:
                sections.append(self._section(tag, "; ".join(values), heading_language))

        see_values = []
        for see in word.findall("see"):
            ref = see.get("value", "")
            if not ref or see.get("type") == "saldo" or ref.endswith(".swf"):
                continue
            href = "bword://" + quote(ref, safe="")
            see_values.append(f'<a href="{escape(href, quote=True)}">{escape(ref)}</a>')
        if see_values:
            sections.append(self._section("see", ", ".join(see_values), heading_language))

        sense.extend(sections)
        return pos_key, pos_label, "".join(sense)

    @staticmethod
    def _language_text(value, language, highlight_swedish=False):
        value = escape(unescape(value))
        if highlight_swedish and language == "sv":
            return f'<i style="color: #4682B4">{value}</i>'
        return value

    @staticmethod
    def _section(tag, content, heading_language):
        label = TAG_NAMES.get(heading_language, {}).get(tag, tag.title())
        return (
            '<div class="section" style="margin-top:0.35em">'
            f"<i>{escape(label)}:</i> {content}</div>"
        )
