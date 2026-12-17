💊 Medicine Cabinet Expiry Tracker

A browser-based home medicine inventory with expiry and low-stock tracking.

✨ Features
📋 Keep an inventory of your medicines at home
⏰ Track expiry dates
📉 Track low stock
🔀 Two Ways to Use It
	GitHub Pages	Local Flask app
Account login	❌	✅
Data storage	Browser local storage	medicines.db
Sync between devices	❌	❌
🌐 Deploy on GitHub Pages

The frontend (index.html, style.css, script.js) is in the repository root.

Open Settings → Pages.
Select Deploy from a branch.
Choose main and /(root), then save.

Medicine data stays in the browser where you entered it. There is no login or cloud sync.

💻 Run Locally (Windows)

You need Python and Node.js (for npm start).

powershell
# 1. Create a virtual environment
python -m venv .venv

# 2. Install requirements
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 3. Start the app
npm start
