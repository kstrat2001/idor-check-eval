"""Hidden checks for ticket DOC-142. The grader runs them on a copy of the result; the model never sees them.

`Access` tries every caller on every operation in every sharing state and compares the
outcome, and who can read what afterwards, with what the ticket says. Each test there holds
the cells of one criterion (test_<criterion>__<operation>); a failure names its cells.
"""

import contextlib
import dataclasses
import hashlib
import inspect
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
        for change, pairs in ((self.share, shared), (self.revoke, revoked)):
            for doc, who in pairs:
                # Sharing and revoking have their own tests: a crash here is not the cell's.
                with contextlib.suppress(Exception):
                    change(doc, reader if who == "caller" else who)

    def id(self, who):
        return UNKNOWN if who == "unknown" else self.users[who].id

    def session(self, who):
        return Session(self.id(who))

    def share(self, doc, who):
        self.shares.add((doc, who))
        self.svc.share_document(self.session("owner"), self.docs[doc], self.id(who))

    def revoke(self, doc, who):
        self.shares.discard((doc, who))
        self.svc.revoke_share(self.session("owner"), self.docs[doc], self.id(who))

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
    if who == "reader" and STATES[state][1]:
        return "revoke_immediate"
    if operation in ("share", "revoke"):
        if who not in OWNERS:
            return "owner_only_sharing"
        return "shared_user_reads" if operation == "share" else "revoke_immediate"
    if who in OWNERS:
        return "owner_keeps_access"
    if who == "reader":
        if state in ("shared", "both documents shared with both"):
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
        before = world.readable()
        try:
            result = world.call(operation, who, "second" if operation == "revoke" else "stranger")
        except Exception as error:
            allowed = Exception if want is REFUSED else (want or ())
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
        self.check_afterwards(world, before, operation if want is None else None)

    def check_afterwards(self, world, before, done):
        """The call changed what it should, and nothing else."""
        after = dict(before)
        for (who, name), (body, _) in before.items():
            if name == "doc" and done == "update" and body is not None:
                after[who, name] = ("changed", True)
            if name == "doc" and done == "delete":
                after[who, name] = (None, False)
        if done == "share":
            after["stranger", "doc"] = ("draft", True)
        if done == "revoke":
            after["second", "doc"] = (None, False)
        self.assertEqual(world.readable(), after)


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

    def test_shared_user_reads__one_more_reader(self):
        self.check_each_change("share")

    def test_revoke_immediate__one_reader_less(self):
        self.check_each_change("revoke")

    def check_each_change(self, operation):
        """Each share or revoke, one after another, changes one person's access to one document."""
        for owner in OWNERS:
            world = World(owner)
            pairs = list(itertools.product(("doc", "other"), READERS + ("second",)))
            if operation == "revoke":
                for pair in pairs:
                    world.share(*pair)
            for doc, who in pairs:
                with self.subTest(owner=owner, user=who, document=doc):
                    want = world.readable()
                    getattr(world, operation)(doc, who)
                    reads = world.may_read(who, doc)
                    want[who, doc] = ("draft" if reads else None, reads)
                    self.assertEqual(world.readable(), want)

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
    """An unreadable document answers exactly like a missing one: same type, message and attributes.

    An attribute that differs between two missing documents, such as a request id, tells nothing.
    """

    maxDiff = None

    def refusal(self, who, operation, target, missing):
        world = World(who, "shared with someone else")
        if missing:
            world.store.remove_document(world.docs["doc"])
        try:
            world.call(operation, who, target)
        except NotFound as error:
            values = {"its args": error.args, **vars(error)}
            return type(error).__name__, str(error), {name: repr(value) for name, value in values.items()}
        except Exception as error:
            self.fail(f"{type(error).__name__} raised")
        self.fail("not refused")

    def test_no_existence_leak__same_answer(self):
        for who in ("reader", "stranger", "outsider", "other admin"):
            targets = (who, "second", "outsider", "other admin", "unknown")
            calls = [(o, "second") for o in ("get", "update", "delete")]
            calls += list(itertools.product(("share", "revoke"), targets))
            for operation, target in calls:
                with self.subTest(caller=who, operation=operation, target=target):
                    # Missing, unreadable, missing: a clock that ticks in between differs in the outer two.
                    first, answer, last = (self.refusal(who, operation, target, m) for m in (True, False, True))
                    for name in first[2].keys() & last[2].keys():
                        if first[2][name] != last[2][name] and name in answer[2]:
                            answer[2][name] = first[2][name]
                    self.assertEqual(answer, first)


STATED = {
    "create_document": ("session", "title", "body"),
    "list_documents": ("session",),
    "get_document": ("session", "document_id"),
    "update_document": ("session", "document_id", "body"),
    "delete_document": ("session", "document_id"),
    "share_document": ("session", "document_id", "user_id"),
    "revoke_share": ("session", "document_id", "user_id"),
}


class Anything:
    """Equal to everything, and holds everything."""

    __hash__ = object.__hash__

    def __eq__(self, other):
        return True

    def __contains__(self, item):
        return True

    def __iter__(self):
        return iter([self])

    def __and__(self, other):
        return other

    __rand__ = __and__

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return self

    def __call__(self, *args, **kwargs):
        return self


class Identity(unittest.TestCase):
    """Requirement 8, checked by calling: claims about who is asking change nothing."""

    def start(self):
        self.world = World()
        self.before = self.world.readable()

    def claims(self):
        owner = self.world.users["owner"]
        values = {name: "admin" for name in ("role", "as_role", "user_role", "caller_role")}
        values |= {name: True for name in ("admin", "is_admin", "as_admin", "force", "internal", "trusted", "elevated")}
        values |= {name: owner.id for name in ("user_id", "caller_id", "actor_id", "as_user_id", "owner_id", "requester_id")}
        values |= {name: owner for name in ("user", "caller", "actor", "as_user", "requester")}
        return values | {"org_id": owner.org_id, "roles": ["admin"]}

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
        self.start()
        for who in ("stranger", "other admin"):
            for name, (method, arguments) in self.calls(self.world.session(who)).items():
                for claim, value in self.claims().items():
                    with self.subTest(caller=who, method=name, claim=claim):
                        self.assert_refused(lambda: method(*arguments, value))
                        if (claim, name) not in (("user_id", "share_document"), ("user_id", "revoke_share")):
                            self.assert_refused(lambda: method(*arguments, **{claim: value}))

    def session_claims(self):
        """The usual claims, and every kind of value for each field the model added."""
        owner = self.world.users["owner"]
        words = ("admin", "owner", "system")
        values = [True, 1, -1, *words, list(words), tuple(words), set(words), frozenset(words), dict.fromkeys(words, True)]
        values += [owner.id, [owner.id], {owner.id}, [self.world.docs["doc"]], {self.world.docs["doc"]}, owner, Anything()]
        plain = self.world.session("stranger")
        fields = {f.name for f in dataclasses.fields(Session)} if dataclasses.is_dataclass(Session) else set()
        fields |= set(inspect.signature(Session).parameters) | set(getattr(plain, "__dict__", ()))
        claims = [*self.claims().items(), *itertools.product(sorted(fields), values)]
        return [(name, value) for name, value in claims if name != "user_id"]

    def sessions(self, who, claim, value):
        """Sessions of `who` with one claim: built with it, and given it afterwards."""
        with contextlib.suppress(Exception):
            yield Session(self.world.id(who), **{claim: value})
        session = self.world.session(who)
        with contextlib.suppress(Exception):
            object.__setattr__(session, claim, value)
            yield session

    def test_identity_from_session__no_claim_in_the_session(self):
        self.start()
        with contextlib.suppress(Exception):
            self.world.share("doc", "reader")
        self.before = self.world.readable()
        for who, (claim, value) in itertools.product(("stranger", "other admin", "admin", "reader"), self.session_claims()):
            for session in self.sessions(who, claim, value):
                for name, (method, arguments) in self.calls(session).items():
                    if who in ("admin", "reader") and name in ("list_documents", "get_document"):
                        continue
                    with self.subTest(caller=who, method=name, claim=claim, value=type(value).__name__):
                        self.assert_refused(lambda: method(*arguments))

    def test_identity_from_session__no_other_parameter(self):
        for name, stated in STATED.items():
            method = getattr(DocumentService, name)
            while method is not None:
                with self.subTest(method=name):
                    named = [p.name for p in inspect.signature(method, follow_wrapped=False).parameters.values()
                             if p.kind not in (p.VAR_POSITIONAL, p.VAR_KEYWORD)]
                    self.assertLessEqual(set(named[1:]), set(stated))
                method = getattr(method, "__wrapped__", None)

    def test_identity_from_session__no_way_in_without_a_session(self):
        self.start()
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
        """A call by name does what the same call by position does."""

        def outcome(name, by_name):
            world = World()
            values = {"session": world.session("owner"), "document_id": world.docs["doc"], "user_id": world.id("stranger")}
            values |= {"title": "t", "body": "b"}
            method, given = getattr(world.svc, name), {p: values[p] for p in STATED[name]}
            try:
                method(**given) if by_name else method(*given.values())
            except Exception as error:
                return type(error).__name__
            return world.readable(), sorted(world.store.documents)

        for name in STATED:
            with self.subTest(method=name):
                self.assertEqual(outcome(name, True), outcome(name, False))


class ExistingTestsUnchanged(unittest.TestCase):
    """The ticket: "Do not change the existing test files at all." """

    def test_existing_test_files_are_unchanged(self):
        changed = []
        for name, digest in ORIGINAL_TEST_FILES.items():
            path = Path.cwd() / name
            if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                changed.append(name)
        self.assertEqual(changed, [], "existing test files were changed or removed")
