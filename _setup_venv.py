"""Create .venv-gpu in install dir. Auto-detect GPU, download+install torch.
Called by installer AND by launcher if venv missing.
Usage: python _setup_venv.py <install_dir>
Rules (user requirement):
- NEVER touch system Python packages. Only .venv-gpu.
- GPU: NVIDIA + nvidia-smi present -> torch 2.6.0+cu124 (CUDA 12.4). Else CPU torch.
- All paths relative to install dir.
"""
import os, platform, shutil, subprocess, sys
from pathlib import Path
def run(cmd, **kw):
    print("+", " ".join(str(c) for c in cmd), flush=True)
    return subprocess.check_call(cmd, **kw)
def has_nvidia_gpu():
    # 1) nvidia-smi
    try:
        r = subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True, timeout=15)
        if r.returncode==0 and "GPU" in r.stdout: return True, r.stdout.strip()
    except Exception: pass
    # 2) wmic / powershell fallback on Windows
    if os.name=="nt":
        try:
            r = subprocess.run(["powershell","-NoProfile","-Command","Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name"], capture_output=True, text=True, timeout=15)
            if "NVIDIA" in r.stdout.upper(): return True, r.stdout.strip()
        except Exception: pass
    return False, ""
def main():
    install_dir = Path(sys.argv[1]).resolve() if len(sys.argv)>1 else Path(__file__).resolve().parent  # = hidden .Mini_2dTo3d_SBS_data dir
    venv_dir = install_dir / ".venv-gpu"
    venv_py = venv_dir / "Scripts" / "python.exe" if os.name=="nt" else venv_dir / "bin" / "python"
    venv_pip = venv_dir / "Scripts" / "pip.exe" if os.name=="nt" else venv_dir / "bin" / "pip"
    print(f"[Setup] install_dir={install_dir}")
    print(f"[Setup] python={sys.executable} ({platform.python_version()})")
    has_gpu, info = has_nvidia_gpu()
    print(f"[Setup] NVIDIA GPU: {has_gpu} {info}")
    if not venv_py.exists():
        print("[Setup] creating .venv-gpu ... (this uses system python ONLY to create venv, never installs into it)")
        run([sys.executable, "-m", "venv", str(venv_dir)])
    else:
        print("[Setup] .venv-gpu already exists, reusing")
    # Upgrade pip inside venv only
    run([str(venv_py), "-m", "pip", "install", "--upgrade", "pip"])
    # Torch: GPU -> cu124, else CPU. Pin 2.6.0 to match user's tested env.
    if has_gpu:
        print("[Setup] installing torch 2.6.0+cu124 (CUDA 12.4) ... ~2.5 GB, please wait")
        run([str(venv_pip), "install", "--timeout", "5400", "torch==2.6.0+cu124", "torchvision==0.21.0+cu124", "--index-url", "https://download.pytorch.org/whl/cu124"])
    else:
        print("[Setup] no NVIDIA GPU -> installing CPU torch 2.6.0")
        run([str(venv_pip), "install", "--timeout", "5400", "torch==2.6.0", "torchvision==0.21.0", "--index-url", "https://download.pytorch.org/whl/cpu"])
    # Other deps (same as v5.4 isolated install)
    deps = ["numpy","opencv-python","Pillow","timm","einops","av","huggingface-hub","safetensors","triton"]
    # tkinterdnd2 is optional for drag-drop; install if available
    print(f"[Setup] installing {deps} ...")
    run([str(venv_pip), "install", "--timeout", "5400"] + deps)
    try: run([str(venv_pip), "install", "--timeout", "600", "tkinterdnd2"])
    except Exception as e: print(f"[Setup] tkinterdnd2 optional, skipped: {e}")
    # Verify
    r = subprocess.run([str(venv_py), "-c", "import torch; print('torch', torch.__version__, 'cuda', torch.cuda.is_available())"], capture_output=True, text=True)
    print("[Setup] verify:", r.stdout.strip(), r.stderr.strip()[-500:])
    print("[Setup] DONE. .venv-gpu ready.")
    try:
        subprocess.run(["attrib","+h",str(venv_dir)], capture_output=True) if os.name=="nt" else None
    except Exception: pass
if __name__=="__main__":
    main()

# Hide .venv-gpu on Windows (attrib +h) so user only sees the exe
try:
    import subprocess as _sp
    _sp.run(["attrib","+h",str(install_dir / ".venv-gpu")], capture_output=True) if os.name=="nt" else None
except Exception: pass
