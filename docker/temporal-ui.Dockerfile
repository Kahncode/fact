# The `temporal-ui` service's image (`docs/guides/deploy-railway-variables.md`): Temporal's web UI on the private
# network, reached only through the Cloudflare Tunnel (`cloudflared`), admins only behind Cloudflare Access.
# Never below 2.58.1: Chrome 158 and later show an older UI as a blank page (temporalio/ui#4125).
FROM temporalio/ui:2.61.0
