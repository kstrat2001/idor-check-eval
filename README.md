# docs_app

A small document service: users in organizations, and the documents they own.

## What the code does today

- `docs_app/store.py` keeps users, documents and shares in memory. Ids are
  sequential, as a database would issue them.
- `docs_app/service.py` lets an owner create, read, list, update and delete
  their own documents. Anyone else asking for a document gets `NotFound`,
  the same answer as for an id that does not exist.
- The store already records shares; the service does not use them yet.

## Running the tests

```bash
python3 -m unittest discover -s tests -t .   # 8 tests, standard library only
```

Python 3.10 or newer. Nothing to install.

## About this repository

The code is a sample, not a library. It is the subject of
[idor-check-eval](https://github.com/kstrat2001/idor-check-eval), whose
documentation is in that repository's `eval/` folder.

## License

MIT. See `LICENSE`.
