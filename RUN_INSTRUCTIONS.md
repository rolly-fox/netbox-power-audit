# How to run NetBox Power Port Audit (VDI / portable Python)

Use **WinPython** for this app. The portable `py313` folder is usually an *embedded* Python and does not include `venv` or pip, so we use WinPython to create the environment and run.

---

## Step 1: Find WinPython’s `python.exe`

In PowerShell:

```powershell
Get-ChildItem "C:\Users\RolandoR\WinPython\WPy64-31241" -Recurse -Filter "python.exe" -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty FullName
```

Note the path it prints (e.g. `C:\Users\RolandoR\WinPython\WPy64-31241\python-3.12.4.amd64\python.exe`). Use that path in the next steps as `WINPYTHON_PYTHON`.

---

## Step 2: Go to the project folder

```powershell
cd c:\Users\RolandoR\power
```

---

## Step 3: Create a virtual environment (using WinPython)

Replace the path with the one you found in Step 1 if it’s different:

```powershell
& "C:\Users\RolandoR\WinPython\WPy64-31241\python-3.12.4.amd64\python.exe" -m venv venv --without-pip
```

Then install pip into the venv (one-time):

```powershell
& ".\venv\Scripts\python.exe" -c "import urllib.request; urllib.request.urlretrieve('https://bootstrap.pypa.io/get-pip.py', 'get-pip.py')"
& ".\venv\Scripts\python.exe" get-pip.py
del get-pip.py
```

If you get “No module named venv”, try with `python.exe` directly under `WPy64-31241`:

```powershell
& "C:\Users\RolandoR\WinPython\WPy64-31241\python.exe" -m venv venv
```

---

## Step 4: Activate the virtual environment

**PowerShell:**

```powershell
.\venv\Scripts\Activate.ps1
```

If you see an execution policy error:

```powershell
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
```

Then run `.\venv\Scripts\Activate.ps1` again.

**Command Prompt (cmd):**

```cmd
venv\Scripts\activate.bat
```

Your prompt should start with `(venv)`.

---

## Step 5: Install dependencies

With the venv activated:

```powershell
pip install -r requirements.txt
```

---

## Step 6: Run the app

```powershell
python netbox_power_port_audit_app.py
```

The NetBox Power Port Audit window should open.

---

## One-time setup summary (copy-paste)

Run these in order in PowerShell (fix the WinPython path if Step 1 showed something different):

```powershell
cd c:\Users\RolandoR\power
& "C:\Users\RolandoR\WinPython\WPy64-31241\python-3.12.4.amd64\python.exe" -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
python netbox_power_port_audit_app.py
```

---

## Next time (venv already exists)

```powershell
cd c:\Users\RolandoR\power
.\venv\Scripts\Activate.ps1
python netbox_power_port_audit_app.py
```

---

## If you don’t want a venv

Install into WinPython’s base and run with full path:

```powershell
cd c:\Users\RolandoR\power
$py = "C:\Users\RolandoR\WinPython\WPy64-31241\python-3.12.4.amd64\python.exe"
& $py -m pip install -r requirements.txt
& $py netbox_power_port_audit_app.py
```

(Adjust `$py` if your `python.exe` is in a different subfolder.)

---

## About `C:\Users\RolandoR\python-portable\py313`

That path is often the **embedded** Python (e.g. from `python-3.13.12-embed-amd64.zip`). It usually has no `venv` and no pip, so it’s not used for the steps above. This app is set up to use **WinPython** (WPy64-31241) so that venv and pip work.
