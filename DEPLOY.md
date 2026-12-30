# Access E-Library from other devices

## 1. Same Wi-Fi / LAN (already working)
`app.py` binds to `0.0.0.0`, so any phone or laptop on the same network can open:

```
http://<your-pc-ip>:5000
```

Find your IP with `ipconfig` (Wi-Fi → IPv4 Address). Keep `python app.py` running
and make sure Windows Firewall allows Python on Private networks.

## 2. Public internet, no sign-up (Cloudflare Quick Tunnel)
Fastest way to show the project to someone on another network:

```powershell
winget install --id Cloudflare.cloudflared -e
cloudflared tunnel --url http://127.0.0.1:5000
```

This prints a temporary public URL like `https://xxxx.trycloudflare.com`.
It works from any device with internet until you stop the tunnel.
*(The URL changes each time you restart the tunnel.)*

## 3. Permanent public URL (Render free tier)
Uses the included `Dockerfile`, `entrypoint.sh` and `render.yaml`:

1. Install Git: `winget install --id Git.Git -e`
2. In this folder:
   ```powershell
   git init
   git add .
   git commit -m "E-Library BCA final year project"
   ```
3. Create an empty repo on GitHub and push:
   ```powershell
   git remote add origin https://github.com/<you>/<repo>.git
   git branch -M main
   git push -u origin main
   ```
4. Render Dashboard → **New → Blueprint** → select that repo → **Deploy Blueprint**.
5. You get a stable `https://elibrary-xxxx.onrender.com` URL.

`render.yaml` generates a fresh `SECRET_KEY` automatically; `entrypoint.sh`
creates and seeds SQLite on first boot, then serves with Gunicorn.

> **Important:** set a strong `SECRET_KEY` environment variable for any public
> deployment (`config.py` falls back to a dev-only key when unset).

## 4. Docker anywhere
```powershell
docker build -t elibrary .
docker run -p 8000:8000 -e SECRET_KEY="change-me-to-a-long-random-string" elibrary
```
