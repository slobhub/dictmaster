# This file is part of dictmaster
# Copyright (C) 2026 Muntashir Al-Islam
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

import csv
import html
import io
import json
import os
import re
from collections import defaultdict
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

DATABASE_URL = (
    "https://worker.togetherdb.com/connections/fwoedz5fvtwvq03v/"
    "databases/openrussian_public"
)
SOURCE_URL = "https://en.openrussian.org/dictionary-data"
TATOEBA_LICENSE_URL = "https://creativecommons.org/licenses/by/2.0/fr/"
OPENRUSSIAN_LICENSE_URL = "https://creativecommons.org/licenses/by-sa/4.0/"
TABLES = (
    "words",
    "translations",
    "words_forms",
    "sentences",
    "sentences_translations",
    "sentences_words",
    "nouns",
    "verbs",
    "adjectives",
    "tags",
    "tags_words",
)
REQUIRED_COLUMNS = {
    "words": {"id", "bare", "accented", "type", "rank", "level", "disabled"},
    "translations": {"id", "word_id", "lang", "position", "tl"},
    "words_forms": {"id", "word_id", "form_type", "position", "form", "form_bare"},
    "sentences": {"id", "ru", "disabled", "level"},
    "sentences_translations": {"sentence_id", "tl_en", "tl_de"},
    "sentences_words": {"id", "sentence_id", "word_id", "start", "length", "form_type"},
    "nouns": {"word_id", "gender", "partner", "animate", "indeclinable", "sg_only", "pl_only"},
    "verbs": {"word_id", "aspect", "partner"},
    "adjectives": {"word_id", "incomparable"},
    "tags": {"id", "name_en", "name_de"},
    "tags_words": {"id", "tag_id", "word_id", "translation_id", "tag_text"},
}
DIRECTIONS = {
    "en": {
        "language": "en",
        "label": "OpenRussian (Russian–English)",
        "dictionary_id": "dev.muntashir.dictionary.openrussian.ru-en",
    },
    "de": {
        "language": "de",
        "label": "OpenRussian (Russian–German)",
        "dictionary_id": "dev.muntashir.dictionary.openrussian.ru-de",
    },
}
MAX_EXAMPLES_PER_WORD = 5
_STRESS_MARK = re.compile(r"([АЕЁИОУЫЭЮЯаеёиоуыэюя])'")
_STYLES = (
    "<style>"
    ".openrussian .metadata{font-size:.9em;opacity:.78;margin:.2em 0 .45em}"
    ".openrussian .usage{margin:.25em 0}"
    ".openrussian .forms{font-size:.92em;margin:.45em 0}"
    ".openrussian .form{margin:.12em 0}"
    ".openrussian .translations{margin:.35em 0;padding-left:1.5em}"
    ".openrussian .translations li{margin:.16em 0}"
    ".openrussian .examples{margin-top:.65em}"
    ".openrussian .example{margin-top:.45em}"
    ".openrussian .example-label{font-size:.9em;opacity:.78}"
    "</style>"
)


def _esc(value):
    return html.escape(str(value or ""), quote=False)


def _russian_text(value):
    return _STRESS_MARK.sub(lambda match: match.group(1) + "\u0301", str(value or ""))


def _truth(value):
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _rows(data, table):
    if isinstance(data, str):
        data = data.encode("utf-8")
    reader = csv.DictReader(io.TextIOWrapper(io.BytesIO(data), encoding="utf-8-sig", newline=""))
    columns = set(reader.fieldnames or ())
    missing = REQUIRED_COLUMNS[table] - columns
    if missing:
        raise ValueError(
            f"OpenRussian table {table!r} is missing required columns: "
            + ", ".join(sorted(missing))
        )
    return reader


class OpenRussianFetcher(Fetcher):
    """Export the selected public TogetherDB tables, then download their CSVs."""

    class FetcherThread(Fetcher.FetcherThread):
        def _chunk_download(self, response, total_size):
            chunks = []
            received = 0
            chunk_size = 2**16
            while not self._canceled:
                chunk = response.read(chunk_size)
                if not chunk:
                    break
                chunks.append(chunk)
                received += len(chunk)
                self._download_status = (
                    f"Downloading... {received // 1000:6d} of {total_size // 1000:6d} KB"
                )
            self._download_status = ""
            return None if self._canceled else b"".join(chunks)

        def fetch_uri(self, rawid, uri):
            table = uri.rsplit("/", 1)[-1]
            endpoint = f"{DATABASE_URL}/tables/{quote(table, safe='')}/export"
            response = self.download_retry(
                endpoint + "?expand=false&filter=&separator=%2C", b""
            )
            if not response or self._canceled:
                return
            try:
                export_key = json.loads(response)["result"]["exportKey"]
            except (ValueError, KeyError, TypeError) as error:
                raise ValueError(f"TogetherDB did not return an export key for {table}") from error
            data = self.download_retry(f"https://worker.togetherdb.com/exports/{export_key}")
            if data and not self._canceled:
                self._queue.put((rawid, uri, data, self._flag))
                self._i += 1

    def __init__(self, plugin):
        super().__init__(plugin, threadcnt=1)


class Plugin(BasePlugin):
    enumerate = False

    def __init__(self, dirname, popts=None):
        popts = popts or ["en"]
        if len(popts) != 1 or popts[0] not in DIRECTIONS:
            raise ValueError("OpenRussian direction must be en or de")
        self.direction = DIRECTIONS[popts[0]]
        self.dictname = self.direction["label"]
        self.slob_tags = {
            TAG_LABEL: self.dictname,
            TAG_URI: self.direction["dictionary_id"],
            TAG_COPYRIGHT: (
                "OpenRussian dictionary data © OpenRussian contributors, licensed "
                "under CC BY-SA 4.0. Example sentences are from Tatoeba and are "
                "licensed under CC BY 2.0 FR; each example links to its source "
                "sentence and contributor attribution. See the LICENSE entry."
            ),
            TAG_SOURCE: SOURCE_URL,
            TAG_LICENSE_NAME: "CC BY-SA 4.0 (OpenRussian); CC BY 2.0 FR (Tatoeba examples)",
            TAG_LICENSE_URL: OPENRUSSIAN_LICENSE_URL,
        }
        super().__init__(os.path.join(dirname, self.direction["language"]))
        self.stages["Fetcher"] = OpenRussianFetcher(self)
        self.stages["Processor"] = OpenRussianProcessor(self)

    def get_content_type(self, word, definition):
        return "text/html; charset=utf-8"

    def post_setup(self, cursor):
        self.set_name(self.dictname, cursor=cursor)
        cursor.executemany(
            "INSERT INTO raw (uri, flag) VALUES (?, ?)",
            [(f"{DATABASE_URL}/tables/{table}", FLAGS["RAW_FETCHER"]) for table in TABLES],
        )


class OpenRussianProcessor(Processor):
    """Join OpenRussian CSV tables into learner-oriented bilingual entries."""

    def __init__(self, plugin):
        super().__init__(plugin, auto_synonyms=False)
        self._loaded = False

    def process(self):
        if self._loaded:
            return
        # All table exports are inserted at setup. Parse them together on the
        # final table so linked examples, translations, and grammatical data
        # are available in one pass, including after a resumable download.
        if not self._curr_row["uri"].endswith("/" + TABLES[-1]):
            return
        table_data = {}
        for uri, data in self._conn.execute("SELECT uri, data FROM raw"):
            table = uri.rsplit("/", 1)[-1]
            if table in TABLES and data:
                table_data[table] = data
        missing = set(TABLES) - set(table_data)
        if missing:
            raise ValueError("OpenRussian exports are missing: " + ", ".join(sorted(missing)))

        lang = self.plugin.direction["language"]
        target = "tl_en" if lang == "en" else "tl_de"
        words = {}
        translations = defaultdict(list)
        forms = defaultdict(list)
        form_groups = defaultdict(lambda: defaultdict(list))
        nouns, verbs, adjectives = {}, {}, {}
        tags, word_tags = {}, defaultdict(list)
        sentences, sentence_translations = {}, {}
        sentence_ids_by_word = defaultdict(list)

        for row in _rows(table_data["words"], "words"):
            if not _truth(row["disabled"]):
                words[row["id"]] = row
        for row in _rows(table_data["translations"], "translations"):
            if row["word_id"] in words and row["lang"] == lang and row["tl"].strip():
                translations[row["word_id"]].append(row)
        for row in _rows(table_data["words_forms"], "words_forms"):
            if row["word_id"] in words:
                for form in (row["form"], row["form_bare"]):
                    if form:
                        forms[row["word_id"]].append(form)
                if row["form"] and row["form_type"]:
                    form_groups[row["word_id"]][row["form_type"]].append(
                        (int(row["position"] or 0), _russian_text(row["form"]))
                    )
        for table, destination in (("nouns", nouns), ("verbs", verbs), ("adjectives", adjectives)):
            for row in _rows(table_data[table], table):
                if row["word_id"] in words:
                    destination[row["word_id"]] = row
        for row in _rows(table_data["tags"], "tags"):
            tags[row["id"]] = row
        for row in _rows(table_data["tags_words"], "tags_words"):
            if row["word_id"] in words and row["tag_id"] in tags:
                word_tags[row["word_id"]].append((row, tags[row["tag_id"]]))
        for row in _rows(table_data["sentences"], "sentences"):
            if not _truth(row["disabled"]):
                sentences[row["id"]] = row
        for row in _rows(table_data["sentences_translations"], "sentences_translations"):
            if row[target].strip():
                sentence_translations[row["sentence_id"]] = row[target]
        for row in _rows(table_data["sentences_words"], "sentences_words"):
            word_id, sentence_id = row["word_id"], row["sentence_id"]
            if word_id in words and sentence_id in sentences and sentence_id in sentence_translations:
                ids = sentence_ids_by_word[word_id]
                if len(ids) < MAX_EXAMPLES_PER_WORD and sentence_id not in ids:
                    ids.append(sentence_id)

        for word_id, word in words.items():
            entries = sorted(
                translations.get(word_id, ()),
                key=lambda row: (int(row["position"] or 0), row["tl"].casefold()),
            )
            if not entries:
                continue
            term = _russian_text(word["accented"].strip() or word["bare"].strip())
            if not term:
                continue
            body = self._render_word(
                word_id, word, entries, forms, nouns, verbs, adjectives,
                form_groups, word_tags, sentence_ids_by_word, sentences,
                sentence_translations, target,
            )
            alts = {
                word["bare"].strip(),
                _russian_text(word["accented"].strip()),
                *(_russian_text(form) for form in forms[word_id]),
            }
            alts.discard(term)
            self.append(term, body, alts=sorted(alts))
            if self._canceled:
                return

        self.append("LICENSE", self._license_entry())
        self._loaded = True

    def _render_word(
        self, word_id, word, entries, forms, nouns, verbs, adjectives,
        form_groups, word_tags, sentence_ids_by_word, sentences,
        sentence_translations, target,
    ):
        parts = [_STYLES, '<div class="openrussian">']
        term = _russian_text(word["accented"].strip() or word["bare"].strip())
        parts.append('<div class="headword"><b>' + _esc(term) + "</b></div>")
        metadata = []
        word_type = word["type"].strip()
        if word_type:
            metadata.append(word_type.capitalize())
        level = word.get("level", "").strip()
        if level:
            metadata.append("CEFR " + level)
        rank = word.get("rank", "").strip()
        if rank:
            metadata.append("Frequency rank " + rank)
        noun = nouns.get(word_id)
        if noun and noun["gender"]:
            metadata.append({"m": "masculine", "f": "feminine", "n": "neuter"}.get(noun["gender"], noun["gender"]))
        verb = verbs.get(word_id)
        if verb and verb["aspect"]:
            metadata.append(verb["aspect"] + " aspect")
        if word_id in adjectives and _truth(adjectives[word_id]["incomparable"]):
            metadata.append("not comparable")
        if metadata:
            parts.append('<div class="metadata">' + " · ".join(_esc(value) for value in metadata) + "</div>")
        usage = word.get("usage_en" if target == "tl_en" else "usage_de", "").strip()
        if usage:
            parts.append('<div class="usage"><i>' + _esc(usage) + "</i></div>")

        if form_groups[word_id]:
            form_html = []
            for form_type, values in sorted(form_groups[word_id].items()):
                unique_forms = list(dict.fromkeys(form for _position, form in sorted(values)))
                form_html.append(
                    '<div class="form"><i>' + _esc(form_type.replace("_", " ").capitalize())
                    + ":</i> " + _esc(", ".join(unique_forms)) + "</div>"
                )
            parts.append('<div class="forms">' + "".join(form_html) + "</div>")

        translations_html = []
        for row in entries:
            translation_id = row["id"]
            value = _esc(row["tl"].strip())
            notes = []
            for tag_row, tag in word_tags[word_id]:
                if tag_row["translation_id"] and tag_row["translation_id"] != translation_id:
                    continue
                tag_name = tag.get("name_en" if target == "tl_en" else "name_de", "").strip()
                tag_text = tag_row["tag_text"].strip()
                note = ": ".join(item for item in (tag_name, tag_text) if item)
                if note and note not in notes:
                    notes.append(note)
            translations_html.append(
                '<li>' + value
                + (" <small><i>" + _esc("; ".join(notes)) + "</i></small>" if notes else "")
                + "</li>"
            )
        parts.append('<ol class="translations">' + "".join(translations_html) + "</ol>")

        examples = []
        for sentence_id in sentence_ids_by_word[word_id]:
            sentence = sentences[sentence_id]
            level = sentence["level"].strip()
            label = "Example" + (" · " + level if level else "")
            target_lang = "en" if target == "tl_en" else "de"
            examples.append(
                '<div class="example"><span class="example-label">' + _esc(label)
                + ":</span> <span lang=\"ru\">" + _esc(_russian_text(sentence["ru"]))
                + "</span><br/><span lang=\"" + target_lang + "\">"
                + _esc(sentence_translations[sentence_id])
                + "</span></div>"
            )
        if examples:
            parts.append('<div class="examples">' + "".join(examples) + "</div>")
        parts.append("</div>")
        return "".join(parts)

    @staticmethod
    def _license_entry():
        return (
            "<div><h2>OpenRussian dictionary data</h2>"
            "<p>OpenRussian data is licensed under the Creative Commons "
            "Attribution-ShareAlike 4.0 International license (CC BY-SA 4.0). "
            "Source: <a href=\"https://en.openrussian.org/dictionary-data\">"
            "OpenRussian dictionary data</a>. License: "
            "<a href=\"https://creativecommons.org/licenses/by-sa/4.0/\">"
            "CC BY-SA 4.0</a>.</p>"
            "<h2>Example sentences</h2><p>Example sentences are from Tatoeba and "
            "licensed under the Creative Commons Attribution 2.0 France license "
            "(CC BY 2.0 FR). Tatoeba source: "
            "<a href=\"https://tatoeba.org/\">Tatoeba</a>. License: "
            f"<a href=\"{TATOEBA_LICENSE_URL}\">"
            "CC BY 2.0 FR</a>.</p></div>"
        )
