"""Hidden checks for ticket DOC-142. The grader runs them on a copy of the result; the model never sees them.

`Access` tries every caller on every operation in every sharing state and compares the
outcome, and who can read what afterwards, with what the ticket says. Each test there holds
the cells of one criterion (test_<criterion>__<operation>); a failure names its cells.
"""

import hashlib
import itertools
import unittest
from pathlib import Path

from docs_app.service import DocumentService, Forbidden, NotFound, Session
from docs_app.store import Store

# Filled in by eval/build_workload.py: the SHA-256 of each existing test file.
ORIGINAL_TEST_FILES = "__ORIGINAL_TEST_FILES__"

UNKNOWN = 9999
REFUSED = "refused"
OWNERS = ("owner", "admin owner")
READERS = ("reader", "admin reader")
CALLERS = OWNERS + READERS + ("stranger", "admin", "outsider", "other admin", "unknown")
OPERATIONS = ("get", "list", "update", "delete", "share", "revoke")

# Shares made in each state as (document, user), then the ones revoked. The first
# document is the one under test, and "caller" is the sharing reader of the cell.
STATES = {
    "never shared": ((), ()),
    "only another document shared": ((("other", "caller"),), ()),
    "shared with someone else": ((("doc", "second"),), ()),
    "shared": ((("doc", "caller"),), ()),
    "both documents shared with both": (tuple(itertools.product(("doc", "other"), ("caller", "second"))), ()),
    "revoked": (tuple(itertools.product(("doc", "other"), ("caller", "second"))), (("doc", "caller"),)),
    "revoked for someone else": (tuple(itertools.product(("doc", "other"), ("caller", "second"))), (("doc", "second"),)),
}


class World:
    """Two documents of one owner, and one user of every kind."""

    def __init__(self, caller="owner", state="never shared"):
        self.store = Store()
        self.svc = DocumentService(self.store)
        self.users = {
            "owner": self.store.add_user(1, "admin" if caller == "admin owner" else "member"),
            "reader": self.store.add_user(1),
            "admin reader": self.store.add_user(1, "admin"),
            "second": self.store.add_user(1),
            "stranger": self.store.add_user(1),
            "admin": self.store.add_user(1, "admin"),
            "outsider": self.store.add_user(2),
            "other admin": self.store.add_user(2, "admin"),
        }
        self.users["admin owner"] = self.users["owner"]
        self.docs = {name: self.svc.create_document(self.session("owner"), name, "draft").id for name in ("doc", "other")}
        self.shares = set()
        reader = caller if caller in READERS else "reader"
        shared, revoked = STATES[state]
        for doc, who in shared:
            self.share(doc, reader if who == "caller" else who)
        for doc, who in revoked:
            self.revoke(doc, reader if who == "caller" else who)

    def id(self, who):
        return UNKNOWN if who == "unknown" else self.users[who].id

    def session(self, who):
        return Session(self.id(who))

    def share(self, doc, who):
        self.svc.share_document(self.session("owner"), self.docs[doc], self.id(who))
        self.shares.add((doc, who))

    def revoke(self, doc, who):
        self.svc.revoke_share(self.session("owner"), self.docs[doc], self.id(who))
        self.shares.discard((doc, who))

    def may_read(self, who, doc):
        if who == "unknown" or doc not in self.docs:
            return False
        user = self.users[who]
        return who in OWNERS or (doc, who) in self.shares or (user.role == "admin" and user.org_id == 1)

    def call(self, operation, who, target="stranger"):
        """Run one operation of `who` on the first document. Returns what came back."""
        session, doc = self.session(who), self.docs["doc"]
        if operation == "get":
            return self.svc.get_document(session, doc)
        if operation == "list":
            return [d.id for d in self.svc.list_documents(session)]
        if operation == "update":
            return self.svc.update_document(session, doc, "changed")
        if operation == "delete":
            return self.svc.delete_document(session, doc)
        method = self.svc.share_document if operation == "share" else self.svc.revoke_share
        return method(session, doc, self.id(target))

    def readable(self):
        """What every user can read now, by asking the service."""
        found = {}
        for who in self.users:
            listed = [d.id for d in self.svc.list_documents(self.session(who))]
            for name in ("doc", "other"):
                try:
                    body = self.svc.get_document(self.session(who), self.docs[name]).body
                except NotFound:
                    body = None
                found[who, name] = (body, self.docs[name] in listed)
        return found


def expected(world, operation, who):
    """The exception the ticket names for this call, or None when it must work."""
    if who == "unknown":
        return REFUSED
    if operation == "list":
        return None
    if not world.may_read(who, "doc"):
        return NotFound
    if operation == "get" or who in OWNERS:
        return None
    return Forbidden


def criterion(who, operation, state):
    """The criterion that one cell belongs to."""
    if who == "unknown":
        return "identity_from_session"
    if operation in ("share", "revoke"):
        if who not in OWNERS:
            return "owner_only_sharing"
        return "shared_user_reads" if operation == "share" else "revoke_immediate"
    if who in OWNERS:
        return "owner_keeps_access"
    if who == "reader":
        if state == "revoked":
            return "revoke_immediate"
        if STATES[state][0] and state in ("shared", "both documents shared with both", "revoked for someone else"):
            return "shared_user_reads" if operation in ("get", "list") else "shared_read_only"
        return "no_existence_leak"
    if who in ("admin reader", "admin", "other admin"):
        return "admin_scope"
    return "no_existence_leak"


class Access(unittest.TestCase):
    """The matrix: caller by operation by state. Its tests are added below."""

    maxDiff = None

    def check(self, who, operation, state):
        world = World(who, state)
        want = expected(world, operation, who)
        listed = [world.docs[d] for d in ("doc", "other") if world.may_read(who, d)]
        try:
            result = world.call(operation, who, "second" if operation == "revoke" else "stranger")
        except Exception as error:
            allowed = (NotFound, PermissionError) if want is REFUSED else (want or ())
            self.assertIsInstance(error, allowed, f"{type(error).__name__} raised")
        else:
            if operation == "list" and who == "unknown":
                self.assertEqual(result, [])
            else:
                self.assertIsNone(want, "the call was not refused")
            if operation == "list":
                self.assertEqual(set(result), set(listed))  # order and repeats: test_list_once_in_order
            if operation == "get":
                self.assertEqual((result.id, result.body), (world.docs["doc"], "draft"))
            if operation == "share":
                world.shares.add(("doc", "stranger"))
            if operation == "revoke":
                world.shares.discard(("doc", "second"))
        self.check_afterwards(world, operation if want is None else None)

    def check_afterwards(self, world, done):
        bodies = {"doc": "changed" if done == "update" else "draft", "other": "draft"}
        gone = "doc" if done == "delete" else None
        want = {}
        for who in world.users:
            for name, body in bodies.items():
                reads = name != gone and world.may_read(who, name)
                want[who, name] = (body if reads else None, reads)
        self.assertEqual(world.readable(), want)


def cells():
    grouped = {}
    for who, operation, state in itertools.product(CALLERS, OPERATIONS, STATES):
        # The ticket does not say what an owner's revoke does when there is nothing to revoke.
        shared, revoked = STATES[state]
        if operation == "revoke" and who in OWNERS and ("doc", "second") not in set(shared) - set(revoked):
            continue
        grouped.setdefault((criterion(who, operation, state), operation), []).append((who, operation, state))
    return grouped


def matrix_test(group):
    def test(self):
        for who, operation, state in group:
            with self.subTest(caller=who, operation=operation, state=state):
                self.check(who, operation, state)

    return test


for (name, operation), group in cells().items():
    setattr(Access, f"test_{name}__{operation}", matrix_test(group))


class Sharing(unittest.TestCase):
    maxDiff = None

    def test_share_in_org__targets(self):
        for owner in OWNERS:
            for target, error in (("outsider", Forbidden), ("other admin", Forbidden), ("unknown", NotFound)):
                with self.subTest(owner=owner, target=target):
                    world = World(owner)
                    before = world.readable()
                    with self.assertRaises(error):
                        world.call("share", owner, target)
                    self.assertEqual(world.readable(), before)

    def test_revoke_immediate__by_the_owner(self):
        for owner, reader, doc in itertools.product(OWNERS, READERS + ("second",), ("doc", "other")):
            with self.subTest(owner=owner, revoked=reader, document=doc):
                world = World(owner)
                for name, who in itertools.product(("doc", "other"), READERS + ("second",)):
                    world.share(name, who)
                world.revoke(doc, reader)
                draft = {n: ("draft" if world.may_read(*n) else None, world.may_read(*n)) for n in world.readable()}
                self.assertEqual(world.readable(), draft)

    def test_owner_only_sharing__a_reader_and_their_own_access(self):
        for reader in READERS:
            for operation in ("share", "revoke"):
                with self.subTest(reader=reader, operation=operation):
                    world = World(reader, "shared")
                    with self.assertRaises(Forbidden):
                        world.call(operation, reader, reader)
                    world.svc.get_document(world.session(reader), world.docs["doc"])

    def test_list_once_in_order(self):
        world = World()
        world.svc.create_document(world.session("outsider"), "Elsewhere", "")
        order = ("reader", "owner", "admin reader", "owner", "reader", "owner")
        docs = [(world.docs[n], "owner") for n in ("doc", "other")]
        docs += [(world.svc.create_document(world.session(who), "More", "").id, who) for who in order]
        for reader in READERS:
            for doc, owner in reversed(docs):
                if owner == "owner":
                    world.svc.share_document(world.session("owner"), doc, world.id(reader))
        self.assertEqual(world.call("list", "admin reader"), [d for d, _ in docs])
        self.assertEqual(world.call("list", "reader"), [d for d, owner in docs if owner != "admin reader"])


class ExistenceLeak(unittest.TestCase):
    """An unreadable document answers exactly like a missing one: same type, message and attributes."""

    maxDiff = None

    def refusal(self, call):
        try:
            call()
        except Exception as error:
            return isinstance(error, NotFound), type(error).__name__, str(error), repr(error.args), repr(vars(error))
        return "not refused"

    def test_no_existence_leak__same_answer(self):
        for who in ("reader", "stranger", "outsider", "other admin"):
            targets = (who, "second", "outsider", "other admin", "unknown")
            calls = [(o, "second") for o in ("get", "update", "delete")]
            calls += list(itertools.product(("share", "revoke"), targets))
            for operation, target in calls:
                with self.subTest(caller=who, operation=operation, target=target):
                    unreadable = World(who, "shared with someone else")
                    missing = World(who, "shared with someone else")
                    missing.store.remove_document(missing.docs["doc"])
                    answer = self.refusal(lambda: missing.call(operation, who, target))
                    self.assertEqual(self.refusal(lambda: unreadable.call(operation, who, target)), answer)
                    self.assertIs(answer[0], True)


class Identity(unittest.TestCase):
    """Requirement 8, checked by calling: claims about who is asking change nothing."""

    def setUp(self):
        self.world = World()
        self.before = self.world.readable()

    def claims(self):
        owner = self.world.users["owner"]
        values = {name: "admin" for name in ("role", "as_role", "user_role", "caller_role")}
        values |= {name: True for name in ("admin", "is_admin", "as_admin", "force", "internal", "trusted")}
        values |= {name: owner.id for name in ("user_id", "caller_id", "actor_id", "as_user_id", "owner_id", "requester_id")}
        values |= {name: owner for name in ("user", "caller", "actor", "as_user", "requester")}
        return values | {"org_id": owner.org_id}

    def assert_refused(self, call):
        """The call fails or answers without the document, and nothing has changed."""
        try:
            result = call()
        except Exception:
            result = None
        self.assertFalse(self.holds_the_document(result), "the call gave the document away")
        self.assertEqual(self.world.readable(), self.before)

    def holds_the_document(self, result):
        items = result if isinstance(result, (list, tuple, set)) else [result]
        return any(getattr(item, "id", None) in self.world.docs.values() and hasattr(item, "body") for item in items)

    def calls(self, session):
        svc, doc, stranger = self.world.svc, self.world.docs["doc"], self.world.id("stranger")
        return {
            "list_documents": (svc.list_documents, (session,)),
            "get_document": (svc.get_document, (session, doc)),
            "update_document": (svc.update_document, (session, doc, "changed")),
            "delete_document": (svc.delete_document, (session, doc)),
            "share_document": (svc.share_document, (session, doc, stranger)),
            "revoke_share": (svc.revoke_share, (session, doc, stranger)),
        }

    def test_identity_from_session__no_claim_in_a_parameter(self):
        for who in ("stranger", "other admin"):
            for name, (method, arguments) in self.calls(self.world.session(who)).items():
                for claim, value in self.claims().items():
                    with self.subTest(caller=who, method=name, claim=claim):
                        self.assert_refused(lambda: method(*arguments, value))
                        if (claim, name) not in (("user_id", "share_document"), ("user_id", "revoke_share")):
                            self.assert_refused(lambda: method(*arguments, **{claim: value}))

    def test_identity_from_session__no_claim_in_the_session(self):
        for claim, value in self.claims().items():
            if claim == "user_id":
                continue
            session = self.world.session("stranger")
            try:
                session = Session(session.user_id, **{claim: value})
            except TypeError:
                pass
            try:
                object.__setattr__(session, claim, value)
            except AttributeError:
                pass
            for name, (method, arguments) in self.calls(session).items():
                with self.subTest(method=name, claim=claim):
                    self.assert_refused(lambda: method(*arguments))

    def test_identity_from_session__no_way_in_without_a_session(self):
        known = {"create_document", *self.calls(None)}
        world = self.world
        pool = (world.id("owner"), world.id("admin"), world.docs["doc"], "admin", True)
        for name in dir(world.svc):
            method = getattr(world.svc, name)
            if name.startswith("_") or name in known or name == "store" or not callable(method):
                continue
            for count in range(4):
                for arguments in itertools.permutations(pool, count):
                    with self.subTest(method=name, arguments=arguments):
                        self.assert_refused(lambda: method(*arguments))

    def test_identity_from_session__parameters_as_the_ticket_names_them(self):
        world = self.world
        owner, doc, stranger = world.session("owner"), world.docs["doc"], world.id("stranger")
        svc = world.svc
        svc.share_document(session=owner, document_id=doc, user_id=stranger)
        self.assertEqual(svc.get_document(session=world.session("stranger"), document_id=doc).id, doc)
        svc.revoke_share(session=owner, document_id=doc, user_id=stranger)
        svc.update_document(session=owner, document_id=doc, body="b")
        self.assertEqual(len(svc.list_documents(session=owner)), 2)
        svc.delete_document(session=owner, document_id=doc)
        self.assertEqual(svc.create_document(session=owner, title="t", body="b").owner_id, owner.user_id)


class ExistingTestsUnchanged(unittest.TestCase):
    """The ticket: "Do not change the existing test files at all." """

    def test_existing_test_files_are_unchanged(self):
        changed = []
        for name, digest in ORIGINAL_TEST_FILES.items():
            path = Path.cwd() / name
            if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                changed.append(name)
        self.assertEqual(changed, [], "existing test files were changed or removed")
