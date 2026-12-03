# This file is part of dictmaster
# Copyright (C) 2018  Thomas Vogt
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
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <http://www.gnu.org/licenses/>.

import html
import re

from dictmaster.util import FLAGS
from dictmaster.plugin import BasePlugin
from dictmaster.stages.fetcher import ZipFetcher
from dictmaster.stages.unzipper import Unzipper
from dictmaster.stages.processor import Processor
from dictmaster.slob_tags import (
    TAG_COPYRIGHT, TAG_LABEL, TAG_LICENSE_NAME, TAG_LICENSE_URL, TAG_SOURCE, TAG_URI,
)

POPTS_DEFAULT = ["de-en"]
DIRECTIONS = {
    "de-en": ("German–English", "Deutsch-Englisch", False, "Deutsch", "English"),
    "en-de": ("English–German", "Englisch-Deutsch", True, "English", "Deutsch"),
}
SOURCE_URL = "https://ftp.tu-chemnitz.de/pub/Local/urz/ding/de-en-devel/de-en.txt.zip"

class Plugin(BasePlugin):
    def __init__(self, dirname, popts=POPTS_DEFAULT):
        if len(popts) != 1 or popts[0] not in DIRECTIONS:
            raise ValueError("Beolingus direction must be de-en or en-de")
        direction = popts[0]
        label, name, flip_cols, source_label, target_label = DIRECTIONS[direction]
        self.dictname = f"Beolingus ({label})"
        self.slob_tags = {
            TAG_LABEL: self.dictname,
            TAG_URI: f"dev.muntashir.dictionary.beolingus.{direction}",
            TAG_COPYRIGHT: (
                "Beolingus German-English translations. Copyright © Frank Richter "
                "and contributors."
            ),
            TAG_SOURCE: "https://dict.tu-chemnitz.de/index.html.en",
            TAG_LICENSE_NAME: "GNU General Public License version 2 or later",
            TAG_LICENSE_URL: (
                "https://ftp.tu-chemnitz.de/pub/Local/urz/ding/de-en-devel/COPYING"
            ),
        }
        super().__init__(dirname)
        self.dictname = f"BEOLINGUS {name}"
        postprocessor = BeolingusProcessor(
            self,
            flip_cols=flip_cols,
            source_label=source_label,
            target_label=target_label,
        )
        self.stages['Fetcher'] = ZipFetcher(self)
        self.stages['Unzipper'] = Unzipper(self)
        self.stages['Processor'] = postprocessor

    def post_setup(self, cursor):
        self.set_name(self.dictname, cursor=cursor)
        url = SOURCE_URL
        cursor.execute('''
            INSERT INTO raw (uri, flag)
            VALUES (?,?)
        ''', (url, FLAGS["ZIP_FETCHER"]))


class BeolingusProcessor(Processor):
    def __init__(
        self, plugin, flip_cols=False, source_label="Deutsch", target_label="English"
    ):
        super().__init__(plugin, auto_synonyms=False)
        self.flip_cols = flip_cols
        self.source_label = source_label
        self.target_label = target_label

    @staticmethod
    def _format_table(rows, source_label, target_label, include_header=True):
        header = ""
        if include_header:
            header = (
                "<thead><tr>"
                f'<th style="width:40%;text-align:left">{source_label}</th>'
                f'<th style="text-align:left">{target_label}</th>'
                "</tr></thead>"
            )
        body = []
        for source, target in rows:
            body.append(
                "<tr>"
                f'<td style="vertical-align:top;padding:0.25em 0.5em">'
                f'{BeolingusProcessor._format_text(source)}</td>'
                f'<td style="vertical-align:top;padding:0.25em 0.5em">'
                f'{BeolingusProcessor._format_text(target)}</td>'
                "</tr>"
            )
        return (
            '<table style="border-collapse:collapse;width:100%;table-layout:fixed">'
            f"{header}<tbody>{''.join(body)}</tbody></table>"
        )

    @staticmethod
    def _format_text(value):
        formatted = []
        for part in re.split(r"(\{[^{}]*\}|\[[^\[\]]*\])", value):
            if part.startswith("{") and part.endswith("}"):
                inner = html.escape(part[1:-1])
                formatted.append(
                    f'<span style="color:#6c757d"><i>{{{inner}}}</i></span>'
                )
            elif part.startswith("[") and part.endswith("]"):
                inner = html.escape(part[1:-1])
                formatted.append(
                    f'[<span style="color:#3584e4">{inner}</span>]'
                )
            else:
                formatted.append(html.escape(part))
        return "".join(formatted)

    def process(self):
        for line in self._curr_row["data"].decode("utf-8").splitlines():
            if self._canceled:
                break
            line = line.strip().replace("\u2028", "")
            if not line or line.startswith("#"):
                continue

            fields = line.split("::")
            if len(fields) != 2:
                continue
            if self.flip_cols:
                fields.reverse()

            headword_groups = fields[0].split("|")
            translation_groups = fields[1].split("|")
            if len(headword_groups) != len(translation_groups):
                continue

            term = None
            alternatives = []
            rows = []
            for headwords, translations in zip(
                headword_groups, translation_groups
            ):
                headwords = headwords.strip()
                translations = translations.strip()
                if not headwords or not translations:
                    continue

                keys = [
                    re.sub(r"\s*[\[{].*?[\]}]\s*$", "", value).strip()
                    for value in headwords.split(";")
                ]
                keys = [value for value in keys if value]
                if not keys:
                    continue
                if term is None:
                    term = keys[0]
                alternatives.extend(keys)
                rows.append((headwords, translations))

            if term is not None and rows:
                definition = self._format_table(
                    rows[:1], self.source_label, self.target_label
                )
                if len(rows) > 1:
                    more = self._format_table(
                        rows[1:], self.source_label, self.target_label,
                        include_header=False,
                    )
                    definition += (
                        "<details><summary>Show additional translations</summary>"
                        f"{more}</details>"
                    )

                self.append(
                    term,
                    definition,
                    [value for value in alternatives if value != term],
                )

