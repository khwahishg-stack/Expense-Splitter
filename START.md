# How to Start RoomSplit Every Day

Everything (frontend + backend API) now runs as **one service** from Flask!

Open a PowerShell terminal in the project folder (`project1`):

```powershell
# 1. Go into the backend folder
cd backend

# 2. Turn on the Python virtual environment
.\.venv\Scripts\Activate.ps1

# 3. Start the server (serves both the app and the API)
flask --app app run --host localhost --port 5000
```

Then open **http://localhost:5000** in your browser.
Health check URL: **http://localhost:5000/api/health**

Keep that terminal open while using the app. Press `Ctrl + C` when you want to stop the server.
