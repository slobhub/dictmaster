# This file is part of dictmaster
# Copyright (C) 2026 Muntashir Al-Islam
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

import html
import re
from pathlib import Path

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
from dictmaster.stages.fetcher import ZipFetcher
from dictmaster.stages.processor import Processor
from dictmaster.stages.unzipper import Unzipper
from dictmaster.util import FLAGS

SOURCE_URL = "https://dicionario-aberto.net/resources/xmls.zip"
DICTIONARY_ID = "dev.muntashir.dictionary.dicionario-aberto.pt"

# The TEI export uses underscores for emphasis and carets for superscripts.
_EMPHASIS_RE = re.compile(r"(?<!\w)_([^_\n]+)_(?!\w)")
_SUPERSCRIPT_RE = re.compile(r"\^(\d+)")


class Plugin(BasePlugin):
    def __init__(self, dirname, popts=None):
        self.dictname = "Dicionário Aberto (Portuguese)"
        self.slob_tags = {
            TAG_LABEL: self.dictname,
            TAG_URI: DICTIONARY_ID,
            TAG_COPYRIGHT: (
                "Dicionário Aberto, based on <i>Novo Diccionário da Língua "
                "Portuguesa</i> by Cândido de Figueiredo (1913; public domain), "
                "with corrections and contributions from the Dicionário Aberto "
                "project."
            ),
            TAG_SOURCE: "https://dicionario-aberto.net/",
            TAG_LICENSE_NAME: "Creative Commons Attribution-ShareAlike 2.5 Portugal",
            TAG_LICENSE_URL: "https://creativecommons.org/licenses/by-sa/2.5/pt/",
        }
        super().__init__(dirname)
        self.stages["Fetcher"] = ZipFetcher(self)
        self.stages["Unzipper"] = DicAbertoUnzipper(self)
        self.stages["Processor"] = DicAbertoProcessor(self)

    def post_setup(self, cursor):
        self.set_name(self.dictname, cursor=cursor)
        cursor.execute(
            "INSERT INTO raw (uri, flag) VALUES (?, ?)",
            (SOURCE_URL, FLAGS["ZIP_FETCHER"]),
        )


class DicAbertoUnzipper(Unzipper):
    def zfile_filter(self, filename):
        return filename.casefold().endswith(".xml")


class DicAbertoProcessor(Processor):
    """Convert Dicionário Aberto TEI entries into readable HTML definitions."""

    def __init__(self, plugin):
        super().__init__(plugin, auto_synonyms=False)
        self._entry_ids = None

    def _load_entry_index(self):
        if self._entry_ids is None:
            self._entry_ids = {
                word.casefold(): (word, entry_id)
                for word, entry_id in self._c.execute(
                    "SELECT word, id FROM dict"
                )
            }

    def process(self):
        source = Path(self._curr_row["uri"])
        if source.suffix.casefold() != ".xml":
            return

        self._load_entry_index()
        parser = etree.iterparse(
            str(source),
            events=("end",),
            resolve_entities=False,
            no_network=True,
            recover=False,
            huge_tree=True,
        )
        for _, element in parser:
            if self._local_name(element) != "entry":
                continue
            term, alternates = self._entry_terms(element)
            if term:
                definition = self._render_entry(element)
                if definition:
                    self._append_entry(term, definition, alternates)
            element.clear()
            while element.getprevious() is not None:
                del element.getparent()[0]
            if self._canceled:
                break

    def _append_entry(self, term, definition, alternates):
        key = term.casefold()
        existing = self._entry_ids.get(key)
        if existing:
            _, entry_id = existing
            self._c.execute(
                "UPDATE dict SET def = def || ? WHERE id = ?",
                ('<hr class="homograph"/>' + definition, entry_id),
            )
        else:
            definition = (
                '<p class="headword" style="margin:0 0 0.2em 0"><b>'
                + html.escape(term, quote=False)
                + "</b></p>"
                + definition
            )
            self._c.execute(
                "INSERT INTO dict(word, def, content_type, rawid) VALUES (?, ?, ?, ?)",
                (term, definition, "text/html; charset=utf-8", self._curr_row["id"]),
            )
            entry_id = self._c.lastrowid
            self._entry_ids[key] = (term, entry_id)

        self._c.executemany(
            "INSERT INTO synonyms(wid, syn) VALUES (?, ?)",
            [(entry_id, alt) for alt in set(alternates) if alt and alt.casefold() != key],
        )
        self._i += 1

    @classmethod
    def _entry_terms(cls, entry):
        forms = entry.xpath("./*[local-name()='form']/*[local-name()='orth']")
        terms = []
        for form in forms:
            value = cls._plain_text(form).strip()
            if value and value.casefold() not in {term.casefold() for term in terms}:
                terms.append(value)
        if not terms:
            return None, []
        return terms[0], terms[1:]

    @classmethod
    def _render_entry(cls, entry):
        parts = []
        for form in entry.xpath("./*[local-name()='form']"):
            for child in form:
                if cls._local_name(child) == "pron":
                    text = cls._render_node(child).strip()
                    if text:
                        parts.append(f'<p class="pronunciation"><i>{text}</i></p>')

        for sense in entry.xpath(".//*[local-name()='sense']"):
            grammar = []
            for node in sense.xpath("./*[local-name()='gramGrp' or local-name()='usg']"):
                label = cls._render_node(node).strip()
                if label:
                    grammar.append(label)
            definition = []
            for node in sense:
                if cls._local_name(node) == "def":
                    value = cls._render_node(node).strip()
                    if value:
                        definition.append(value)
            if grammar or definition:
                heading = ""
                if grammar:
                    heading = (
                        '<span class="grammar" style="color:#38761d">'
                        + " · ".join(grammar)
                        + "</span> "
                    )
                parts.append(
                    '<div class="sense" style="margin:0.35em 0">'
                    + heading
                    + "<br/>".join(definition)
                    + "</div>"
                )

        for node in entry.xpath("./*[local-name()='etym']"):
            value = cls._render_node(node).strip()
            if value:
                parts.append(
                    '<p class="etymology" style="margin-top:0.4em">'
                    '<i>Etimologia:</i> ' + value + "</p>"
                )

        return "".join(parts)

    @classmethod
    def _render_node(cls, node):
        tag = cls._local_name(node)
        text = cls._render_text(node.text or "")
        children = []
        for child in node:
            children.append(cls._render_node(child))
            children.append(cls._render_text(child.tail or ""))
        content = text + "".join(children)

        if tag == "usg":
            return f"<i>{content}</i>"
        if tag in {"hi", "emph", "foreign", "mentioned"}:
            rend = (node.get("rend") or "").casefold()
            if "bold" in rend:
                return f"<b>{content}</b>"
            return f"<i>{content}</i>"
        if tag in {"lb", "pb"}:
            return "<br/>"
        if tag in {"p", "s"}:
            return f"<p>{content}</p>"
        if tag == "item":
            return f"<div>• {content}</div>"
        return content

    @staticmethod
    def _render_text(text):
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        if not text.strip():
            return " "
        text = re.sub(r"\s*\n\s*", "\n", text).strip("\n")
        escaped = html.escape(text, quote=False)
        escaped = _EMPHASIS_RE.sub(r"<i>\1</i>", escaped)
        escaped = _SUPERSCRIPT_RE.sub(r"<sup>\1</sup>", escaped)
        return escaped.replace("\n", "<br/>")

    @staticmethod
    def _plain_text(element):
        return "".join(element.itertext())

    @staticmethod
    def _local_name(element):
        if not isinstance(element.tag, str):
            return ""
        return etree.QName(element).localname
