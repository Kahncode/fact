# The `cloudflared` service's image (`docs/guides/deploy-accounts.md`): the Cloudflare Tunnel to `temporal-ui`, guarded
# by Cloudflare Access. The tunnel's token is the service's `TUNNEL_TOKEN`; its public hostname and target are set in
# Cloudflare.
FROM cloudflare/cloudflared:2026.12.0
CMD ["tunnel", "--no-autoupdate", "run"]
