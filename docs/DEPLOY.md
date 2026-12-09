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

## View Web Access Token
```bash
ssh -i ~/.ssh/id_ed25519 root@217.216.111.91 "grep UAV_WEB_TOKEN /home/deploy/uav-downloader/.env"
```

## Redeploy
```bash
rsync -az --delete \
  --exclude '.venv/' \
  --exclude '.git/' \
  --exclude 'download/' \
  --exclude 'downloads/' \
  --exclude 'state/' \
  --exclude '__pycache__/' \
  --exclude '*.pyc' \
  --exclude '.pytest_cache/' \
  --exclude '.env' \
  -e "ssh -i ~/.ssh/id_ed25519" \
  ./ root@217.216.111.91:/home/deploy/uav-downloader/app/ \
&& ssh -i ~/.ssh/id_ed25519 root@217.216.111.91 "systemctl restart uav-downloader"
```
