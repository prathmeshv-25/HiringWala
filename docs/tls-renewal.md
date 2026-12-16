# HiringWala — TLS Certificate Lifecycle & Renewal (SEC-F04)

## Overview

Public TLS terminates directly at the HiringWala Nginx reverse proxy container (`hiringwala_web`).
The host operating system is responsible for running Certbot and signalling Nginx after renewal.

---

## Important Architectural Notes

1. **Nginx Configuration Loaded in Docker:**
   The base Docker image (`Dockerfile`) bundles `nginx.conf`, which by default listens on port 80.
   `nginx.ssl.conf.template` is provided as the production TLS template listening on port 443 with modern Mozilla Intermediate TLS ciphers, HSTS, and HTTP→HTTPS 301 redirection.
2. **Port 443 Publication:**
   In `docker-compose.prod.yml`, port 443 (`- "443:443"`) is commented out until valid certificates exist on the host filesystem. Uncommenting port 443 before certificates exist will cause Nginx to crash on startup.
3. **Port 80 Ingress Conflict with Standalone Certbot:**
   Because Nginx actively binds to host port 80 (`80:80`) to serve HTTP and health checks, running `certbot certonly --standalone` while Nginx is running will **fail** with `Problem binding to port 80: Could not bind to IPv4 or IPv6`.

---

## Initial Certificate Issuance (Choose One Method)

### Method A (Recommended): Webroot Validation (Zero-Downtime)

Both `nginx.conf` and `nginx.ssl.conf.template` contain an ACME challenge location:
```nginx
location /.well-known/acme-challenge/ {
    root /var/www/certbot;
}
```

With `docker-compose.prod.yml` bind-mounting `/var/www/certbot:/var/www/certbot:ro`, run Certbot on the host:
```bash
certbot certonly --webroot \
  -w /var/www/certbot \
  --agree-tos \
  --email admin@yourdomain.com \
  -d yourdomain.com \
  -d www.yourdomain.com
```
Nginx serves the ACME challenge files directly on port 80 with zero container downtime.

---

### Method B: Temporary Nginx Shutdown (Standalone Mode)

If webroot directory access is not configured on the host, temporarily stop Nginx to free port 80:
```bash
# 1. Stop frontend container to free port 80
docker compose -f docker-compose.prod.yml stop frontend

# 2. Run Certbot standalone
certbot certonly --standalone \
  --agree-tos \
  --email admin@yourdomain.com \
  -d yourdomain.com \
  -d www.yourdomain.com

# 3. Restart frontend container
docker compose -f docker-compose.prod.yml start frontend
```

---

### Method C: DNS-01 Challenge (Wildcards or Firewalled Edge)

For wildcard certificates (`*.yourdomain.com`) or environments where port 80 cannot receive inbound internet traffic:
```bash
certbot certonly --manual --preferred-challenges dns \
  --agree-tos \
  --email admin@yourdomain.com \
  -d yourdomain.com \
  -d "*.yourdomain.com"
```

---

## Activating HTTPS on Nginx

Once certificates are issued into `/etc/letsencrypt/live/yourdomain.com/`:

1. **Update `nginx.ssl.conf.template`:**
   Replace `example.com` with your actual domain:
   ```nginx
   ssl_certificate     /etc/letsencrypt/live/yourdomain.com/fullchain.pem;
   ssl_certificate_key /etc/letsencrypt/live/yourdomain.com/privkey.pem;
   ```
2. **Mount the SSL configuration:**
   Mount `nginx.ssl.conf.template` over `/etc/nginx/conf.d/default.conf:ro` in `docker-compose.prod.yml` (or copy it into your production deployment).
3. **Uncomment Port 443:**
   In `docker-compose.prod.yml`, uncomment:
   ```yaml
   ports:
     - "80:80"
     - "443:443"
   ```
4. **Deploy:**
   ```bash
   docker compose -f docker-compose.prod.yml up -d frontend
   ```

---

## Automated Renewal Deploy-Hook

Install `scripts/certbot-reload-hook.sh` on the host:
```bash
sudo cp scripts/certbot-reload-hook.sh /etc/letsencrypt/renewal-hooks/deploy/hiringwala-reload.sh
sudo chmod +x /etc/letsencrypt/renewal-hooks/deploy/hiringwala-reload.sh
```

### Docker Permissions Requirement:
The hook script runs `docker ps` and `docker exec hiringwala_web nginx -s reload`.
- If Certbot runs under systemd as `root`, root already possesses Docker socket permissions (`/var/run/docker.sock`).
- If Certbot runs under a dedicated service user, ensure that user belongs to the `docker` group:
  ```bash
  sudo usermod -aG docker <certbot-user>
  ```

### Hook Verification:
The hook script automatically validates the container's Nginx configuration before sending a reload signal:
1. Verifies `hiringwala_web` container is running.
2. Executes `docker exec hiringwala_web nginx -t` to ensure the renewed certificate syntax is valid.
3. Executes `docker exec hiringwala_web nginx -s reload` for seamless zero-downtime worker re-spawning.
4. Returns exit code 1 if any step fails.

---

## Host-Level Verification Checklist

Before considering SEC-F04 operationally verified on a production server:

| Check | Command | Expected Result |
|---|---|---|
| Certbot installed | `certbot --version` | Prints version (e.g. >= 2.0) |
| Certificate issued | `ls /etc/letsencrypt/live/<domain>/` | `fullchain.pem`, `privkey.pem` present |
| Symlinks resolve | `readlink -f /etc/letsencrypt/live/<domain>/fullchain.pem` | Resolves into `archive/<domain>/` |
| Volume mounted | `docker inspect hiringwala_web` | `/etc/letsencrypt` mounted `ro` |
| Port 443 listening | `docker port hiringwala_web` | `443/tcp -> 0.0.0.0:443` |
| Deploy hook installed | `ls -la /etc/letsencrypt/renewal-hooks/deploy/hiringwala-reload.sh` | File is `-rwxr-xr-x` |
| Dry-run passes | `certbot renew --dry-run` | Exits 0 with successful simulation |
| Reload signal works | `certbot renew --force-renewal` | `docker logs hiringwala_web` shows signal process started |
| systemd timer active | `systemctl is-active certbot.timer` | Output is `active` |

Until all checklist items are completed on the live production server, SEC-F04 remains **CONDITIONALLY APPROVED** (code and configuration verified, operational renewal pending production deployment).
