# CSE111Project
Project repository for CSE 111 for the Fall 2026 semester at UC Merced.

# Comprehensive Dining Archiver

## How to run

Requires Python 3.9 or later. From the `dining-archiver` folder:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python scripts/reset_db.py
python -m streamlit run app.py --server.headless true
```

Open http://localhost:8501 in a browser.

To stop: press **Ctrl+C**, then run `deactivate`.

To reset the sample data: `python scripts/reset_db.py`

On Windows (without WSL): use `python` instead of `python3`, and
`.venv\Scripts\activate` instead of `source .venv/bin/activate`.