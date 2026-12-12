# Medicine Cabinet Expiry Tracker

A browser-based home medicine inventory with expiry and low-stock tracking.

## GitHub Pages

The Pages frontend is in the repository root (`index.html`, `style.css`, `script.js`). In **Settings → Pages**, select **Deploy from a branch**, then choose **main** and **/(root)**. The static site stores its data in that browser's local storage; it does not provide account login, cloud sync, or shared data between devices. Medicine data stays in the browser where it was entered.

## Run locally with Flask

Run `npm start` from the project folder, then open <http://localhost:5000>. The local Flask app provides account login and stores data in `medicines.db`.

Install the Python requirements into the project's `.venv` if needed with `\.venv\Scripts\python.exe -m pip install -r requirements.txt`.
