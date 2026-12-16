"""
The demo (`docs/spec/20-site.md`, The demo): fact's UI on a static snapshot of one project, read only, its clock frozen.

A *bundle* (`fact.api.demo.bundle`) is what `scripts/demo_snapshot.py` writes: a data folder holding the scrubbed
database and the kept runs' artifacts, the project's `.fact/` and a manifest naming the project and the moment. The
demo's server (`fact.api.demo.server`, run by `python -m fact.api.demo --bundle <path>`: the `demo` image and the local
preview alike) serves the API and its built UI over a fresh copy of it, so the bundle never changes.
"""
