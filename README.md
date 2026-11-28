# SR WEB

Flask backend + static frontend, ready for Vercel.

```
sr-web/
├── app.py              # Flask app (Vercel detects it automatically)
├── requirements.txt
├── public/
│   ├── index.html      # frontend
│   └── logo.png
├── .env.example        # copy to .env for local development
└── .gitignore
```

## Run locally
```bash
python -m venv .venv
.venv\Scripts\activate          # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env          # then edit ADMIN_USERNAME / ADMIN_PASSWORD
python app.py                   # http://127.0.0.1:5000
```
Locally, data goes to `site_data.json` and images to `uploads/`.

## Deploy to Vercel
1. Push this folder to GitHub and import the repo in Vercel.
2. Storage tab -> add **Upstash Redis** (Marketplace) and connect it to the project.
3. Storage tab -> create a **Blob** store with **Public** access and connect it.
4. Settings -> Environment Variables: add `ADMIN_USERNAME` and `ADMIN_PASSWORD`.
5. Deploy (or Redeploy after adding storage / variables).
