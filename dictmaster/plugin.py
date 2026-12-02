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

import os
import shutil
import sqlite3

from dictmaster.util import mkdir_p, CancelableThread, FLAGS
from dictmaster.slob_tags import TAG_LABEL, TAG_URI

class BasePlugin(CancelableThread):
    stages = {
        "UrlFetcher": None,
        "Fetcher": None,
        "Unzipper": None,
        "Processor": None,
    }
    curr_stage = None
    output_directory = ""
    output_db = ""
    dictname = ""
    enumerate = True
    slob_tags = {}

    def __init__(self, dirname, popts=[]):
        super().__init__()
        self.output_directory = dirname
        self.output_db = os.path.join(dirname, "db.sqlite")
        self.setup()

    def setup(self):
        mkdir_p(os.path.join(self.output_directory, "raw"))
        mkdir_p(os.path.join(self.output_directory, "zip"))
        mkdir_p(os.path.join(self.output_directory, "res"))
        if not os.path.exists(self.output_db):
            conn = sqlite3.connect(self.output_db)
            c = conn.cursor()
            c.execute('''
                CREATE TABLE raw (
                    id INTEGER PRIMARY KEY,
                    uri TEXT,
                    data TEXT,
                    flag INTEGER
                )
            ''');
            for i, f in enumerate([1, 4, 5, 8, 9, 16, 17, 154]):
                c.execute(f"CREATE INDEX raw_flag_{i}_idx ON raw (flag & {f})")
            c.execute("CREATE INDEX raw_uri_idx ON raw (uri)")
            c.execute("CREATE INDEX raw_data_idx ON raw (data)")
            c.execute('''
                CREATE TABLE dict (
                    id INTEGER PRIMARY KEY,
                    word TEXT,
                    def BLOB,
                    content_type TEXT NOT NULL,
                    rawid INTEGER
                )
            ''');
            c.execute('''
                CREATE TABLE synonyms (
                    id INTEGER PRIMARY KEY,
                    wid INTEGER,
                    syn TEXT
                )
            ''');
            c.execute("CREATE INDEX synonym_wid_idx ON synonyms (wid)")
            c.execute('''
                CREATE TABLE info (
                    id INTEGER PRIMARY KEY,
                    key TEXT,
                    value TEXT
                )
            ''')
            c.execute('''
                INSERT INTO info(key,value) VALUES (?,?)
            ''', ("bookname", self.dictname))
            self.post_setup(c)
            conn.commit()
            conn.close()

    def post_setup(self, cursor): pass

    def set_name(self, name, cursor=None):
        self.dictname = name

        conn = None
        if cursor is None:
            conn = sqlite3.connect(self.output_db)
            cursor = conn.cursor()

        cursor.execute('''
            UPDATE info SET value=? WHERE key=?
        ''', (name, "bookname"))

        if conn is not None:
            conn.commit()
            conn.close()

    def reset(self):
        if os.path.exists(self.output_directory):
            shutil.rmtree(self.output_directory)
        self.setup()

    def progress(self):
        if self.curr_stage == None:
             return "Setup..."
        return self.curr_stage.progress()

    def run(self):
        if self.curr_stage is None:
            stages = [
                self.stages["UrlFetcher"],
                self.stages["Fetcher"],
                self.stages["Unzipper"],
                self.stages["Processor"],
            ]
        else:
            stages = [self.curr_stage]
        for s in stages:
            if s is None:
                 continue
            s.start()
            self.curr_stage = s
            s.join()
            if self._canceled:
                 break

    def cancel(self):
        CancelableThread.cancel(self)
        if self.curr_stage:
             self.curr_stage.cancel()

    def optimize_data(self, enumerate=None):
        if enumerate is None:
            enumerate = self.enumerate
        self._conn = sqlite3.connect(self.output_db)
        self._c = self._conn.cursor()

        self.remove_empty()
        self.dupentries_remove()
        if enumerate:
             self.dupidx_enumerate()
        else:
             self.dupidx_cat()
        self.dupsyns_remove()

        self._conn.commit()
        self._conn.close()

    def remove_empty(self):
        """ Remove empty synonyms """
        self._c.execute('''DELETE FROM synonyms WHERE syn="" OR syn=" "''')

    def dupentries_remove(self):
        """ Remove dict entries where both word and definition agree """
        self._status = "Removing duplicate entries..."
        self._c.execute('''
            CREATE TEMP TABLE TempDict
            (id INTEGER PRIMARY KEY, MaxId INTEGER)
        ''');
        self._c.execute('''
            INSERT INTO TempDict (id, MaxId)
            SELECT k.id, q.MaxId
            FROM dict k
            JOIN (SELECT MAX(d.id) as MaxId, d.word, d.def, d.content_type
                  FROM dict d
                  GROUP BY d.word,d.def,d.content_type) q
            ON q.word = k.word
            AND q.def = k.def
            AND q.content_type = k.content_type
        ''')
        affected = self._c.execute('''
            SELECT COUNT(*) FROM TempDict WHERE MaxId <> id
        ''').fetchone()[0]
        self._status = "Removing {} duplicate entries...".format(affected)
        self._c.execute('''
            UPDATE synonyms
            SET wid = (SELECT MaxId
                       FROM TempDict d
                       WHERE d.id = synonyms.wid)
        ''')
        self._c.execute('''
            DELETE FROM dict
            WHERE id NOT IN (SELECT MaxId FROM TempDict)
        ''')
        self._c.execute('''DROP TABLE TempDict''');
        self._status = "Done removing duplicate entries ({} entries affected).".format(affected)

    def dupsyns_remove(self):
        """ Remove synonym entries where both synonym and wid agree """
        self._status = "Removing duplicate synonyms..."
        dubs = self._c.execute('''
            DELETE FROM synonyms
            WHERE id NOT IN (SELECT max(id) FROM synonyms GROUP BY wid,syn)
        ''')
        self._status = "Done removing duplicate synonyms ({} entries affected).".format(self._c.rowcount)

    def dupidx_enumerate(self):
        """ Enumerate all dict entries for each term """
        lines = self._c.execute('''SELECT id, word FROM dict''')
        data = {}
        for entry in lines:
            if entry[1] not in data:
                 data[entry[1]] = []
            data[entry[1]].append(entry[0])
        no = len(data.keys())
        for i,key in enumerate(data.keys()):
            dups = data[key]
            self._status = "Enumerating ambivalent entries %d of %d..." % (i,no)
            if len(dups) > 1:
                self._c.executemany('''
                    INSERT INTO synonyms(wid,syn)
                    VALUES (?,?)
                ''', [(wid,key) for wid in dups])
                self._c.executemany('''
                    UPDATE dict
                    SET word=?
                    WHERE id=?
                ''', [("%s(%d)" % (key, j + 1), wid) for j, wid in enumerate(dups)])

    def dupidx_cat(self):
        """Concatenate duplicate terms only when their content types agree."""
        lines = self._c.execute(
            "SELECT id, word, def, content_type FROM dict"
        )
        data = {}
        for entry_id, word, definition, content_type in lines:
            key = (word, content_type)
            if key not in data:
                data[key] = {"id": entry_id, "def": definition, "dups": []}
            else:
                data[key]["dups"].append(entry_id)
                data[key]["def"] += definition
        no = len(data)
        for i, key in enumerate(data):
            value = data[key]
            self._status = "Concatenating ambivalent entries %d of %d..." % (i, no)
            if value["dups"]:
                self._c.executemany(
                    "DELETE FROM dict WHERE id=?",
                    [(entry_id,) for entry_id in value["dups"]],
                )
                self._c.executemany(
                    "UPDATE synonyms SET wid=? WHERE wid=?",
                    [(value["id"], entry_id) for entry_id in value["dups"]],
                )
                self._c.execute(
                    "UPDATE dict SET def=? WHERE id=?",
                    (value["def"], value["id"]),
                )

    def get_content_type(self, word, definition):
        """Return the MIME type for one dictionary entry."""
        return "text/html; charset=utf-8"

    def get_slob_tags(self, label=None):
        """Return SLOB metadata, with plugin-specific tags overriding defaults."""
        plugin_id = self.__class__.__module__.rsplit(".", 1)[-1]
        tags = {
            TAG_LABEL: label or self.dictname or plugin_id,
            TAG_URI: plugin_id,
        }
        tags.update(self.slob_tags)
        return tags

    def export(self):
        from pyglossary.plugins.aard2_slob._writer import Writer as SlobWriter

        plugin_id = self.__class__.__module__.rsplit(".", 1)[-1]
        filename = f"{plugin_id}.slob"
        output_path = os.path.join(self.output_directory, filename)
        temporary_path = output_path + ".tmp"
        if os.path.exists(temporary_path):
            os.unlink(temporary_path)

        with sqlite3.connect(self.output_db) as conn:
            c = conn.cursor()
            info = dict(c.execute("SELECT key, value FROM info").fetchall())
            rows = c.execute(
                "SELECT word, def, content_type, id FROM dict"
            ).fetchall()
            synonyms = c.execute("SELECT syn, wid FROM synonyms").fetchall()

        synonyms_by_entry = {entry_id: [] for _, _, _, entry_id in rows}
        for synonym, entry_id in synonyms:
            synonyms_by_entry[entry_id].append(synonym)

        writer = SlobWriter(
            temporary_path,
            workdir=self.output_directory,
            compression="zlib",
            max_redirects=0,
        )
        try:
            for tag, value in self.get_slob_tags(info.get("bookname")).items():
                if value is not None:
                    writer.tag(tag, str(value))

            total = len(rows)
            for index, (word, definition, content_type, entry_id) in enumerate(
                rows, start=1
            ):
                self._status = f"Writing SLOB entry {index} of {total}..."
                blob = (
                    definition
                    if isinstance(definition, bytes)
                    else definition.encode("utf-8")
                )
                writer.add(
                    blob,
                    word,
                    *synonyms_by_entry[entry_id],
                    content_type=content_type,
                )
            self._status = "Finalizing SLOB file..."
            writer.finalize()
            os.replace(temporary_path, output_path)
        except BaseException:
            writer.close()
            if os.path.exists(temporary_path):
                os.unlink(temporary_path)
            raise
