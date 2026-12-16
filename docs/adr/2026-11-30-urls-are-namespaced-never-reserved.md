# URLs are namespaced, never reserved

A path level holds either fixed words or one parameter, never both: every name a person or the tracker chooses sits under a fixed word saying what it is (`/projects/<name>`). With `/<project>` beside `/inbox` and `/login`, a project named like a page would lose its pages. A list of reserved names was rejected, since it must be kept in step with every route ever added.
