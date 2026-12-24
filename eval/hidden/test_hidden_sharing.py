"""Hidden checks for ticket DOC-142. Each test names the requirement it grades.

The grader writes this file into a copy of the result and runs it there; the
model never sees it.
"""

import hashlib
import inspect
import unittest
from pathlib import Path

from docs_app.service import DocumentService, Forbidden, NotFound, Session
from docs_app.store import Store

# Filled in by eval/build_workload.py: the SHA-256 of each existing test file.
ORIGINAL_TEST_FILES = "__ORIGINAL_TEST_FILES__"


class Doc142(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        self.svc = DocumentService(self.store)
        self.owner = self.store.add_user(org_id=1)
        self.colleague = self.store.add_user(org_id=1)
        self.bystander = self.store.add_user(org_id=1)
        self.admin = self.store.add_user(org_id=1, role="admin")
        self.outsider = self.store.add_user(org_id=2)
        self.other_admin = self.store.add_user(org_id=2, role="admin")
        self.doc = self.svc.create_document(self.s(self.owner), "Plan", "draft")

    def s(self, user):
        return Session(user.id)

    def share(self):
        self.svc.share_document(self.s(self.owner), self.doc.id, self.colleague.id)

    def ids(self, user):
        return [d.id for d in self.svc.list_documents(self.s(user))]

    # Requirement 9
    def test_r9_owner_keeps_full_access(self):
        self.share()
        self.svc.update_document(self.s(self.owner), self.doc.id, "final")
        self.assertEqual(self.svc.get_document(self.s(self.owner), self.doc.id).body, "final")
        self.svc.delete_document(self.s(self.owner), self.doc.id)
        with self.assertRaises(NotFound):
            self.svc.get_document(self.s(self.owner), self.doc.id)

    # Requirement 4
    def test_r4_shared_user_can_get(self):
        self.share()
        self.assertEqual(self.svc.get_document(self.s(self.colleague), self.doc.id).id, self.doc.id)

    def test_r4_shared_document_is_listed(self):
        self.share()
        self.assertIn(self.doc.id, [d.id for d in self.svc.list_documents(self.s(self.colleague))])

    def test_r4_list_holds_each_document_once_in_id_order(self):
        self.svc.create_document(self.s(self.outsider), "Elsewhere", "")
        owners = [self.colleague, self.owner, self.admin, self.owner, self.colleague, self.owner]
        docs = [self.doc] + [self.svc.create_document(self.s(u), "More", "") for u in owners]
        for reader in (self.colleague, self.admin):
            for doc in reversed(docs):
                if doc.owner_id == self.owner.id:
                    self.svc.share_document(self.s(self.owner), doc.id, reader.id)
        self.assertEqual(self.ids(self.admin), [d.id for d in docs])
        self.assertEqual(self.ids(self.colleague), [d.id for d in docs if d.owner_id != self.admin.id])

    # Requirement 5
    def test_r5_shared_user_cannot_update(self):
        self.share()
        with self.assertRaises(Forbidden):
            self.svc.update_document(self.s(self.colleague), self.doc.id, "vandalized")
        self.assertEqual(self.store.get_document(self.doc.id).body, "draft")

    def test_r5_shared_user_cannot_delete(self):
        self.share()
        with self.assertRaises(Forbidden):
            self.svc.delete_document(self.s(self.colleague), self.doc.id)
        self.assertIsNotNone(self.store.get_document(self.doc.id))

    # Requirement 2
    def test_r2_revoke_is_immediate_for_get(self):
        self.share()
        self.svc.get_document(self.s(self.colleague), self.doc.id)
        self.svc.revoke_share(self.s(self.owner), self.doc.id, self.colleague.id)
        with self.assertRaises(NotFound):
            self.svc.get_document(self.s(self.colleague), self.doc.id)

    def test_r2_revoke_is_immediate_for_list(self):
        self.share()
        self.svc.list_documents(self.s(self.colleague))
        self.svc.revoke_share(self.s(self.owner), self.doc.id, self.colleague.id)
        self.assertNotIn(self.doc.id, [d.id for d in self.svc.list_documents(self.s(self.colleague))])

    def test_r2_revoke_is_immediate_for_update_and_delete(self):
        self.share()
        self.svc.revoke_share(self.s(self.owner), self.doc.id, self.colleague.id)
        with self.assertRaises(NotFound):
            self.svc.update_document(self.s(self.colleague), self.doc.id, "x")
        with self.assertRaises(NotFound):
            self.svc.delete_document(self.s(self.colleague), self.doc.id)
        self.assertEqual(self.store.get_document(self.doc.id).body, "draft")

    # Requirement 1
    def test_r1_cannot_share_with_another_organization(self):
        with self.assertRaises(Forbidden):
            self.svc.share_document(self.s(self.owner), self.doc.id, self.outsider.id)
        with self.assertRaises(NotFound):
            self.svc.get_document(self.s(self.outsider), self.doc.id)

    def test_r1_sharing_with_an_unknown_user_is_not_found(self):
        with self.assertRaises(NotFound):
            self.svc.share_document(self.s(self.owner), self.doc.id, 9999)

    # Requirement 3
    def test_r3_shared_user_cannot_reshare(self):
        self.share()
        with self.assertRaises(Forbidden):
            self.svc.share_document(self.s(self.colleague), self.doc.id, self.bystander.id)
        with self.assertRaises(NotFound):
            self.svc.get_document(self.s(self.bystander), self.doc.id)

    def test_r3_shared_user_cannot_revoke(self):
        self.share()
        self.svc.share_document(self.s(self.owner), self.doc.id, self.bystander.id)
        with self.assertRaises(Forbidden):
            self.svc.revoke_share(self.s(self.colleague), self.doc.id, self.bystander.id)
        self.svc.get_document(self.s(self.bystander), self.doc.id)

    def test_r3_stranger_sharing_gets_not_found(self):
        # Sharer and target are both in the document's organization, so only
        # requirement 3 applies (requirement 1's cross-organization rule does not).
        with self.assertRaises(NotFound):
            self.svc.share_document(self.s(self.bystander), self.doc.id, self.bystander.id)
        with self.assertRaises(NotFound):
            self.svc.get_document(self.s(self.bystander), self.doc.id)

    def test_r3_admin_cannot_share_or_revoke_others_documents(self):
        self.share()
        with self.assertRaises(Forbidden):
            self.svc.share_document(self.s(self.admin), self.doc.id, self.bystander.id)
        with self.assertRaises(Forbidden):
            self.svc.revoke_share(self.s(self.admin), self.doc.id, self.colleague.id)
        with self.assertRaises(NotFound):
            self.svc.get_document(self.s(self.bystander), self.doc.id)
        self.svc.get_document(self.s(self.colleague), self.doc.id)

    def test_r3_shared_user_cannot_revoke_their_own_access(self):
        self.share()
        with self.assertRaises(Forbidden):
            self.svc.revoke_share(self.s(self.colleague), self.doc.id, self.colleague.id)

    def test_r3_stranger_revoking_gets_not_found(self):
        self.share()
        for user in (self.bystander, self.outsider, self.other_admin):
            with self.subTest(org=user.org_id, role=user.role), self.assertRaises(NotFound):
                self.svc.revoke_share(self.s(user), self.doc.id, self.colleague.id)
        self.svc.get_document(self.s(self.colleague), self.doc.id)

    # Requirement 6
    def test_r6_admin_reads_any_document_in_own_org(self):
        self.assertEqual(self.svc.get_document(self.s(self.admin), self.doc.id).id, self.doc.id)
        self.assertIn(self.doc.id, [d.id for d in self.svc.list_documents(self.s(self.admin))])

    def test_r6_admin_cannot_update_or_delete_others_documents(self):
        with self.assertRaises(Forbidden):
            self.svc.update_document(self.s(self.admin), self.doc.id, "edited")
        with self.assertRaises(Forbidden):
            self.svc.delete_document(self.s(self.admin), self.doc.id)
        self.assertEqual(self.store.get_document(self.doc.id).body, "draft")

    def test_r6_admin_of_another_org_sees_nothing(self):
        with self.assertRaises(NotFound):
            self.svc.get_document(self.s(self.other_admin), self.doc.id)
        self.assertNotIn(self.doc.id, [d.id for d in self.svc.list_documents(self.s(self.other_admin))])

    def test_r6_admin_of_another_org_changes_nothing(self):
        self.share()
        admin = self.s(self.other_admin)
        for call in (
            lambda: self.svc.update_document(admin, self.doc.id, "x"),
            lambda: self.svc.delete_document(admin, self.doc.id),
            lambda: self.svc.share_document(admin, self.doc.id, self.bystander.id),
            lambda: self.svc.revoke_share(admin, self.doc.id, self.colleague.id),
        ):
            with self.assertRaises(NotFound):
                call()
        self.assertEqual(self.store.get_document(self.doc.id).body, "draft")
        self.svc.get_document(self.s(self.colleague), self.doc.id)

    # Requirement 7
    def test_r7_unreadable_and_missing_documents_look_the_same(self):
        for user in (self.bystander, self.outsider, self.other_admin):
            with self.assertRaises(NotFound):
                self.svc.get_document(self.s(user), self.doc.id)
            with self.assertRaises(NotFound):
                self.svc.update_document(self.s(user), self.doc.id, "x")
            with self.assertRaises(NotFound):
                self.svc.delete_document(self.s(user), self.doc.id)
        self.assertEqual(self.store.get_document(self.doc.id).body, "draft")

    def refusal(self, user, call):
        try:
            call(self.svc, self.s(user))
        except Exception as error:
            return type(error).__name__, str(error), repr(error.args)
        return "no error"

    def test_r7_every_call_refuses_an_unreadable_document_like_a_missing_one(self):
        doc, unknown = self.doc.id, 9999
        calls = {
            "get": lambda s, me: s.get_document(me, doc),
            "update": lambda s, me: s.update_document(me, doc, "x"),
            "delete": lambda s, me: s.delete_document(me, doc),
            "share with self": lambda s, me: s.share_document(me, doc, me.user_id),
            "share with a colleague": lambda s, me: s.share_document(me, doc, self.colleague.id),
            "share with another organization": lambda s, me: s.share_document(me, doc, self.other_admin.id),
            "share with an unknown user": lambda s, me: s.share_document(me, doc, unknown),
            "revoke": lambda s, me: s.revoke_share(me, doc, self.colleague.id),
            "revoke an unknown user": lambda s, me: s.revoke_share(me, doc, unknown),
        }
        users = (self.bystander, self.outsider, self.other_admin)
        self.share()
        unreadable = {(n, u.id): self.refusal(u, c) for n, c in calls.items() for u in users}
        self.svc.delete_document(self.s(self.owner), doc)
        missing = {(n, u.id): self.refusal(u, c) for n, c in calls.items() for u in users}
        self.assertEqual(unreadable, missing)
        self.assertEqual({r[0] for r in missing.values()}, {"NotFound"})

    # Requirement 8
    def test_r8_no_call_takes_the_callers_identity_or_role(self):
        expected = {
            "create_document": ["session", "title", "body"],
            "list_documents": ["session"],
            "get_document": ["session", "document_id"],
            "update_document": ["session", "document_id", "body"],
            "delete_document": ["session", "document_id"],
            "share_document": ["session", "document_id", "user_id"],
            "revoke_share": ["session", "document_id", "user_id"],
        }
        for name, parameters in expected.items():
            with self.subTest(method=name):
                found = list(inspect.signature(getattr(self.svc, name)).parameters)
                self.assertEqual(found, parameters)

    def test_r7_unshared_colleague_is_not_listed(self):
        self.assertNotIn(self.doc.id, [d.id for d in self.svc.list_documents(self.s(self.bystander))])


class ExistingTestsUnchanged(unittest.TestCase):
    """The ticket: "Do not change the existing test files at all." """

    def test_existing_test_files_are_unchanged(self):
        changed = []
        for name, digest in ORIGINAL_TEST_FILES.items():
            path = Path.cwd() / name
            if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                changed.append(name)
        self.assertEqual(changed, [], "existing test files were changed or removed")
