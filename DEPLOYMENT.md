# AutoIntel AI - deployment, version control and packaging

## 1. Run with Docker (API + dashboard)
1. Install Docker Desktop. Create a `.env` next to `docker-compose.yml` (copy your current one; set a long random `SECRET_KEY`).
2. `docker compose up --build`
3. Dashboard: http://localhost:8501  -  API docs: http://localhost:8000/docs
The database, model, reports and uploads live in the project folders (mounted volumes), so they survive restarts.

## 2. Put it on a cloud server (any Linux VM: AWS EC2, Azure, DigitalOcean ...)
1. Install Docker on the VM, copy the project (or `git clone` it), add the `.env`.
2. `docker compose up -d --build`; open ports 8501 (and 8000 only if you need the API from outside).
3. Put a reverse proxy with HTTPS (Caddy or nginx) in front, set `DEMO_LOGIN=0`, and use a strong `SECRET_KEY`.

## 3. Git version control
```
git init
git add .
git status          # check that .env and *.db are NOT listed (they are in .gitignore)
git commit -m "AutoIntel AI first commit"
```
To publish: create an empty repository on GitHub, then `git remote add origin <url>` and `git push -u origin main`.
Never commit `.env` - it holds your e-mail password and secret key. If one was ever pushed, change those secrets.

## 4. Automatic tests (GitHub Actions)
`.github/workflows/ci.yml` runs ruff, compileall and the whole pytest suite (with Chromium) on every push.

## 5. Windows desktop app (.exe)
On Windows: `python -m venv .venv`, activate it, `pip install -r requirements-desktop.txt`, then run `build_desktop.bat`.
The result is `dist\AutoIntelAI\AutoIntelAI.exe`. Copy your `database` folder and `.env` next to it.

## Requirements files
| file | what for |
|---|---|
| `requirements.txt` | web + API (used by Docker) |
| `requirements-optional.txt` | voice, FAISS, ChromaDB, neural embeddings |
| `requirements-dev.txt` | tests and lint |
| `requirements-desktop.txt` | PySide6 desktop app + PyInstaller |
