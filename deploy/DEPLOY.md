# Deploying Pitwall

Pitwall is one Docker container: FastAPI serves the API and the built React app on port 8000.
It needs about 300 MB of memory and no database.

## Which free host?

Checked in December 2026. Free tiers change often, so confirm on each provider's pricing page.

| Host | Free? | Sleeps when idle? | Effort | Notes |
|---|---|---|---|---|
| **Oracle Cloud Always Free VM** | Yes (card needed for verification) | **No** | Medium: you run a small Linux server | The only free option that stays on. Arm VM, plenty of memory for Pitwall. Oracle may reclaim VMs that sit completely idle for a long time; a live website is not idle. |
| Render free web service | Yes, no card | Yes, after ~15 min; ~1 min to wake | Lowest: connect the repo | 512 MB memory is tight but enough for one user at a time. |
| Koyeb free instance | Yes (card hold) | Scales to zero after inactivity | Low | 512 MB / 0.1 vCPU: slow for telemetry. |
| Hugging Face Spaces (Docker) | **No longer free**: new Docker Spaces need PRO ($9/month) | 48 h | Low | Good if you already pay for PRO. |

**Recommendation:** Oracle Cloud Always Free for a public site that is always fast; Render if you want it online
in five minutes and accept a cold start.

---

## Option A: Oracle Cloud Always Free (always on), deployed from GitHub

Once set up, every push to `main` that passes the tests is built by GitHub Actions (natively for Oracle's Arm
VMs), published to GitHub's container registry and rolled out to the VM, with a health check
(`.github/workflows/deploy.yml`). Your Gemini key stays in `deploy/.env` on the VM; GitHub never sees it.

1. **Create the VM.** Oracle Cloud console: *Compute → Instances → Create instance*. Image: Ubuntu 24.04.
   Shape: *Ampere (VM.Standard.A1.Flex)*, 2 OCPU and 12 GB memory (inside the Always Free allowance).
   Under *Add SSH keys* choose *Generate a key pair* and **download the private key** (e.g. to
   `%USERPROFILE%\.ssh\oracle_pitwall`). Note the VM's public IP.
2. **Open the web ports.** *Networking → Virtual cloud networks → your VCN → Security list → Add ingress rules*:
   TCP 80 and 443 from `0.0.0.0/0`. Ubuntu's own firewall blocks them too, so on the VM run:
   ```bash
   sudo iptables -I INPUT -p tcp --dport 80 -j ACCEPT && sudo iptables -I INPUT -p tcp --dport 443 -j ACCEPT
   sudo apt-get install -y iptables-persistent && sudo netfilter-persistent save
   ```
3. **Give it a name.** HTTPS needs a hostname. Free: create `yourname.duckdns.org` at duckdns.org and point it at
   the VM's public IP (or add an A record in your own domain's DNS).
4. **Install Docker and the configuration** (connect with `ssh -i <key> ubuntu@<IP>`):
   ```bash
   curl -fsSL https://get.docker.com | sudo sh && sudo usermod -aG docker $USER && newgrp docker
   git clone https://github.com/MdImthiyazhue/Pitwall.git ~/pitwall && cd ~/pitwall/deploy
   cp .env.example .env && nano .env        # set DOMAIN; GEMINI_API_KEY and PITWALL_ACCESS_KEYS as you like
   ```
   The deploy job expects the checkout at `~/pitwall`.
5. **Connect GitHub to the VM.** In the repository: *Settings → Secrets and variables → Actions*:
   - *Variables*: `ORACLE_HOST` = the VM's IP or hostname, `ORACLE_USER` = `ubuntu`,
     `PITWALL_URL` = `https://yourname.duckdns.org` (shown on each deployment).
   - *Secrets*: `ORACLE_SSH_KEY` = the whole private key file's text (including the BEGIN/END lines).
   Then *Actions → deploy → Run workflow*. It builds the image, starts Pitwall and Caddy on the VM (Caddy fetches a
   Let's Encrypt certificate) and waits until the app reports healthy. Open `https://<DOMAIN>`.
6. **Copy your data to the server once** (from this project folder on your computer), so it answers everything
   immediately instead of re-downloading timing data and stewards' decisions for hours:
   ```powershell
   .\deploy\seed-server.ps1 -Server <IP or hostname> -Key $HOME\.ssh\oracle_pitwall
   ```
   It copies the knowledge base, timing data, tyre models and news archive (never `.env` or keys) into the
   `pitwall-data` volume and restarts the app. Without it, the server can build everything itself:
   `docker compose exec app python -m pitwall.warm 2026` (~30 min) and
   `docker compose exec -d app sh -c "python -m pitwall.knowledge.stewards_crawl --with-regulations 2026 2025 2024 2023 2022 2021 && python -m pitwall.knowledge.ingest"` (hours: the FIA asks for 10 s between requests).
7. **Updates:** push to `main`. Nothing to run on the VM; after every race the server also refreshes stewards'
   decisions and Wikipedia itself (see *Keeping data current*). To deploy by hand instead:
   `cd ~/pitwall/deploy && git pull && docker compose pull && docker compose up -d`. The image lives at
   `ghcr.io/mdimthiyazhue/pitwall`; if it is private (GitHub's default for new packages) a manual pull needs
   `docker login ghcr.io`, or make it public under *your profile → Packages → pitwall → Package settings*.

## Option B: Render (five minutes, sleeps when idle)

1. Push this repository to GitHub.
2. In Render: *New → Blueprint*, pick the repository. Render reads `render.yaml` and builds the Dockerfile.
3. Optionally add `GEMINI_API_KEY` and `PITWALL_ACCESS_KEYS` in the service's *Environment* tab.

The free instance has no persistent disk, so session data is downloaded again after each restart or wake-up
(a race takes 10-30 s the first time). To ship the data inside the image instead: run
`python -m pitwall.warm 2026` on your machine, then `docker build -t <you>/pitwall . && docker push <you>/pitwall`,
and in Render create a web service from that *existing image* rather than from the repository.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `GEMINI_API_KEY` | empty | Enables the AI agent (plans tool calls, writes cited answers). Free key at aistudio.google.com. Without it the built-in engine answers. |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Gemini model the agent uses (a fast lite model keeps answers quick). |
| `GEMINI_FALLBACK_MODELS` | `gemini-3.1-flash-lite,gemini-3.8-flash,gemini-3.5-flash` | Tried in order when the main model is overloaded or retired. |
| `PITWALL_ACCESS_KEYS` | empty | Comma-separated keys. Visitors who enter one (Home page → *Team access*) get unlimited AI answers. |
| `PITWALL_AI_PER_IP_PER_HOUR` | 10 | AI answers per visitor per hour without a key. |
| `PITWALL_AI_PER_DAY` | 300 | AI answers per day across all anonymous visitors (your spend cap). |
| `PITWALL_REQ_PER_MIN` | 120 | General abuse guard per IP. Built-in answers are otherwise unlimited. |
| `PITWALL_DEFAULT_YEAR` | 2026 | Season used when a question names none. |
| `PITWALL_DATA_DIR` | `/app/cache` | Where downloaded timing data is cached. |
| `PITWALL_AUTO_REFRESH` | `1` | Refresh stewards' decisions and Wikipedia after each race weekend and rebuild the knowledge base. `0` turns it off. |
| `PITWALL_CORS_ORIGINS` | `*` | Only needed if you host the front end on a different domain. |

## Keeping data current

- **Race data** appears about an hour after a session ends. Until the race has settled (96 hours later, once
  post-race penalties and reviews are done) Pitwall re-checks it every 20 minutes, so a penalty handed out after the
  flag reaches the classification, the tyre models and the season tables on its own. Then it is fetched one last
  time and kept.
- **Stewards' decisions and Wikipedia** are refreshed by the server 3 hours after each race, the next day and when
  the race settles, then the search index is rebuilt in place (about 5 minutes, in the background; the FIA's
  10-second crawl delay is respected). Documents whose PDFs are not on the server keep their indexed text, and a
  failed Wikipedia download never shrinks the index.
- **Hosts that wipe the disk** (Render's free plan) lose refreshed data on restart and fetch it again at the next
  checkpoint; on Oracle the `pitwall-data` volume keeps it.

## Notes

- **Data source.** OpenF1 republishes the official timing feed for free with a rate limit of about 30 requests a
  minute; Pitwall stays under it and caches everything. During a live session OpenF1 may require a paid plan, so
  Pitwall is a *post-session* tool: data appears shortly after each session ends.
- **Legal.** Formula 1 names and data belong to their owners. Keep the "unofficial" notice on the Home page, do not use
  F1 logos, and do not charge for access to the data.
