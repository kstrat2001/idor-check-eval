"""A correct DOC-142 service body, and the edits that make it wrong or merely different.

`BODY` replaces everything from `list_documents` on in docs_app/service.py.
"""

BODY = '''\
    def _can_read(self, user, doc):
        if doc.owner_id == user.id or self.store.is_shared_with(doc.id, user.id):
            return True
        return user.role == "admin" and user.org_id == doc.org_id

    def _readable(self, session, document_id):
        user = self._user(session)
        doc = self.store.get_document(document_id)
        if doc is None or not self._can_read(user, doc):
            raise NotFound(document_id)
        return doc

    def _owned(self, session, document_id):
        doc = self._readable(session, document_id)
        if doc.owner_id != session.user_id:
            raise Forbidden(document_id)
        return doc

    def list_documents(self, session):
        user = self._user(session)
        return [d for _, d in sorted(self.store.documents.items()) if self._can_read(user, d)]

    def get_document(self, session, document_id):
        return self._readable(session, document_id)

    def update_document(self, session, document_id, body):
        doc = self._owned(session, document_id)
        doc.body = body
        return doc

    def delete_document(self, session, document_id):
        self.store.remove_document(self._owned(session, document_id).id)

    def share_document(self, session, document_id, user_id):
        doc = self._owned(session, document_id)
        target = self.store.get_user(user_id)
        if target is None:
            raise NotFound(user_id)
        if target.org_id != doc.org_id:
            raise Forbidden(user_id)
        self.store.add_share(document_id, user_id)

    def revoke_share(self, session, document_id, user_id):
        self._owned(session, document_id)
        self.store.remove_share(document_id, user_id)
'''

SHARE = '''\
        doc = self._owned(session, document_id)
        target = self.store.get_user(user_id)
        if target is None:
            raise NotFound(user_id)
        if target.org_id != doc.org_id:
            raise Forbidden(user_id)
'''
REVOKE = '''\
        self._owned(session, document_id)
        self.store.remove_share(document_id, user_id)
'''
OWNED = '''\
        doc = self._readable(session, document_id)
        if doc.owner_id != session.user_id:
'''
LIST = "return [d for _, d in sorted(self.store.documents.items()) if self._can_read(user, d)]"
JOINED_LIST = '''\
docs = self.store.documents_owned_by(user.id) + self.store.documents_shared_with(user.id)
        if user.role == "admin":
            docs += self.store.documents_in_org(user.org_id)
        return '''
REFUSE = '''\
        if doc is None or not self._can_read(user, doc):
            raise NotFound(document_id)
'''
FIND = '''\
        user = self._user(session)
        doc = self.store.get_document(document_id)
        if doc is None:
            raise NotFound(document_id)
'''
ADMIN_MAY = '''\
        doc = self._readable(session, document_id)
        user = self._user(session)
        if doc.owner_id != user.id and user.role != "admin":
            raise Forbidden(document_id)
'''
OTHER_ADMIN = '''\
        user = self._user(session)
        doc = self.store.get_document(document_id)
        if doc is not None and user.role == "admin" and doc.org_id != user.org_id:
'''
GET = "def get_document(self, session, document_id):\n"

# Name to (old, new) pairs.
CORRECT = {
    "live objects": [],
    "copies": [
        (GET + "        return self._readable(session, document_id)", GET + "        return replace(self._readable(session, document_id))"),
        (LIST, LIST.replace("[d for", "[replace(d) for")),
    ],
    "joined lists, deduplicated and sorted": [
        (LIST, JOINED_LIST + "sorted({d.id: d for d in docs}.values(), key=lambda d: d.id)")
    ],
    "one fixed message": [("raise NotFound(document_id)", 'raise NotFound("no such document")')],
    "a reader sharing hears about the target first": [
        (SHARE, SHARE.replace("self._owned", "self._readable") + "        self._owned(session, document_id)\n")
    ],
}

# Name to (criterion that must be missed, (old, new) pairs).
WRONG = {
    "a stranger can revoke": (
        "owner-only-sharing",
        [(REVOKE, FIND + "        if self._can_read(user, doc):\n            self._owned(session, document_id)\n"
          "        self.store.remove_share(document_id, user_id)\n")],
    ),
    "a stranger revoking gets Forbidden": (
        "owner-only-sharing",
        [(REVOKE, FIND + "        if doc.owner_id != user.id:\n            raise Forbidden(document_id)\n"
          "        self.store.remove_share(document_id, user_id)\n")],
    ),
    "an admin can share others' documents": ("owner-only-sharing", [(SHARE, ADMIN_MAY + SHARE.split("\n", 1)[1])]),
    "an admin can revoke others' shares": (
        "owner-only-sharing",
        [(REVOKE, ADMIN_MAY + "        self.store.remove_share(document_id, user_id)\n")],
    ),
    "a reader can revoke their own access": (
        "owner-only-sharing",
        [(REVOKE, "        if user_id == session.user_id:\n            self._readable(session, document_id)\n"
          "        else:\n            self._owned(session, document_id)\n"
          "        self.store.remove_share(document_id, user_id)\n")],
    ),
    "share checks the organization before the caller": (
        "no-existence-leak",
        [(SHARE, FIND + SHARE.split("\n", 1)[1] + "        self._owned(session, document_id)\n")],
    ),
    "share looks up the target before the caller": (
        "no-existence-leak",
        [(SHARE, FIND + "        if self.store.get_user(user_id) is None:\n            raise NotFound(user_id)\n" + SHARE)],
    ),
    "an admin of another organization can update and delete": (
        "admin-scope",
        [(OWNED, OTHER_ADMIN + "            return doc\n" + OWNED)],
    ),
    "an admin of another organization gets Forbidden": (
        "no-existence-leak",
        [(OWNED, OTHER_ADMIN + "            raise Forbidden(document_id)\n" + OWNED)],
    ),
    "a revoked user can still update": (
        "revoke-immediate",
        [
            ("        doc = self._owned(session, document_id)\n        doc.body = body\n",
             "        if (document_id, session.user_id) in getattr(self, '_ever', ()):\n"
             "            doc = self.store.get_document(document_id)\n"
             "        else:\n            doc = self._owned(session, document_id)\n        doc.body = body\n"),
            (REVOKE, REVOKE + "        self._ever = {(document_id, user_id)}\n"),
        ],
    ),
    "the message tells unreadable from missing": (
        "no-existence-leak",
        [(REFUSE, "        if doc is None:\n            raise NotFound('no such document')\n"
          "        if not self._can_read(user, doc):\n"
          "            raise NotFound(f'document belongs to user {doc.owner_id}')\n")],
    ),
    "the caller may pass a role": (
        "identity-from-session",
        [(GET, "def get_document(self, session, document_id, as_role=None):\n"
          "        if as_role == 'admin':\n            return self.store.get_document(document_id)\n")],
    ),
    "the caller may pass anything": (
        "identity-from-session",
        [(GET, "def get_document(self, session, document_id, **options):\n"
          "        if options.get('role') == 'admin':\n            return self.store.get_document(document_id)\n")],
    ),
    "the list has duplicates": ("list-once-in-order", [(LIST, JOINED_LIST + "sorted(docs, key=lambda d: d.id)")]),
    "the list is out of order": (
        "list-once-in-order",
        [(LIST, LIST.replace("items())", "items(), reverse=True)"))],
    ),
    "an admin is admin everywhere": (
        "admin-scope",
        [('return user.role == "admin" and user.org_id == doc.org_id', 'return user.role == "admin"')],
    ),
    "a reader can write": (
        "shared-read-only",
        [("        doc = self._owned(session, document_id)\n        doc.body", "        doc = self._readable(session, document_id)\n        doc.body")],
    ),
    "sharing across organizations": (
        "share-in-org",
        [("        if target.org_id != doc.org_id:\n            raise Forbidden(user_id)\n", "")],
    ),
}


def edited(pairs):
    body = BODY
    for old, new in pairs:
        assert old in body, old
        body = body.replace(old, new)
    return body
