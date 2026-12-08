"""Assertion-to-writer attribution with pinned sources and a literal list of records."""

from textwrap import dedent
import unittest

from COMMON.rq1_python import index_python_modules
from COMMON.tools_repo import RepoTestAnalysis


class PythonStateWriterTest(unittest.TestCase):
    files = {
        "pkg/reader.py": """\
            import json
            def loads(document):
                return json.loads(document)
            def dumps(document):
                return json.dumps(document)
        """,
        "pkg/store.py": """\
            from pkg import reader
            class Storage:
                def put(self, key, value):
                    data = self.fields
                    data[key] = value
                    self.serialized = reader.dumps(data)
        """,
        "pkg/model.py": """\
            from pkg.store import Storage
            class Document(Storage):
                pass
        """,
        "pkg/writer.py": """\
            class Normalizer:
                @staticmethod
                def convert(subject, payload):
                    entries = payload.get("entries", {})
                    for entry in entries:
                        if "old" in entry:
                            entry["new"] = entry.get("old")
                    subject.put("entries", entries)
        """,
        "tests/test_contents.py": """\
            from pkg.writer import Normalizer as SUT
            from pkg.model import Document
            from pkg.reader import loads as decode
            def test_content():
                subject = Document()
                entries = [{"old": 42}]
                payload = {"entries": entries}
                SUT.convert(subject, payload)
                assert "new" in decode(subject.serialized).get("entries")[0]
        """,
    }

    def read(self, changes=()):
        files = {p: dedent(s) for p, s in self.files.items()}
        for name, before, after in changes:
            path = name if "/" in name else "pkg/" + name + ".py"
            self.assertIn(before, files[path])
            files[path] = files[path].replace(before, after)
        engine = object.__new__(RepoTestAnalysis)
        test = "tests/test_contents.py"
        engine.modules = index_python_modules(set(files) - {test})
        engine._fixture_blobs, engine._module_blobs, engine._test_blobs = {}, files, {test: files[test]}
        engine._read_sources = lambda paths, src: ((p, src[p]) for p in paths if p in src)
        return engine._read_assertions([test])[test]["test_content"][0]

    def test_writer_and_inherited_field_setter(self):
        row = self.read()
        self.assertEqual((row["module"], row["symbol"]), ("pkg/writer.py", "pkg.writer.Normalizer.convert"))
        self.assertEqual(row["observer_module"], "pkg/reader.py")
        self.assertEqual((row["checked_field"], row["checked_group"], row["checked_key"]), ("serialized", "entries", "new"))
        self.assertEqual(row["setter_path"], "pkg/store.py")
        self.assertEqual((row["writer_call_line"], row["writer_key_line"], row["writer_setter_line"]), (8, 7, 8))

    def test_retry_accepts_only_verified_keyword_defaults(self):
        before = "def dumps(document):\n    return json.dumps(document)"
        wrapper = dedent("""\
            def dumps(document, cls=None, encoding="utf-8"):
                result = ""
                options = {"cls": cls, "encoding": encoding}
                try:
                    result = json.dumps(document, **options)
                except UnicodeDecodeError:
                    options["encoding"] = None
                    result = json.dumps(document, **options)
                return result
        """).strip()
        self.assertEqual(self.read([("reader", before, wrapper)])["module"], "pkg/writer.py")
        for changed in [
            wrapper.replace("cls=None", "cls=Replacing"),
            wrapper.replace('"cls": cls', '"cls": Replacing'),
            wrapper.replace('"cls": cls', '**extras, "cls": cls'),
            wrapper.replace('options["encoding"] = None', 'options["cls"] = Replacing'),
            wrapper.replace("    try:", "    options.update(overrides)\n    try:"),
        ]:
            with self.subTest(wrapper=changed):
                self.assertEqual(self.read([("reader", before, changed)])["module"], "pkg/reader.py")

    def test_rejects_incomplete_or_conflicting_writer_evidence(self):
        test = "tests/test_contents.py"
        for change in [
            (test, '"old": 42', '"old": 42, "new": 1'),
            (test, '"old": 42', '"missing": 42'),
            (test, "SUT.convert(subject, payload)", "SUT.convert(Document(), payload)"),
            (test, 'get("entries")', 'get("other")'),
            (test, "subject.serialized", "subject.ancillary"),
            (test, "SUT.convert(subject, payload)", "SUT.convert(subject, payload)\n    monitor(subject)"),
            ("reader", "return json.loads(document)", "return {'entries': [{'new': 1}]}"),
            ("reader", "return json.loads(document)", "return json.loads(document, object_hook=replace)"),
            ("reader", "def loads(document):", "def loads(document, json=custom_codec):"),
            ("reader", "def dumps(document):", "def dumps(document, json=custom_codec):"),
            ("reader", "return json.dumps(document)", "return json.dumps({})"),
            ("reader", "return json.dumps(document)", "return json.dumps(document, cls=Replacing)"),
            ("reader", "return json.dumps(document)", "return json.dumps(document, **custom_options)"),
            ("reader", "return json.dumps(document)", "return json.dumps(document, **{'cls': Replacing})"),
            ("store", "from pkg import reader", "import other_codec as reader"),
            ("store", "data[key] = value", "data[key] = {}"),
            ("model", "    pass", "    put = replacement"),
            ("model", "class Document(Storage):",
             "class Override:\n    def put(self, key, value): pass\nclass Earlier(Override): pass\nclass Document(Earlier, Storage):"),
            (test, "subject = Document()", "subject = Document.factory()"),
            (test, "subject = Document()", "Document.put = replacement\n    subject = Document()"),
            (test, "subject = Document()", "subject = Document()\n    subject.put = replacement"),
            ("writer", "class Normalizer:", "staticmethod = decorator\nclass Normalizer:"),
            ("writer", 'entry["new"]', 'entry["different"]'),
            ("writer", 'subject.put("entries", entries)', 'subject.put("other", entries)'),
            ("writer", 'subject.put("entries", entries)', 'other.put("entries", entries)'),
            ("writer", "    @staticmethod", "    @wrapper\n    @staticmethod"),
            ("writer", 'subject.put("entries", entries)', 'entries.clear()\n        subject.put("entries", entries)'),
        ]:
            with self.subTest(change=change):
                row = self.read([change])
                self.assertEqual(row["module"], "pkg/reader.py")
                self.assertNotIn("evidence_kind", row)
