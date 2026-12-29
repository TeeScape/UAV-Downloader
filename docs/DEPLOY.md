# UAV Downloader Deployment (`uav.teerapol-k.com`)

## Server Info
- **URL:** https://uav.teerapol-k.com
- **VPS:** `217.216.111.91` (`root` via `~/.ssh/id_ed25519`)
- **Service:** `uav-downloader.service` (`User=deploy`, `127.0.0.1:8365`)
- **App directory:** `/home/deploy/uav-downloader/app`
- **Venv:** `/home/deploy/uav-downloader/.venv`
- **Env file:** `/home/deploy/uav-downloader/.env` (`chmod 600`)
- **Downloads:** `/home/deploy/uav-downloader/downloads`
- **State:** `/home/deploy/uav-downloader/state`
- **Nginx vhost:** `/etc/nginx/sites-available/uav.teerapol-k.com`

## Web Auth (HTTP Basic)
- Credentials live hashed in `state/auth.json` (changed via Admin console). Once it exists the legacy `UAV_WEB_TOKEN` Bearer is rejected.
- Pre-deploy job check: see `AGENTS.md` rule 2 (password typed locally, piped over SSH stdin).
- Reset a forgotten password: add `UAV_WEB_PASSWORD=<new>` and `UAV_WEB_RESET_AUTH=1` to `.env`, `systemctl restart uav-downloader`, then remove `UAV_WEB_RESET_AUTH` (otherwise every restart discards UI-set credentials).

## Redeploy
First run `scripts/verify.sh` (add `--full` for the whole suite), and do the job check above.
```bash
rsync -az --delete \
  --exclude '.venv/' \
  --exclude '.git/' \
  --exclude 'android/' \
  --exclude 'download/' \
  --exclude 'downloads/' \
  --exclude 'state/' \
  --exclude '__pycache__/' \
  --exclude '*.pyc' \
  --exclude '.pytest_cache/' \
  --exclude '.env' \
  --exclude '*.log' \
  --exclude '.DS_Store' \
  -e "ssh -i ~/.ssh/id_ed25519" \
  ./ root@217.216.111.91:/home/deploy/uav-downloader/app/ \
&& ssh -i ~/.ssh/id_ed25519 root@217.216.111.91 "systemctl restart uav-downloader"
```

rsync runs as root, so before the restart also `chown -R deploy:deploy` the app directory on the server, and after the restart wait about 10 seconds and confirm `systemctl is-active uav-downloader` prints `active`.
