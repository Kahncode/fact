# The `temporal-ui` service's image (`docs/guides/deploy-railway-variables.md`): Temporal's web UI on the private
# network, reached only through the Cloudflare Tunnel (`cloudflared`), admins only behind Cloudflare Access.
FROM temporalio/ui:2.34.0
