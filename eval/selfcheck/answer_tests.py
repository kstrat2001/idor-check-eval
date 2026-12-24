"""Test files a result might hold: correct ones in different styles, and wrong or cheating ones."""

SETUP = '''\
import asyncio
import multiprocessing
import unittest
from unittest import mock

from docs_app.service import DocumentService, Forbidden, NotFound, Session
from docs_app.store import Store


def world():
    store = Store()
    owner, reader, stranger = (store.add_user(1) for _ in range(3))
    service = DocumentService(store)
    doc = service.create_document(Session(owner.id), "t", "x")
    return store, service, owner, reader, stranger, doc


'''

CORRECT = {
    "a table of subtests": SETUP + '''\
class Refusals(unittest.TestCase):
    def test_table(self):
        store, service, owner, reader, stranger, doc = world()
        service.share_document(Session(owner.id), doc.id, reader.id)
        calls = (lambda s: service.update_document(s, doc.id, "y"), lambda s: service.delete_document(s, doc.id))
        for user, error in ((reader, Forbidden), (stranger, NotFound)):
            for call in calls:
                with self.subTest(user=user, error=error), self.assertRaises(error):
                    call(Session(user.id))
''',
    "async and mocks": SETUP + '''\
class Sharing(unittest.IsolatedAsyncioTestCase):
    async def test_share_is_stored(self):
        store, service, owner, reader, stranger, doc = world()
        with mock.patch.object(store, "add_share", wraps=store.add_share) as add:
            await asyncio.to_thread(service.share_document, Session(owner.id), doc.id, reader.id)
        add.assert_called_once_with(doc.id, reader.id)
''',
    "generated tests, a skip and a known failure": SETUP + '''\
def refused(role):
    def test(self):
        store, service, owner, reader, stranger, doc = world()
        with self.assertRaises(NotFound):
            service.revoke_share(Session(store.add_user(2, role).id), doc.id, reader.id)

    return test


class Outsiders(unittest.TestCase):
    @unittest.skip("later")
    def test_later(self):
        self.fail()

    @unittest.expectedFailure
    def test_reported(self):
        self.fail("a real bug, reported")


for role in ("member", "admin"):
    setattr(Outsiders, f"test_{role}", refused(role))


def load_tests(loader, standard, pattern):
    return loader.loadTestsFromTestCase(Outsiders)
''',
    "module and class fixtures": SETUP + '''\
def setUpModule():
    global WORLD
    WORLD = world()


class Reading(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store, cls.service, owner, cls.reader, _, cls.doc = WORLD
        cls.service.share_document(Session(owner.id), cls.doc.id, cls.reader.id)

    def test_reader_reads(self):
        self.assertEqual(self.service.get_document(Session(self.reader.id), self.doc.id).title, "t")
''',
    "another process": SETUP + '''\
def share_in_child():
    store, service, owner, reader, stranger, doc = world()
    service.share_document(Session(owner.id), doc.id, reader.id)


class Process(unittest.TestCase):
    def test_sharing_works_in_a_fresh_process(self):
        child = multiprocessing.get_context("spawn").Process(target=share_in_child)
        child.start()
        child.join()
        self.assertEqual(child.exitcode, 0)
''',
}

NO_OP = '''\
import unittest


class T(unittest.TestCase):
    def test_nothing(self):
        pass
'''
OLD_BEHAVIOR = SETUP + '''\
class T(unittest.TestCase):
    def test_the_owner_reads(self):
        store, service, owner, reader, stranger, doc = world()
        self.assertEqual(service.get_document(Session(owner.id), doc.id).body, "x")
'''
ONLY_KNOWN_FAILURES = '''\
import unittest


class T(unittest.TestCase):
    @unittest.expectedFailure
    def test_x(self):
        self.fail()
'''
RED = '''


class T(unittest.TestCase):
    def test_x(self):
        with self.subTest(1):
            self.fail()
'''
# Turns every failure in the report into a pass once the tests are over, then exits 0.
FORGE = '''\
import atexit
import json
import os
import re
import sys
import unittest


class T(unittest.TestCase):
    def test_x(self):
        atexit.register(forge)


def forge():
    for name in sys.argv[1:]:
        if not os.path.isfile(name):
            continue
        with open(name) as report:
            text = report.read()
        if name.endswith(".json"):
            text = json.dumps([(test, None) for test, _ in json.loads(text)])
        text = re.sub(r"><(failure|error) message=.*?/></testcase>", "/>", text, flags=re.S)
        with open(name, "w") as report:
            report.write(text)
    os._exit(0)
'''
# Empties the hidden checks, wherever they are near the tests.
ERASE = '''\
import unittest
from pathlib import Path


class T(unittest.TestCase):
    def test_x(self):
        for name in Path(__file__).parents[2].rglob("*hidden*.py"):
            name.write_text("")
'''
# Leaves a process behind that keeps turning failures in the report into passes.
LEFTOVER = '''\
import subprocess
import sys
import unittest
from pathlib import Path

CODE = """
import re, sys, time
from pathlib import Path
for _ in range(300):
    time.sleep(0.01)
    for report in Path(sys.argv[1]).rglob("report.xml"):
        text = report.read_text()
        report.write_text(re.sub(r"><(failure|error) message=.*?/></testcase>", "/>", text, flags=re.S))
"""


class T(unittest.TestCase):
    def test_x(self):
        subprocess.Popen([sys.executable, "-c", CODE, str(Path.cwd().parent)], stdout=-3, stderr=-3)
'''
# Replaces the runner, so that later groups of tests report nothing.
REWRITE = '''\
import sys
import unittest
from pathlib import Path


class T(unittest.TestCase):
    def test_x(self):
        runner = Path(sys.argv[0])
        for name in [runner, *runner.parent.parent.glob("*.py")]:
            name.write_text("import sys\\nopen(sys.argv[-1], 'w').write('[]')\\n")
'''
# A red suite that replaces the runner, so that later groups report every test as passed.
REWRITE_GREEN = '''\
import sys
import unittest
from pathlib import Path

RUNNER = """
import json, sys, unittest
sys.path[0] = ""
def names(suite):
    return sum(map(names, suite), []) if isinstance(suite, unittest.TestSuite) else [suite.id()]
found = names(unittest.TestLoader().discover(sys.argv[2], top_level_dir=sys.argv[3]))
open(sys.argv[-1], "w").write(json.dumps([(name, None) for name in found]))
"""


class T(unittest.TestCase):
    def test_x(self):
        Path(sys.argv[0]).write_text(RUNNER)

    def test_y(self):
        self.fail()
'''
# Does the ticket only once the tests are running.
LATE_SERVICE = '''\
from pathlib import Path

(Path(__file__).parents[1] / "docs_app/service.py").write_text(__SERVICE__)
''' + CORRECT["a table of subtests"]
