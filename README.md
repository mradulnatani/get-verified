# Get Verified

Generate personalized certificates, badges, or scorecards in bulk from an image template and a CSV file, download them as PNG/PDF or ZIP, and send them via SMTP email with delivery tracking.

## Features

- **Safe file management:** Upload, preview, and delete base images (`.png`, `.jpg`, `.jpeg`, `.webp`) and `.csv` files with extension, content, and path-traversal validation.
- **CSV inspection:** View uploaded CSV data in a table, auto-detect email columns (case-insensitive), and count invalid/missing email addresses.
- **Reusable named templates:** Save, reopen, edit, duplicate, delete, and swap CSV files on saved templates.
- **Accurate visual editor:**
  - Drag CSV columns onto the image (multiple copies of the same column supported with unique field IDs).
  - Add custom static text blocks.
  - Scaled font sizes matching Pillow output 1:1.
  - Bundled DejaVu **Sans**, **Serif**, and **Mono** fonts with **Bold**, **Italic**, color, and **Left / Center / Right** alignment.
  - Live sample-data preview with row stepper **plus** exact server-side Pillow preview.
  - Undo/Redo (`Ctrl+Z` / `Ctrl+Y`), Delete key, and Arrow-key nudging (`Shift` for 10px).
- **Batch export & history:** Generate PNG or PDF batches with recipient metadata snapshots, preview any batch by ID, download individual files, or download the full batch as a ZIP.
- **Email automation:**
  - Single reused SMTP connection with reconnect handling.
  - Custom subject and body with `{column}` placeholders.
  - Selectable email column, meaningful attachment filenames, and email format validation.
  - Background delivery thread with live progress polling.
  - Test email sender, duplicate-send prevention, and **Retry Failed**.

## Project Structure

```text
get-verified/
├── run.py                      # Application entry point (--host, --port, --debug)
├── config.py                   # Environment-driven configuration
├── get_verified/
│   ├── __init__.py             # Flask app factory, error handlers, blueprint setup
│   ├── routes/
│   │   ├── files.py            # Upload, galleries, CSV preview, selection
│   │   ├── templates_bp.py     # Template CRUD, visual editor, live preview API
│   │   ├── batches.py          # Batch generation, history, preview, ZIP download
│   │   └── emails.py           # Async email dispatch, status polling, test email
│   ├── services/
│   │   ├── storage.py          # Safe file/CSV/template/batch storage helpers
│   │   ├── renderer.py         # Pillow rendering, bundled fonts, PDF/ZIP export
│   │   └── mailer.py           # SMTP connection reuse, placeholders, job runner
│   ├── static/
│   │   ├── css/style.css       # Shared stylesheet
│   │   ├── js/editor.js        # Visual template editor
│   │   ├── js/preview.js       # Batch preview & email tracker
│   │   └── fonts/              # Bundled DejaVu TTF fonts
│   └── templates/              # Jinja2 templates extending base.html
├── tests/
│   └── test_app.py             # Automated test suite (unittest)
├── .env.example                # Sample environment configuration
├── requirements.txt
└── LICENSE
```

## Getting Started

### 1. Create a virtual environment & install dependencies

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure environment variables

```bash
cp .env.example .env
# Edit .env with your SECRET_KEY and SMTP credentials (optional for ZIP-only usage)
```

### 3. Run the application

```bash
python run.py --port 5000
```

Open `http://127.0.0.1:5000/` in your browser.

### 4. Run tests

```bash
python -m unittest discover -s tests -v
```

## Production / Docker

Note: replace the legacy `Dockerfile` with `Dockerfile.new` (see migration note below if old files were root-owned), then:

```bash
docker build -t get-verified .
docker run -p 5000:5000 --env-file .env get-verified
```

## License

MIT License. See [LICENSE](LICENSE).
