"""Creat_venv.py - manually (re)create .venv-gpu, WITHOUT the launcher.
Why this exists: on some friends' PCs the launcher never created .venv-gpu
(_setup_venv.pyc missing from the exe payload, torch download failed/timed out,
no system Python, or the setup window was closed). The launcher then refuses
to start. This script is the manual fallback: visible console + Create_venv.log,
it NEVER silently fails.

TWO MODES (same file):
  1) EXPORT (run on YOUR working PC, once):
       python Creat_venv.py --export
     Scans YOUR .venv-gpu (pip freeze) and writes requirements-frozen.txt
     next to this script. Ship requirements-frozen.txt + Creat_venv.py +
     Creat_venv.bat to friends. This is how friends get EXACTLY your versions
     (torch 2.6.0+cu124, pillow-heif, ...), not "latest" versions that may break.
  2) CREATE (run on a FRIEND's PC, or to repair your own):
       python Creat_venv.py
       python Creat_venv.py "C:\3D\Mini_2dTo3d_SBS"   (target dir, optional)
     Creates <target>/.venv-gpu, installs torch (GPU/CPU auto-detect) +
     requirements-frozen.txt (one by one, one failure never aborts the rest),
     then VERIFIES every import the generator needs. Still broken -> exit != 0
     and the BAT pauses so the error can be read. Log: Create_venv.log

Rules: NEVER touches system Python packages. Only <target>/.venv-gpu.
"""
import os, platform, shutil, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOG_FILE = HERE / "Create_venv.log"
FROZEN = HERE / "requirements-frozen.txt"
PYTHON_URL = "https://www.python.org/ftp/python/3.11.9/python-3.11.9-amd64.exe"
PYTHON_VERSION = "3.11.9"
# Must mirror the generator's real imports (same list as launcher v14.48/14.49).
VERIFY_MODS = ["torch", "huggingface_hub", "safetensors", "timm", "einops", "av",
               "cv2", "PIL", "numpy", "pillow_heif"]
# If no frozen file is shipped, fall back to these (same as _setup_venv.py).
FALLBACK_DEPS = ["numpy", "opencv-python", "Pillow", "pillow-heif", "timm", "einops", "av",
                 "huggingface-hub", "safetensors"]

def log(msg):
    print(msg, flush=True)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(str(msg).rstrip() + "\n")
    except Exception:
        pass

def run(cmd, **kw):
    log("+ " + " ".join(str(c) for c in cmd))
    return subprocess.run(cmd, **kw)

def try_run(cmd, **kw):
    try:
        r = subprocess.run(cmd, **kw)
        return r.returncode == 0
    except Exception as e:
        log(f"[Creat_venv] install failed (ignored, continuing): {e}")
        return False

def find_system_python():
    # 1) the interpreter running this script (if it is a real python, not the frozen exe)
    if not getattr(sys, "frozen", False):
        return sys.executable
    for p in (shutil.which("python"), shutil.which("py")):
        if p:
            return p
    # 2) known install locations (a fresh install may not have updated PATH yet)
    for cand in (Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Python" / "Python311" / "python.exe",
                 Path("C:/Program Files/Python311/python.exe"),
                 Path("C:/Program Files (x86)/Python311/python.exe")):
        if cand.exists():
            return str(cand)
    return None

def ensure_system_python():
    p = find_system_python()
    if p:
        return p
    log("[Creat_venv] No system Python found, auto-downloading Python " + PYTHON_VERSION + " ...")
    try:
        import tempfile
        tmp = Path(tempfile.gettempdir()) / "python-3.11.9-amd64.exe"
        r = subprocess.run(["powershell", "-NoProfile", "-Command",
                            f"Invoke-WebRequest -Uri {PYTHON_URL} -OutFile '{tmp}'"])
        if r.returncode != 0 or not tmp.exists() or tmp.stat().st_size < 1_000_000:
            log("[Creat_venv] Python download FAILED (no internet / python.org blocked).")
            return None
        log("[Creat_venv] Installing Python silently (per-user, no admin needed) ...")
        r = subprocess.run([str(tmp), "/quiet", "InstallAllUsers=0", "PrependPath=1",
                            "Include_test=0", "Include_pip=1"])
        try:
            tmp.unlink()
        except Exception:
            pass
        if r.returncode != 0:
            log(f"[Creat_venv] Python silent install failed, exit code {r.returncode}.")
            return None
        p = find_system_python()
        if p:
            log("[Creat_venv] Python auto-installed: " + p)
        return p
    except Exception as e:
        log(f"[Creat_venv] Python auto-install crashed: {e}")
        return None

def has_nvidia_gpu():
    try:
        r = subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True, timeout=15)
        if r.returncode == 0 and "GPU" in r.stdout:
            return True, r.stdout.strip()
    except Exception:
        pass
    if os.name == "nt":
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-Command",
                                "Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name"],
                               capture_output=True, text=True, timeout=15)
            if "NVIDIA" in r.stdout.upper():
                return True, r.stdout.strip()
        except Exception:
            pass
    return False, ""

def venv_py_for(d):
    return d / "Scripts" / "python.exe" if os.name == "nt" else d / "bin" / "python"

def venv_pip_for(d):
    return d / "Scripts" / "pip.exe" if os.name == "nt" else d / "bin" / "pip"

def venv_has_torch(venv_py):
    try:
        r = subprocess.run([str(venv_py), "-c", "import torch; print(torch.__version__)"],
                           capture_output=True, text=True, timeout=60)
        return r.returncode == 0
    except Exception:
        return False

def do_export():
    """Scan MY .venv-gpu -> requirements-frozen.txt. Run on the working PC only."""
    for cand_dir in (HERE / ".venv-gpu", HERE / ".Mini_2dTo3d_SBS_data" / ".venv-gpu"):
        venv_py = venv_py_for(cand_dir)
        if venv_py.exists():
            log(f"[Creat_venv] EXPORT: scanning {cand_dir}")
            r = subprocess.run([str(venv_py), "-m", "pip", "freeze"],
                               capture_output=True, text=True, timeout=120)
            if r.returncode != 0:
                log("[Creat_venv] EXPORT FAILED: pip freeze failed:\n" + r.stderr[-2000:])
                return 1
            lines = [l.strip() for l in r.stdout.splitlines()
                     if l.strip() and not l.startswith("#") and " @ " not in l]
            # torch/torchvision come from the PyTorch index, NOT PyPI: keep them
            # OUT of the frozen file, they are installed separately below with
            # the right --index-url (cu124 vs cpu). Everything else is pinned.
            kept = [l for l in lines if not l.lower().startswith(("torch==", "torchvision==", "torchaudio=="))]
            FROZEN.write_text("\n".join(kept) + "\n", encoding="utf-8")
            log(f"[Creat_venv] EXPORT OK: wrote {len(kept)} packages -> {FROZEN}")
            log("[Creat_venv] Ship to friends: Creat_venv.py + Creat_venv.bat + requirements-frozen.txt")
            return 0
    log("[Creat_venv] EXPORT FAILED: no .venv-gpu found next to this script, nor in .Mini_2dTo3d_SBS_data/.venv-gpu")
    log("[Creat_venv] Put Creat_venv.py next to Mini_2dTo3d_SBS.exe (where .venv-gpu lives) and run it again.")
    return 1

def do_create(target):
    target = Path(target).resolve()
    venv_dir = target / ".venv-gpu"
    venv_py = venv_py_for(venv_dir)
    venv_pip = venv_pip_for(venv_dir)
    log(f"[Creat_venv] target={target}")
    log(f"[Creat_venv] venv={venv_dir}")
    log(f"[Creat_venv] python={sys.executable} ({platform.python_version()})")
    has_gpu, info = has_nvidia_gpu()
    log(f"[Creat_venv] NVIDIA GPU: {has_gpu} {info}")
    sys_py = ensure_system_python()
    if sys_py is None:
        log("[Creat_venv] FAILED: no system Python and auto-install failed. Install Python 3.11 64-bit manually once:")
        log("[Creat_venv]   https://www.python.org/downloads/release/python-3.11.9/  (tick 'Add python.exe to PATH')")
        return 5
    if not venv_py.exists():
        log("[Creat_venv] creating .venv-gpu ... (uses system python ONLY to create venv, never installs into it)")
        r = run([sys_py, "-m", "venv", str(venv_dir)])
        if r.returncode != 0 or not venv_py.exists():
            log("[Creat_venv] FAILED: 'python -m venv' failed. See above. Common cause: antivirus blocking venv creation.")
            return 2
    else:
        log("[Creat_venv] .venv-gpu already exists, reusing (repair mode, will NOT delete it)")
    run([str(venv_py), "-m", "pip", "install", "--upgrade", "pip"])
    # Torch: skip reinstall if it already imports (repairs stay fast).
    if venv_has_torch(venv_py):
        log("[Creat_venv] torch already imports in venv, skipping 2.5GB reinstall")
    elif has_gpu:
        log("[Creat_venv] installing torch 2.6.0+cu124 (CUDA 12.4) ... ~2.5 GB, please wait, do NOT close this window")
        r = run([str(venv_pip), "install", "--timeout", "5400", "torch==2.6.0+cu124",
                 "torchvision==0.21.0+cu124", "--index-url", "https://download.pytorch.org/whl/cu124"])
        if r.returncode != 0:
            log("[Creat_venv] FAILED: torch install failed (usually: no internet / download.pytorch.org blocked / disk full).")
            return 3
    else:
        log("[Creat_venv] no NVIDIA GPU -> installing CPU torch 2.6.0")
        r = run([str(venv_pip), "install", "--timeout", "5400", "torch==2.6.0",
                 "torchvision==0.21.0", "--index-url", "https://download.pytorch.org/whl/cpu"])
        if r.returncode != 0:
            log("[Creat_venv] FAILED: CPU torch install failed.")
            return 3
    # Deps: ONE BY ONE. One failure is logged, never aborts the rest (the old triton bug).
    if FROZEN.exists():
        pkgs = [l.strip() for l in FROZEN.read_text(encoding="utf-8").splitlines()
                if l.strip() and not l.startswith("#")]
        log(f"[Creat_venv] installing {len(pkgs)} frozen packages one by one from requirements-frozen.txt ...")
    else:
        pkgs = FALLBACK_DEPS
        log(f"[Creat_venv] WARNING: {FROZEN} NOT found, using fallback list (may be newer versions): {pkgs}")
    failed = []
    for pkg in pkgs:
        if not try_run([str(venv_pip), "install", "--timeout", "5400", pkg]):
            failed.append(pkg)
            log(f"[Creat_venv] WARNING: {pkg} failed, continuing with the rest")
    # Verify the imports the generator actually needs.
    missing = []
    for mod in VERIFY_MODS:
        r = subprocess.run([str(venv_py), "-c", f"import {mod}"], capture_output=True, text=True)
        if r.returncode != 0:
            missing.append(mod)
    r = subprocess.run([str(venv_py), "-c", "import torch; print('torch', torch.__version__, 'cuda', torch.cuda.is_available())"],
                       capture_output=True, text=True)
    log("[Creat_venv] verify: " + (r.stdout.strip() or r.stderr.strip()[-500:]))
    if missing:
        log(f"[Creat_venv] FAILED: still missing: {missing} (failed pip installs: {failed})")
        log("[Creat_venv] Fix: check internet, then double-click Creat_venv.bat again (repair mode, it reuses the venv).")
        return 1
    log("[Creat_venv] DONE. .venv-gpu ready. Now double-click Mini_2dTo3d_SBS.exe.")
    return 0

if __name__ == "__main__":
    try:
        if LOG_FILE.exists():
            LOG_FILE.unlink()  # fresh log each run
    except Exception:
        pass
    args = sys.argv[1:]
    if "--export" in args:
        sys.exit(do_export())
    target = args[0] if args else HERE
    sys.exit(do_create(target))
