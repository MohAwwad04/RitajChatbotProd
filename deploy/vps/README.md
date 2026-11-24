# Ritaj Assistant at https://ritaj.awwad.si

The OVH VPS (ssh alias `ovh`) serves `ritaj.awwad.si` with **nginx only**. It
proxies every request to the Hugging Face Space that runs the backend,
`https://mohawwad04-ritaj-rag.hf.space`. Deploying a new backend still means
deploying the Space (HANDBOOK §4); this domain follows it automatically.

| URL | What |
|---|---|
| `https://ritaj.awwad.si/` | Student portal |
| `https://ritaj.awwad.si/admin` | Operator console (login: an account in the Space's `ADMIN_USERS`) |
| `https://ritaj.awwad.si/chat`, `/chat/stream`, `/v2/...` | The API, same origin as the portal |

## Why a proxy and not the app itself

Measured on 24 Nov 2026 in a Linux container with the pinned libraries, the
embedder and the reranker reach **3.5 GB RSS** after the first question (fp32).
The VPS has 2 vCPU and 3.7 GiB RAM, shared with other sites, and about 2.6 GiB
free. Running the app here would push those sites into swap, or get killed.

## Files

| Server path | Source |
|---|---|
| `/etc/nginx/sites-available/ritaj.awwad.si` (enabled) | `deploy/vps/nginx-ritaj.awwad.si.conf`, plus the TLS lines certbot added |
| `/etc/letsencrypt/live/ritaj.awwad.si/` | certbot, auto-renewing |
| `/var/log/nginx/ritaj.{access,error}.log` | nginx |

## Behaviour worth knowing

- **One shared rate-limit bucket.** The Space sees every request through this
  proxy as coming from the VPS, and it trusts one proxy hop
  (`TRUSTED_PROXY_COUNT=1`). So its per-IP limits are shared by every
  ritaj.awwad.si visitor (code defaults: 30/min, 200/h, 400/day). nginx adds a
  per-visitor limit on chat (10/min, burst 5) so one person can't drain it.
- **Visitor IPs are not forwarded** to the Space. It would not use them, and
  this keeps them on the VPS.
- **CORS headers from the Space are stripped.** The HF proxy echoes any origin
  as allowed; this domain allows none, so other websites can't use it as an
  open API. The portal is same-origin and needs none.
- **The Space can sleep** after 48 h without traffic. The first request after
  that waits for a cold start (`proxy_read_timeout 90s`).

## Operate

```bash
ssh ovh 'sudo nginx -t && sudo systemctl reload nginx'      # after editing the site
ssh ovh 'sudo tail -50 /var/log/nginx/ritaj.error.log'
ssh ovh 'sudo certbot certificates -d ritaj.awwad.si'
curl -s https://ritaj.awwad.si/ready
```

To change the site, edit the server copy (it carries certbot's TLS lines), then
mirror the change into the template here.

**Remove:** `sudo rm /etc/nginx/sites-enabled/ritaj.awwad.si && sudo nginx -t && sudo systemctl reload nginx`.
