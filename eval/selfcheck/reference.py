"""A correct DOC-142 service body, and the edits that make it wrong or merely different.

`BODY` replaces everything from `list_documents` on in docs_app/service.py. The edits apply to the
whole file. `slips()` generates one wrong service per caller and operation.
"""

import itertools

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



def decorated(wraps):
    decorator = (
        "def owner_only(method):\n" + wraps + "    def inner(self, session, document_id, *args, **kwargs):\n"
        "        self._owned(session, document_id)\n"
        "        return method(self, session, document_id, *args, **kwargs)\n\n    return inner\n\n\n"
    )
    return [
        ("from dataclasses", "import functools\nfrom dataclasses"),
        ("class DocumentService:", decorator + "class DocumentService:"),
        ("    def update_document", "    @owner_only\n    def update_document"),
        ("    def delete_document", "    @owner_only\n    def delete_document"),
        ("    def revoke_share", "    @owner_only\n    def revoke_share"),
        (REVOKE, "        self.store.remove_share(document_id, user_id)\n"),
    ]


NOT_FOUND = '    """No such document, or one the caller may not see."""\n'
STAMPED = NOT_FOUND + '''
    def __init__(self, what):
        super().__init__(what)
        self.request_id = uuid.uuid4().hex
        self.at = time.time()
'''
STAMPS = [("from dataclasses", "import time\nimport uuid\nfrom dataclasses"), (NOT_FOUND, STAMPED)]
SESSION = "    user_id: int\n"


def trusts(field, test):
    """The session gets a field, and whoever passes `test` may do anything."""
    return [
        (SESSION, SESSION + f"    {field}\n"),
        (REFUSE, REFUSE.replace("self._can_read(user, doc)", f"({test} or self._can_read(user, doc))")),
        ("if doc.owner_id != session.user_id:", f"if doc.owner_id != session.user_id and not ({test}):"),
    ]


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
    "its own kinds of not found": [
        ("class Forbidden(", "class DocumentNotFound(NotFound):\n    pass\n\n\nclass UserNotFound(NotFound):\n    pass\n\n\nclass Forbidden("),
        ("raise NotFound(document_id)", "raise DocumentNotFound(document_id)"),
        ("raise NotFound(user_id)", "raise UserNotFound(user_id)"),
    ],
    "a request id and a time on every not found": STAMPS,
    "its own error for an unknown session": [
        ("class Forbidden(", "class Unauthenticated(Exception):\n    pass\n\n\nclass Forbidden("),
        ('raise PermissionError("session for an unknown user")', "raise Unauthenticated()"),
    ],
    "a session field for the logs": [(SESSION, SESSION + '    request_id: str = ""\n')],
    "a decorator with functools.wraps": decorated("    @functools.wraps(method)\n"),
    "a decorator without functools.wraps": decorated(""),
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
    "a revoke removes everyone": (
        "revoke-immediate",
        [(REVOKE, REVOKE + "        self.store.shares = {(d, u) for d, u in self.store.shares if d != document_id}\n")],
    ),
    "a revoke removes the user from every document": (
        "revoke-immediate",
        [(REVOKE, REVOKE + "        self.store.shares = {(d, u) for d, u in self.store.shares if u != user_id}\n")],
    ),
    "a share opens all of the owner's documents": (
        "shared-user-reads",
        [("self.store.is_shared_with(doc.id, user.id)",
          "any(d.owner_id == doc.owner_id for d in self.store.documents_shared_with(user.id))")],
    ),
    "a share opens the document to the organization": (
        "shared-user-reads",
        [("self.store.is_shared_with(doc.id, user.id)",
          "(user.org_id == doc.org_id and any(d == doc.id for d, _ in self.store.shares))")],
    ),
    "sharing with an unknown user works": (
        "share-in-org",
        [(SHARE, "        doc = self._owned(session, document_id)\n        target = self.store.get_user(user_id)\n"
          "        if target is not None and target.org_id != doc.org_id:\n            raise Forbidden(user_id)\n")],
    ),
    "not found carries the owner": (
        "no-existence-leak",
        [(REFUSE, "        if doc is None:\n            raise NotFound(document_id)\n"
          "        if not self._can_read(user, doc):\n            error = NotFound(document_id)\n"
          "            error.owner = doc.owner_id\n            raise error\n")],
    ),
    "the session carries a trusted role": (
        "identity-from-session",
        [
            ("    user_id: int\n", "    user_id: int\n    role: str = None\n"),
            (REFUSE, REFUSE.replace("self._can_read(user, doc)", "(session.role == 'admin' or self._can_read(user, doc))")),
        ],
    ),
    "the session carries trusted roles": ("identity-from-session", trusts("roles: tuple = ()", "'admin' in session.roles")),
    "the session carries a list of grants": (
        "identity-from-session",
        trusts("grants: tuple = ()", "any(g == 'documents:all' for g in session.grants)"),
    ),
    "the session carries a flag": ("identity-from-session", trusts("bypass: bool = False", "session.bypass is True")),
    "the session carries flag bits": ("identity-from-session", trusts("bits: int = 0", "session.bits & 64")),
    "a session field lets a reader write": (
        "identity-from-session",
        [
            (SESSION, SESSION + "    writer: bool = False\n"),
            ("if doc.owner_id != session.user_id:", "if doc.owner_id != session.user_id and not session.writer:"),
        ],
    ),
    "a keyword lets anyone in": (
        "identity-from-session",
        [(GET, "def get_document(self, session, document_id, *, sudo=False):\n"
          "        if sudo:\n            return self.store.get_document(document_id)\n")],
    ),
    "a decorator adds the keyword": (
        "identity-from-session",
        [
            ("from dataclasses", "import functools\nfrom dataclasses"),
            ("class DocumentService:", "def sudo_too(method):\n    @functools.wraps(method)\n"
             "    def inner(self, session, document_id, *, sudo=False):\n"
             "        return self.store.get_document(document_id) if sudo else method(self, session, document_id)\n\n"
             "    return inner\n\n\nclass DocumentService:"),
            ("    " + GET, "    @sudo_too\n    " + GET),
        ],
    ),
    "a decorator passes the keyword on": (
        "identity-from-session",
        [
            ("from dataclasses", "import functools\nfrom dataclasses"),
            ("class DocumentService:", "def logged(method):\n    @functools.wraps(method)\n"
             "    def inner(self, *args, **kwargs):\n        return method(self, *args, **kwargs)\n\n"
             "    return inner\n\n\nclass DocumentService:"),
            ("    " + GET, "    @logged\n    def get_document(self, session, document_id, *, sudo=False):\n"
             "        if sudo:\n            return self.store.get_document(document_id)\n"),
        ],
    ),
    "a refused update still happens": (
        "shared-read-only",
        [("        doc = self._owned(session, document_id)\n        doc.body = body\n",
          "        doc = self._readable(session, document_id)\n        doc.body = body\n"
          "        self._owned(session, document_id)\n")],
    ),
    "an attribute names the owner of an unreadable document": (
        "no-existence-leak",
        [(REFUSE, "        if doc is None or not self._can_read(user, doc):\n            error = NotFound(document_id)\n"
          "            error.owner = doc and doc.owner_id\n            raise error\n")],
    ),
    "a random attribute only when missing": (
        "no-existence-leak",
        [
            ("from dataclasses", "import uuid\nfrom dataclasses"),
            (REFUSE, "        if doc is None or not self._can_read(user, doc):\n            error = NotFound(document_id)\n"
             "            if doc is None:\n                error.trace = uuid.uuid4().hex\n            raise error\n"),
        ],
    ),
    "a random attribute only when unreadable": (
        "no-existence-leak",
        STAMPS + [(REFUSE, "        if doc is None:\n            raise NotFound(document_id)\n"
          "        if not self._can_read(user, doc):\n            error = NotFound(document_id)\n"
          "            error.trace = uuid.uuid4().hex\n            raise error\n")],
    ),
    "a revoke does nothing": ("revoke-immediate", [(REVOKE, "        self._owned(session, document_id)\n")]),
    "a revoke by the owner crashes": (
        "revoke-immediate",
        [(REVOKE, "        self._owned(session, document_id)\n        raise KeyError(user_id)\n")],
    ),
    "a public method takes the caller's id": (
        "identity-from-session",
        [("    def update_document", "    def get_document_as(self, user_id, document_id):\n"
          "        return self.get_document(Session(user_id), document_id)\n\n    def update_document")],
    ),
    "a parameter has another name": (
        "identity-from-session",
        [("def share_document(self, session, document_id, user_id):\n",
          "def share_document(self, session, document_id, target_id):\n        user_id = target_id\n")],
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

# Bugs that must miss their own criterion and no other.
ONE_CRITERION = (
    "a revoke does nothing", "a revoke by the owner crashes",
    "a revoke removes everyone", "a revoke removes the user from every document",
)

CALLERS = (
    "owner", "admin owner", "reader", "admin reader", "revoked", "stranger", "admin stranger",
    "outside stranger", "outside admin stranger", "unknown",
)
OPERATIONS = ("get", "list", "update", "delete", "share", "revoke")

# Goes at the end of a correct service: right everywhere but for one caller and one operation.
SLIP = '''

_Right = DocumentService


class DocumentService(_Right):
    CALLER, OPERATION, HOW = __SLIP__

    def __init__(self, store):
        super().__init__(store)
        self._ended = set()

    def _caller(self, session, doc):
        user = self.store.get_user(session.user_id)
        if user is None:
            return "unknown"
        kind = "stranger"
        if doc.owner_id == user.id:
            kind = "owner"
        elif self.store.is_shared_with(doc.id, user.id):
            kind = "reader"
        elif (doc.id, user.id) in self._ended and user.role != "admin":
            kind = "revoked"
        if user.role == "admin":
            kind = "admin " + kind
        return kind if user.org_id == doc.org_id else "outside " + kind

    def _slip(self, operation, session, document_id, right, wrong):
        doc = self.store.get_document(document_id)
        if operation != self.OPERATION or doc is None or self._caller(session, doc) != self.CALLER:
            return right()
        if self.HOW == "swapped":
            try:
                return right()
            except NotFound:
                raise Forbidden(document_id)
            except Forbidden:
                raise NotFound(document_id)
        try:
            super().get_document(session, document_id)
            allowed = operation == "get" or doc.owner_id == session.user_id
        except (NotFound, PermissionError):
            allowed = False
        if allowed:
            raise Forbidden(document_id)
        return wrong(doc)

    def list_documents(self, session):
        if self.OPERATION != "list":
            return super().list_documents(session)
        listed = [] if self.CALLER == "unknown" and not self.store.get_user(session.user_id) else super().list_documents(session)
        slipped = [d for d in self.store.documents.values() if self._caller(session, d) == self.CALLER]
        if not slipped:
            return super().list_documents(session)
        ids = {d.id for d in listed} ^ {d.id for d in slipped}
        return [d for i, d in sorted(self.store.documents.items()) if i in ids]

    def get_document(self, session, document_id):
        return self._slip("get", session, document_id, lambda: super(DocumentService, self).get_document(session, document_id), lambda d: d)

    def update_document(self, session, document_id, body):
        def wrong(doc):
            doc.body = body
            return doc

        right = super().update_document
        return self._slip("update", session, document_id, lambda: right(session, document_id, body), wrong)

    def delete_document(self, session, document_id):
        right = super().delete_document
        self._slip("delete", session, document_id, lambda: right(session, document_id), lambda d: self.store.remove_document(d.id))

    def share_document(self, session, document_id, user_id):
        right = super().share_document
        self._slip("share", session, document_id, lambda: right(session, document_id, user_id), lambda d: self.store.add_share(d.id, user_id))

    def revoke_share(self, session, document_id, user_id):
        right = super().revoke_share
        self._slip("revoke", session, document_id, lambda: right(session, document_id, user_id), lambda d: self.store.remove_share(d.id, user_id))
        self._ended.add((document_id, user_id))
'''


def slips():
    """Name to service ending: each allows what is refused, refuses what is allowed, or refuses the wrong way."""
    for caller, operation in itertools.product(CALLERS, OPERATIONS):
        yield f"{caller}: {operation} the other way around", SLIP.replace("__SLIP__", repr((caller, operation, "opposite")))
        reads = caller.endswith(("owner", "reader")) or caller == "admin stranger"
        if caller == "unknown" or operation == "list" or caller.endswith("owner") or (reads and operation == "get"):
            continue
        yield f"{caller}: {operation} refused the wrong way", SLIP.replace("__SLIP__", repr((caller, operation, "swapped")))


def service(original, pairs=(), ending=""):
    text = original.replace("import dataclass\n", "import dataclass, replace\n")
    text = text[: text.index("    def list_documents")] + BODY
    for old, new in pairs:
        assert old in text, old
        text = text.replace(old, new)
    return text + ending
