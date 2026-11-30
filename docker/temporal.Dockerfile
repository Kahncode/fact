# The `temporal` service's image (`docs/deploy.md`): Temporal's server, which creates its schema on `temporal-db` and
# the `default` namespace at start. Its variables (the database, the bind address, retention) are in docs/deploy.md.
FROM temporalio/auto-setup:1.27.2
