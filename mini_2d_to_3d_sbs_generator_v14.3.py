# -*- coding: utf-8 -*-
"""
Mini 2D to 3D SBS Generator - VERSION v6.4 (Fix MODELS_DIR AttributeError from v6.3 path replace)
Default: English. Free, no login, no API key. Multi-file drag. Local DepthPro2-B. Give Me 3D.
Outputs: Parallel / XD / Anaglyph / All, JPG quality=95, filename suffix _SBS_Parallel / _SBS_XD / _Anaglyph (no depthpro2)
Run: pip install Pillow numpy opencv-python tkinterdnd2
     python mini_2d_to_3d_sbs_generator_v13.2.py
"""
__VERSION__ = "v14.4"
# ===== v9.2 Depth Gamma (CODE ONLY, no UI slider) =====
# Edit this number in code, save, rerun. No UI control.
# gamma<1 lifts the low end: background depth 0-0.3 spreads out -> background gets real parallax, less flat.
# gamma>1 crushes background: flatter bg, stronger fg/bg separation.
# Suggested: landscape / flat bg -> 0.55-0.70. Portrait -> 0.75-0.85. Default 1.0 = old behaviour.
DEPTH_GAMMA = 0.50
# ===== v9.4 Depth edge dilation (CODE ONLY, no UI slider) =====
# Edit this number in code, save, rerun. 1 = old behaviour, 2 = try now.
# Only dilates depth EDGES, flat areas stay untouched. Larger = cleaner fg edge, but too large softens thin details.
DEPTH_EDGE_DILATION_PX = 3
# ===== v9.5 Depth sharpness (CODE ONLY, no UI slider) =====
# v9.4 tried dilation 2px, but the REAL fg/bg merger was the blur chain, not dilation:
# edgePreservingFilter + GaussianBlur(12) + disp blur(8) + smoothstep smoothed the depth cliff
# into a ramp, so fg/bg that should be SEPARATE got connected. Slices were the true discontinuity.
# Smaller = sharper cliff, fg/bg separate, but thin slices can return (inpaint fills them).
# Larger = softer edge, fewer slices, but fg/bg bleed together.
DEPTH_SMOOTH_SIGMA = 1.0  # v13.5: was 3.0 - Gaussian across occlusion edge turned cliff into ramp, depth transition looked pasted
DISP_BLUR_SIGMA = 0.8  # v13.5: was 2.0 - second blur on disp smeared the cliff again
import os, sys, json, traceback, sqlite3, shutil, tempfile, configparser
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk, simpledialog
try:
    from tkinterdnd2 import TkinterDnD, DND_FILES
    _BaseTk = TkinterDnD.Tk; HAS_DND = True
except ImportError:
    TkinterDnD=None; DND_FILES=None; _BaseTk=tk.Tk; HAS_DND=False
try:
    import numpy as np
    from PIL import Image, ImageTk
except ImportError as e: print("pip install Pillow numpy", e); raise
try:
    import cv2; HAS_CV2=True
except ImportError: HAS_CV2=False
MAX_SEND_TO_META_AI = 3  # v2.9: Meta AI chat per-send limit, avoid overload
# v6.3: ALL paths RELATIVE to this .py. No D:/ C:/ anywhere. Copy folder anywhere, still works.
APP_DIR=Path(__file__).resolve().parent
MODELS_DIR=APP_DIR/"models"
ICON_PATH=MODELS_DIR/"Easy3D.ico"  # relative: ./models/Easy3D.ico
DEPTHPRO2_URL="https://huggingface.co/KolaKater/Easy3D-models/resolve/main/models/depthpro2/depthpro2-b-xb7m9egktw.pt?download=true"
DEPTHPRO2_PATH=MODELS_DIR/"depthpro2"/"depthpro2-b-xb7m9egktw.pt"
LIGHT_INPAINT_URL="https://huggingface.co/KolaKater/Easy3D-models/resolve/main/models/light_inpaint.pth?download=true"
LIGHT_INPAINT_PATH=MODELS_DIR/"light_inpaint.pth"
# ============================================================
# LIGHT_INPAINT_TARGET_W - Inpaint work resolution (code-top, easy to test)
# ------------------------------------------------------------
# LightInpaintV1.infer() does NOT run at full res. It downscales the eye
# to this width, runs the GMLP net at this width, then upscales back.
#   1920x1080 eye -> 704x396 -> net -> 1920x1080
# Default 704 = model training resolution, fastest.
# To test higher quality: change 704 -> 1024 (slower ~2x) or 1280 (slower ~3.3x).
# Do NOT set to 1920: ~7.4x pixels, GMLP spatial cost grows faster than pixels,
# 2h video will crawl / OOM on RTX 3070 8GB. User said: do not raise by default.
# How to test: change this one line, save, re-run. No UI, no other change needed.
# ============================================================
LIGHT_INPAINT_TARGET_W=704

# ============================================================
# v12.4 STARTUP CLEANUP - delete stale temp folders incl. ALL files inside
# ------------------------------------------------------------
# If last run crashed / was killed / power cut, temp is left behind:
#   - Old: C:\\Users\\...\\Temp\\sbs_chunks_*  (v12.2 and earlier, mkdtemp on system drive)
#   - v12.2: <outdir>/.sbs_tmp_<stem>_<mode>_<pid>/  (chunk .ts + concat.txt)
#   - v12.3: <outdir>/.<stem>_<suffix>.video_only.mp4  (audio mux temp, deleted after mux)
# On EVERY startup, before the window opens, delete ALL of them, including
# every file inside the temp folders (shutil.rmtree). Only these exact
# patterns are deleted - never user MP4s, never the output folder itself.
# ============================================================
def _cleanup_stale_temp():
    import shutil as _sh2, tempfile as _tf2, glob as _glob2
    _removed_folders = 0; _removed_files = 0
    _bases = []
    try: _bases.append(Path(_tf2.gettempdir()))
    except Exception: pass
    try: _bases.append(Path.cwd())
    except Exception: pass
    try: _bases.append(Path(__file__).resolve().parent)
    except Exception: pass
    try: _bases.append(Path.home() / "Desktop" / "3D_SBS_Output")
    except Exception: pass
    for _base in _bases:
        try:
            if not _base.exists(): continue
        except Exception: continue
        # 1) temp folders: sbs_chunks_* and .sbs_tmp_* -> rmtree (all files inside too)
        for _pat in ("sbs_chunks_*", ".sbs_tmp_*"):
            for _d in _base.glob(_pat):
                try:
                    if _d.is_dir() and not _d.is_symlink():
                        _sh2.rmtree(_d, ignore_errors=True); _removed_folders += 1
                    elif _d.is_file():
                        _d.unlink(missing_ok=True); _removed_files += 1
                except Exception: pass
        # 2) video-only temp files: .*.video_only.mp4 in that folder
        for _f in _base.glob(".*.video_only.mp4"):
            try:
                if _f.is_file(): _f.unlink(missing_ok=True); _removed_files += 1
            except Exception: pass
        # 3) stray chunk files if a .sbs_tmp folder was somehow left as files
        for _f in _base.glob("chunk_*.ts"):
            try:
                if _f.is_file(): _f.unlink(missing_ok=True); _removed_files += 1
            except Exception: pass
    if _removed_folders or _removed_files:
        print(f"[Startup cleanup] removed {_removed_folders} temp folder(s) + {_removed_files} temp file(s) (incl. all files inside temp folders)")
    else:
        print("[Startup cleanup] no stale temp folders found")

# v8.5 REAL: copy these 3 items from your SSL3D folder into the Mini folder (next to this .py):
#   nunif/  iw3/  SSL3D_rowan_inpaint.py   (+ optional ssl3d_warp.py, not required in v8.5)
# If present, Mini imports the REAL LightInpaintV1 (nunif/models/model.py I2IBaseModel etc.)
# and calls the REAL SSL3D_rowan_inpaint.inpaint_single_base. No reimplemented net in this path.
_REAL_INPAINT_MODULE=None
IMG_EXTS={".jpg",".jpeg",".png",".webp",".bmp",".tiff",".tif",".gif",".avif",".heic",".heif"}
VIDEO_EXTS={".mp4",".mov",".mkv",".avi",".webm",".m4v",".wmv",".mpg",".mpeg"}
_SBS_CALL_COUNT=[0]
VIDEO_STREAM_WINDOW=16; VIDEO_STREAM_OVERLAP=4; VIDEO_STREAM_MODE="buffered"  # v14.3: iw3 window 16 overlap 4 buffered, cross-fade ON. ONE stream per video, flush only at end (v13.9 unbuffered had no cross-fade)
_VIDEO_LO_HI=None  # v13.6: ONE global 2-98% norm for WHOLE video, not per-chunk. Per-chunk norm = scale jumps every 60f = shaking
_PERSISTENT_STREAM=None; _PERSISTENT_STREAM_ID=None; _DEPTH_EMA_PREV=None; DEPTH_TEMPORAL_EMA=0.35  # v13.9: depth EMA 0.35 new + 0.65 prev, damps per-frame depth noise = shaking
VIDEO_CODEC="libx265"; VIDEO_CRF=18; VIDEO_PIX_FMT="yuv420p10le"  # v13.6: was CRF14 yuv444p10le slow = 3-4x source size. CRF18 yuv420 medium = ~1.0-1.5x source, ~1/2 file size, visually ~CRF14
# v11.5: yuv444p10le NOT yuv444p10le. Images save JPG subsampling=0 (4:4:4, chroma full res).
# yuv420 halves chroma res (red/blue edges bleed) - that was one quality loss vs images.
FFMPEG_DIR=MODELS_DIR/"ffmpeg"
# v11.3: video frames use the SAME quality as images: JPG 95.
# v11.5: VIDEO_FRAME_JPG_QUALITY=95 is kept for any JPG SAVE (image output, thumbnails).
# Video EXTRACTION itself no longer goes through JPG at all (rawvideo lossless > JPG 95).
# FFMPEG_JPG_QSCALE kept for compat, no longer used in extraction.
VIDEO_FRAME_JPG_QUALITY=95; FFMPEG_JPG_QSCALE=2
VIDEO_CHUNK_FRAMES=60
VIDEO_CHUNK_OVERLAP=16
LANGS={"English":"en","中文":"zh","日本語":"ja","한국어":"ko","Deutsch":"de","Français":"fr","Español":"es"}
I18N={
 "en": {"title":"Mini 2D to 3D SBS Generator","drag":"Drop images here (multi-file, non-images ignored)\nor Click to Select","select":"Select (Multi)","output_dir":"Output Folder","browse":"Browse","auto_open":"Auto-open output folder when done","format_label":"Output 3D Format","parallel":"Parallel","xd":"XD","anaglyph":"Anaglyph","par_xd":"Par.+XD","all":"All (Par.+XD+An.)","strength_label":"3D Strength","cancel_label":"Cancel","suspend_label":"Suspend","low_vram":"Low VRAM","resume_label":"Resume","donate_label":"Donate","facebook_label":"Facebook","about_label":"About","compile_label":"⚡ torch.compile","depth_map_label":"Depth Map","sbs_preview_label":"Preview","convert":"Give Me 3D","converting":"Generating 3D...","done":"Done!","no_image":"Please select images first","saved":"Saved to:","lang":"Language","preview":"Preview","file_list":"File List","prev_btn":"◀ Prev","next_btn":"Next ▶","meta_api":"Local DepthPro2-B (Free, no login)","local":"Local Depth (Free fallback)","open_folder":"Open Output Folder","clear":"Clear","ignored":"Ignored non-image files","about":"Input: JPG/PNG/WebP/BMP, Output: JPG q=95, Batch conversion"},
 "zh": {"title":"Mini 2D to 3D SBS Generator","drag":"拖拽图片到这里 (可多张, 非图片自动忽略)\n或点击选择图片","select":"选择 (多选)","output_dir":"输出文件夹","browse":"浏览","auto_open":"转换完成后自动打开输出文件夹","format_label":"输出3D格式","parallel":"Parallel (平行眼)","xd":"XD","anaglyph":"Anaglyph","par_xd":"Par.+XD","all":"All (全部三种)","strength_label":"3D立体强度","cancel_label":"取消","suspend_label":"暂停","low_vram":"Low VRAM","resume_label":"继续","donate_label":"捐助","facebook_label":"脸书","about_label":"关于","compile_label":"⚡ torch.compile","depth_map_label":"深度图","sbs_preview_label":"预览","convert":"Give Me 3D","converting":"Generating 3D...","done":"转换完成！","no_image":"请先选择图片","saved":"已保存到:","lang":"界面语言","preview":"预览","file_list":"文件列表","prev_btn":"◀ 上一张","next_btn":"下一张 ▶","meta_api":"Local DepthPro2-B (Free, no login)","local":"本地深度估计 (免费备用)","open_folder":"打开输出文件夹","clear":"清空","ignored":"已忽略非图片文件","about":"支持 JPG/PNG/WebP/BMP 等, 输出统一 JPG q=95, 多文件批量转换"},
 "ja": {"title":"Mini 2D to 3D SBS Generator","drag":"画像をここにドロップ (複数可, 画像以外は無視)\nまたはクリックして選択","select":"選択 (複数)","output_dir":"出力フォルダ","browse":"参照","auto_open":"完了後に自動で開く","format_label":"出力3D形式","parallel":"Parallel (平行法)","xd":"XD","anaglyph":"Anaglyph","par_xd":"Par.+XD","all":"All (3種全部)","strength_label":"3D強度","cancel_label":"キャンセル","suspend_label":"一時停止","low_vram":"Low VRAM","resume_label":"再開","donate_label":"寄付","facebook_label":"Facebook","about_label":"について","compile_label":"⚡ torch.compile","depth_map_label":"深度マップ","sbs_preview_label":"プレビュー","convert":"Give Me 3D","converting":"Generating 3D...","done":"変換完了！","no_image":"まず画像を選択してください","saved":"保存先:","lang":"言語","preview":"プレビュー","file_list":"ファイル一覧","prev_btn":"◀ 前へ","next_btn":"次へ ▶","meta_api":"Local DepthPro2-B (Free, no login)","local":"ローカル深度推定 (無料)","open_folder":"出力フォルダを開く","clear":"クリア","ignored":"画像以外を無視しました","about":"入力: JPG/PNG/WebP/BMP, 出力: JPG q=95"},
 "ko": {"title":"Mini 2D to 3D SBS Generator","drag":"이미지를 여기로 드래그 (여러 장, 이미지가 아니면 무시)\n또는 클릭하여 선택","select":"선택 (여러 장)","output_dir":"출력 폴더","browse":"찾아보기","auto_open":"완료 후 자동 열기","format_label":"출력 3D 형식","parallel":"Parallel (평행법)","xd":"XD","anaglyph":"Anaglyph","par_xd":"Par.+XD","all":"All (3종 모두)","strength_label":"3D 강도","cancel_label":"취소","suspend_label":"일시 정지","low_vram":"Low VRAM","resume_label":"계속","donate_label":"기부","facebook_label":"Facebook","about_label":"정보","compile_label":"⚡ torch.compile","depth_map_label":"깊이 맵","sbs_preview_label":"미리보기","convert":"Give Me 3D","converting":"Generating 3D...","done":"변환 완료!","no_image":"먼저 이미지를 선택하세요","saved":"저장 위치:","lang":"언어","preview":"미리보기","file_list":"파일 목록","prev_btn":"◀ 이전","next_btn":"다음 ▶","meta_api":"Local DepthPro2-B (Free, no login)","local":"로컬 깊이 추정 (무료)","open_folder":"출력 폴더 열기","clear":"지우기","ignored":"이미지가 아닌 파일 무시됨","about":"입력: JPG/PNG/WebP/BMP, 출력: JPG q=95"},
 "de": {"title":"Mini 2D to 3D SBS Generator","drag":"Bilder hierher ziehen (mehrere, Nicht-Bilder werden ignoriert)\noder klicken","select":"Auswählen (Mehrfach)","output_dir":"Ausgabeordner","browse":"Durchsuchen","auto_open":"Nach Fertigstellung automatisch öffnen","format_label":"Ausgabe 3D-Format","parallel":"Parallel","xd":"XD","anaglyph":"Anaglyph","par_xd":"Par.+XD","all":"All (Alle drei)","strength_label":"3D-Stärke","cancel_label":"Abbrechen","suspend_label":"Pausieren","low_vram":"Low VRAM","resume_label":"Fortsetzen","donate_label":"Spenden","facebook_label":"Facebook","about_label":"Über","compile_label":"⚡ torch.compile","depth_map_label":"Tiefenkarte","sbs_preview_label":"Vorschau","convert":"Give Me 3D","converting":"Generating 3D...","done":"Fertig!","no_image":"Bitte zuerst Bilder wählen","saved":"Gespeichert in:","lang":"Sprache","preview":"Vorschau","file_list":"Dateiliste","prev_btn":"◀ Zurück","next_btn":"Weiter ▶","meta_api":"Local DepthPro2-B (Free, no login)","local":"Lokale Tiefenschätzung (kostenlos)","open_folder":"Ausgabeordner öffnen","clear":"Leeren","ignored":"Nicht-Bilder ignoriert","about":"Eingabe: JPG/PNG/WebP/BMP, Ausgabe: JPG q=95"},
 "fr": {"title":"Mini 2D to 3D SBS Generator","drag":"Déposez des images ici (plusieurs, non-images ignorées)\nou cliquez","select":"Sélectionner (plusieurs)","output_dir":"Dossier de sortie","browse":"Parcourir","auto_open":"Ouvrir automatiquement à la fin","format_label":"Format 3D de sortie","parallel":"Parallel","xd":"XD","anaglyph":"Anaglyph","par_xd":"Par.+XD","all":"All (Les trois)","strength_label":"Force 3D","cancel_label":"Annuler","suspend_label":"Suspendre","low_vram":"Low VRAM","resume_label":"Reprendre","donate_label":"Faire un don","facebook_label":"Facebook","about_label":"À propos","compile_label":"⚡ torch.compile","depth_map_label":"Carte de profondeur","sbs_preview_label":"Aperçu","convert":"Give Me 3D","converting":"Generating 3D...","done":"Terminé !","no_image":"Veuillez d'abord sélectionner des images","saved":"Enregistré dans :","lang":"Langue","preview":"Aperçu","file_list":"Liste","prev_btn":"◀ Préc.","next_btn":"Suiv. ▶","meta_api":"Local DepthPro2-B (Free, no login)","local":"Estimation locale (gratuite)","open_folder":"Ouvrir le dossier","clear":"Effacer","ignored":"Non-images ignorées","about":"Entrée : JPG/PNG/WebP/BMP, Sortie : JPG q=95"},
 "es": {"title":"Mini 2D to 3D SBS Generator","drag":"Arrastra imágenes aquí (varias, no imágenes se ignoran)\no haz clic","select":"Seleccionar (varias)","output_dir":"Carpeta de salida","browse":"Examinar","auto_open":"Abrir automáticamente al terminar","format_label":"Formato 3D de salida","parallel":"Parallel","xd":"XD","anaglyph":"Anaglyph","par_xd":"Par.+XD","all":"All (Los tres)","strength_label":"Intensidad 3D","cancel_label":"Cancelar","suspend_label":"Suspender","low_vram":"Low VRAM","resume_label":"Reanudar","donate_label":"Donar","facebook_label":"Facebook","about_label":"Acerca de","compile_label":"⚡ torch.compile","depth_map_label":"Mapa de profundidad","sbs_preview_label":"Vista previa","convert":"Give Me 3D","converting":"Generating 3D...","done":"¡Listo!","no_image":"Primero selecciona imágenes","saved":"Guardado en:","lang":"Idioma","preview":"Vista previa","file_list":"Lista","prev_btn":"◀ Anterior","next_btn":"Siguiente ▶","meta_api":"Local DepthPro2-B (Free, no login)","local":"Estimación local (gratis)","open_folder":"Abrir carpeta","clear":"Limpiar","ignored":"No imágenes ignoradas","about":"Entrada: JPG/PNG/WebP/BMP, Salida: JPG q=95"},
}
# v5.5: Login removed. Only local DepthPro2-B + Give Me 3D remain.
def _download_depthpro2():
    try:
        DEPTHPRO2_PATH.parent.mkdir(parents=True, exist_ok=True)
        if DEPTHPRO2_PATH.exists() and DEPTHPRO2_PATH.stat().st_size > 1000000:
            return DEPTHPRO2_PATH
        print(f"Downloading DepthPro2 from {DEPTHPRO2_URL} ... (first run only, ~300MB)")
        import urllib.request
        urllib.request.urlretrieve(DEPTHPRO2_URL, str(DEPTHPRO2_PATH))
        return DEPTHPRO2_PATH
    except Exception as e:
        print("DepthPro2 download fail:", e); return None
# --- v5.1 1px edge dilation (from user snippet, adapted to depth map) ---
# Purpose: depth edges (hair / hand outline) are 1px off -> SBS shows halo / tearing.
# dilate_edge(x, n=1) only smooths where edge_weight is high, flat areas stay untouched.
import torch as _torch_dil
import torch.nn.functional as _F_dil
def _dil_edge_dilation_parse(n):
    if isinstance(n,(list,tuple)):
        if len(n)==0: return 0,0
        if len(n)==1: return n[0],n[0]
        return n[0],n[1]
    if isinstance(n,int): return n,n
    if n is None: return 0,0
    return int(n),int(n)
def _dil_gaussian_blur(x):
    k=_torch_dil.tensor([[21,31,21],[31,48,31],[21,31,21]],dtype=_torch_dil.float32,device=x.device).reshape(1,1,3,3)/256.0
    x=_F_dil.pad(x,[1]*4,mode="replicate"); return _F_dil.conv2d(x,weight=k,bias=None,stride=1,padding=0,groups=1)
def _dil_dilate(mask,kernel_size=3):
    pad=(kernel_size[0]//2,kernel_size[1]//2) if isinstance(kernel_size,(list,tuple)) else kernel_size//2
    return _F_dil.max_pool2d(mask,kernel_size=kernel_size,stride=1,padding=pad)
def _dil_edge_weight(x):
    max_v=_F_dil.max_pool2d(x,kernel_size=3,stride=1,padding=1); min_v=_F_dil.max_pool2d(x.neg(),kernel_size=3,stride=1,padding=1).neg()
    range_v=max_v-min_v; range_c=range_v-range_v.mean(dim=[1,2,3],keepdim=True); range_s=range_c.pow(2).mean(dim=[1,2,3],keepdim=True).sqrt()
    w=(range_c/(range_s+1e-6)).clamp(-3,3); w_min,w_max=w.amin(dim=[1,2,3],keepdim=True),w.amax(dim=[1,2,3],keepdim=True)
    return (w-w_min)/((w_max-w_min)+1e-6)*1.1
@_torch_dil.inference_mode()
def _dil_dilate_edge(x,n):
    x_iter,y_iter=_dil_edge_dilation_parse(n); xy_iter=min(x_iter,y_iter); x_iter-=xy_iter; y_iter-=xy_iter
    for _ in range(xy_iter):
        w=_dil_edge_weight(x); x2=_dil_dilate(_dil_gaussian_blur(x),kernel_size=(3,3)); x=(x*(1-w))+(x2*w)
    for _ in range(y_iter):
        w=_dil_edge_weight(x); x2=_dil_dilate(_dil_gaussian_blur(x),kernel_size=(3,1)); x=(x*(1-w))+(x2*w)
    for _ in range(x_iter):
        w=_dil_edge_weight(x); x2=_dil_dilate(_dil_gaussian_blur(x),kernel_size=(1,3)); x=(x*(1-w))+(x2*w)
    return x
def apply_1px_dilation_to_depth(depth_np):
    # depth_np: (H,W) float32 0..1, near=1. Returns same shape, only edges dilated.
    # v9.4: iterations come from CODE constant DEPTH_EDGE_DILATION_PX (was hardcoded 1).
    try:
        import torch as _t
        _n=int(globals().get("DEPTH_EDGE_DILATION_PX", 1))
        _n=max(0, min(4, _n))
        x=_t.from_numpy(np.ascontiguousarray(depth_np,dtype=np.float32)).unsqueeze(0).unsqueeze(0)
        try: x=x.to("cuda" if _t.cuda.is_available() else "cpu")
        except Exception: pass
        with _t.inference_mode(): y=_dil_dilate_edge(x,_n)
        out=y.detach().cpu().numpy()[0,0]
        print(f"[Dilation] {_n}px edge dilation applied, shape={out.shape}")
        return np.clip(out,0,1).astype(np.float32)
    except Exception as e:
        print(f"[Dilation] skipped, {e}"); return depth_np

_DEPTHPRO2=None; _DEPTHPRO2_Tried=False; _DEPTHPRO2_LAST_ERROR=""
# v10.2 torch.compile state. Default OFF. Only DepthPro2 is compiled (LightInpaint is tiny,
# compile overhead > gain). Compiled model is cached; toggling OFF restores the eager model.
_TORCH_COMPILE_ENABLED=True; _DEPTH_ORIG_MODEL=None; _DEPTH_COMPILED=False
def _apply_torch_compile(model):
    """v10.2: compile DepthPro2 once if the toggle is ON. Never crashes: any failure -> eager."""
    global _DEPTH_ORIG_MODEL, _DEPTH_COMPILED
    import torch as _tc
    if not _TORCH_COMPILE_ENABLED: return model
    if _DEPTH_COMPILED: return model
    if not _tc.cuda.is_available():
        print("[torch.compile] CPU only - compile gives no gain, staying eager"); return model
    try:
        print("[torch.compile] compiling DepthPro2 (first run 1-3 min, then faster)...")
        _DEPTH_ORIG_MODEL=model
        _cm=_tc.compile(model, mode="reduce-overhead", fullgraph=False, dynamic=True)
        # Warmup check: compile is lazy, real compile happens on first infer. Do NOT warmup here
        # (would block UI). First image after enabling will be slow, that is expected.
        _DEPTH_COMPILED=True
        print("[torch.compile] DepthPro2 wrapped, will compile on first infer")
        return _cm
    except Exception as e:
        print(f"[torch.compile] FAILED, staying eager: {e}"); _DEPTH_COMPILED=False; return model
def _restore_eager(model):
    """v10.2: toggle OFF -> restore original eager model if we compiled it."""
    global _DEPTH_COMPILED
    if _DEPTH_COMPILED and _DEPTH_ORIG_MODEL is not None:
        _DEPTH_COMPILED=False; print("[torch.compile] OFF - restored eager model"); return _DEPTH_ORIG_MODEL
    return model  # v5.9 FIX: was deleted with login cleanup, caused NameError
def estimate_depth_depthpro2(img_np):
    global _DEPTHPRO2, _DEPTHPRO2_Tried
    # v4.0: Diagnose, don't hide. Every failure returns the REAL exception in _DEPTHPRO2_LAST_ERROR.
    import traceback
    if _DEPTHPRO2_Tried and _DEPTHPRO2 is None:
        return None
    if not _DEPTHPRO2_Tried:
        _DEPTHPRO2_Tried=True
        try:
            import torch
            print(f"[DepthPro2] torch={torch.__version__}")
        except Exception as e:
            globals()["_DEPTHPRO2_LAST_ERROR"]=f"torch not installed: {e}\nRun: pip install torch --index-url https://download.pytorch.org/whl/cpu"
            _DEPTHPRO2=None; return None
        # v4.2: Load LOCAL folder via importlib, don't rely on sys.path + name matching.
        # Folder is named depth_pro_2 but code inside may do "from depth_pro..." - so we load
        # its __init__.py AS "depth_pro" and pre-register it in sys.modules.
        import sys as _sys, importlib.util as _ilu, traceback as _tb
        import re
        depth_pro = None
        _import_errors = []
        # 1) Try normal imports first
        for _mod in ["depth_pro", "depth_pro_2"]:
            try:
                depth_pro = __import__(_mod)
                print(f"[DepthPro2] import {_mod} OK -> {getattr(depth_pro,'__file__','?')}")
                break
            except Exception as e:
                _import_errors.append(f"{_mod}: {e}")
                print(f"[DepthPro2] import {_mod} failed: {e}")
                continue
        # 2) Fallback: load __init__.py directly as "depth_pro"
        if depth_pro is None:
            _local_init = MODELS_DIR / "depthpro2" / "depth_pro_2" / "__init__.py"
            print(f"[DepthPro2] trying importlib from {_local_init} exists={_local_init.exists()}")
            if _local_init.exists():
                try:
                    # Parent must be on path for relative imports inside the package
                    if str(_local_init.parent.parent) not in _sys.path: _sys.path.insert(0, str(_local_init.parent.parent))
                    if str(_local_init.parent) not in _sys.path: _sys.path.insert(0, str(_local_init.parent))
                    spec = _ilu.spec_from_file_location("depth_pro", str(_local_init))
                    mod = _ilu.module_from_spec(spec)
                    _sys.modules["depth_pro"] = mod
                    _sys.modules["depth_pro_2"] = mod
                    spec.loader.exec_module(mod)
                    depth_pro = mod
                    print(f"[DepthPro2] importlib load OK -> {getattr(depth_pro,'__file__','?')}")
                except Exception as e:
                    _miss = re.search(r"No module named '(\w+)'", str(e))
                    _hint = f"\n\nFIX: python -m pip install {_miss.group(1)}" if _miss else "\n\nFIX: python -m pip install av timm einops"
                    _import_errors.append(f"importlib depth_pro_2/__init__.py: {e}{_hint}\n{_tb.format_exc()[-1200:]}")
                    print(f"[DepthPro2] importlib failed: {e}\n{_tb.format_exc()[-1200:]}")
        if depth_pro is None:
            globals()["_DEPTHPRO2_LAST_ERROR"]="depth_pro import failed. REAL ERRORS:\n" + "\n---\n".join(_import_errors) + "\n\nCheck: does models\\depthpro2\\depth_pro_2\\__init__.py exist? What does the console [DepthPro2] log say above?"
            _DEPTHPRO2=None; return None
        ckpt=_download_depthpro2()
        if ckpt is None:
            globals()["_DEPTHPRO2_LAST_ERROR"]="Model download failed. Check internet / disk space. URL: "+DEPTHPRO2_URL
            _DEPTHPRO2=None; return None
        print(f"[DepthPro2] checkpoint: {ckpt} size={ckpt.stat().st_size/1024/1024:.1f} MB")
        if ckpt.stat().st_size < 1000000:
            globals()["_DEPTHPRO2_LAST_ERROR"]=f"Checkpoint file too small ({ckpt.stat().st_size} bytes) - download was truncated. Delete it and retry: {ckpt}"
            _DEPTHPRO2=None; return None
        # v4.5 NO-FOV: only relative depth needed for SBS.
        # In model.py: DepthPro2(fov=config.fov_checkpoint_uri is not None)
        # If fov_checkpoint_uri=None -> self.fov=None -> infer() skips FOV, returns inverse_depth only.
        # No depthpro2-fov-*.pt download, no focal length needed.
        try:
            import pathlib as _pl, copy as _copy
            _local_dir = MODELS_DIR / "depthpro2"  # v6.4 FIX: was MODELS_DIR (pathlib has no MODELS_DIR)
            _local_pt = _local_dir / "depthpro2-b-xb7m9egktw.pt"
            try: depth_pro.model.CHECKPOINT_DIR = _local_dir
            except Exception: pass
            print(f"[DepthPro2] v4.5 NO-FOV mode: relative depth only, using inverse_depth")
            print(f"[DepthPro2] local .pt exists={_local_pt.exists()} at {_local_pt}")
            # Build config copy with FOV disabled
            _cfg = _copy.copy(depth_pro.PRESETS["depthpro2-b"])
            _cfg.fov_checkpoint_uri = None
            if _local_pt.exists():
                _cfg.checkpoint_uri = str(_local_pt)  # local file, resolve_checkpoint returns it directly
            try:
                import timm as _timm; print(f"[DepthPro2] timm={getattr(_timm,'__version__','?')} - needs >=1.0 for vit_*_dinov3, if 0.9.x run: python -m pip install --upgrade timm")
            except Exception: pass
            print(f"[DepthPro2] calling create_model_and_transforms(config=depthpro2-b, fov=None, device=auto) ... no FOV download")
            import torch as _torch
            _dev = "cuda" if _torch.cuda.is_available() else "cpu"
            print(f"[DepthPro2] device auto: {_dev} (cuda_available={_torch.cuda.is_available()}, torch={_torch.__version__}) - if you have NVIDIA GPU but shows cpu, your torch is +cpu build, need CUDA torch")
            model, transform = depth_pro.create_model_and_transforms(_cfg, device=_dev)
            print(f"[DepthPro2] model.fov={getattr(model,'fov', '??')} (None = FOV skipped, correct)")
            _DEPTHPRO2=("depth_pro", (model, transform))
            print("[DepthPro2] loaded OK, NO-FOV")
        except Exception as e:
            import traceback as _tb2
            globals()["_DEPTHPRO2_LAST_ERROR"]=f"create_model_and_transforms(no-FOV) failed: {e}\n{_tb2.format_exc()[-2000:]}\n\nMissing deps are usually: av, pillow_heif, huggingface_hub, timm. Run: python -m pip install av pillow_heif huggingface_hub timm"
            print(globals()["_DEPTHPRO2_LAST_ERROR"])
            _DEPTHPRO2=None; return None
        except Exception as e:
            import traceback as _tb2
            globals()["_DEPTHPRO2_LAST_ERROR"]=f"create_model_and_transforms('depthpro2-b') failed: {e}\n{_tb2.format_exc()[-2000:]}\n\nMissing deps are usually: av, pillow_heif, huggingface_hub, timm. Run: python -m pip install av pillow_heif huggingface_hub timm"
            print(globals()["_DEPTHPRO2_LAST_ERROR"])
            _DEPTHPRO2=None; return None
        if _DEPTHPRO2 is None:
            globals()["_DEPTHPRO2_LAST_ERROR"]=f"depth_pro.create_model_and_transforms failed (all 4 APIs): {last}\n\nFull traceback:\n{traceback.format_exc()[-1500:]}\n\nYour depth_pro version may not match this .pt file. Try: pip install -U depth-pro"
            return None
    try:
        import torch
        kind, model_pack = _DEPTHPRO2
        model, transform = model_pack
        # v10.2: apply torch.compile toggle. If user turned it ON after load, compile now.
        # If user turned it OFF, restore eager. Wrapped model is stored back so next call reuses it.
        try:
            if _TORCH_COMPILE_ENABLED and not _DEPTH_COMPILED:
                model=_apply_torch_compile(model); _DEPTHPRO2=(kind,(model,transform))
            elif (not _TORCH_COMPILE_ENABLED) and _DEPTH_COMPILED:
                model=_restore_eager(model); _DEPTHPRO2=(kind,(model,transform))
        except Exception as _ce: print(f"[torch.compile] toggle apply failed, staying eager: {_ce}")
        # v4.4: transform = partial(to_normalized_tensor, device=cpu) -> transform(img_np) is correct
        inp=transform(img_np)
        with _torch_li.no_grad():
            out=model.infer(inp)
        # v4.7 FIX: infer() returns a dict in this build, not a Prediction object.
        # Your screenshot error: float() ... not 'dict' at np.array(d, float32)
        # because getattr(dict, "inverse_depth") = None -> fallback did np.array(dict) -> 0-d dict array.
        import numpy as _np
        d = None; _attr = "inverse_depth"
        print(f"[DepthPro2] infer returned type={type(out).__name__}, keys={list(out.keys()) if isinstance(out, dict) else 'n/a'}")
        def _to_arr(v):
            if v is None: return None
            if isinstance(v, dict):  # nested dict e.g. {"inverse_depth": tensor}
                for _k in ["inverse_depth","depth","value","tensor"]:
                    if _k in v: return _to_arr(v[_k])
                return None
            if hasattr(v, "cpu"): return v.detach().cpu().numpy()
            if hasattr(v, "numpy"): return v.numpy()
            return _np.array(v)
        for _attr in ["inverse_depth", "depth"]:
            _v = None
            if isinstance(out, dict): _v = out.get(_attr)
            else: _v = getattr(out, _attr, None)
            if _v is not None:
                d = _to_arr(_v)
                print(f"[DepthPro2] using {_attr} shape={getattr(d,'shape', '?')}")
                break
        if d is None:
            if isinstance(out, dict):
                raise RuntimeError(f"infer dict has no inverse_depth/depth, keys={list(out.keys())}")
            d = _to_arr(out)
        d=_np.array(d, dtype=_np.float32)
        d=_np.squeeze(d)  # v4.7: (1,H,W)/(1,1,H,W) -> (H,W)
        _is_inv = (_attr == "inverse_depth")  # v4.5: inverse_depth: near=large, far=small
        d=_np.nan_to_num(d, nan=0.0, posinf=1e6 if _is_inv else 0.0, neginf=0.0)
        if d.shape[:2]!=img_np.shape[:2]:
            import cv2 as _cv2; d=_cv2.resize(d,(img_np.shape[1],img_np.shape[0]),interpolation=_cv2.INTER_LINEAR)
        lo,hi=_np.percentile(d,2),_np.percentile(d,98)
        if _is_inv:
            depth=_np.clip((d-lo)/max(1e-6,hi-lo),0,1)  # inverse_depth: near=large -> white, far=small -> black
        else:
            depth=_np.clip((hi-d)/max(1e-6,hi-lo),0,1)  # metric depth: near=small -> white
        depth = apply_1px_dilation_to_depth(depth.astype(_np.float32))  # v5.1: 1px dilation on depth edges
        return depth.astype(_np.float32)
    except Exception as e:
        import traceback as _tb3
        globals()["_DEPTHPRO2_LAST_ERROR"]=f"DepthPro2 infer failed: {e}\n{_tb3.format_exc()[-1500:]}"
        return None
def estimate_depth_smart(img_np):
    # v3.5 REMOVED: old smart was just blurred grayscale, NOT depth. Never use it.
    # Keeping the name so old calls fail loudly instead of silently returning a fake depth map.
    raise RuntimeError("FAKE_DEPTH_REMOVED: 'smart' was just blurred grayscale, not depth. Use Quality Mode = depthpro2 (real DepthPro2-B depth model).")

# ---------- v6.1 light_inpaint (user-provided helpers, verbatim logic) ----------
# Model: https://huggingface.co/KolaKater/Easy3D-models/resolve/main/models/light_inpaint.pth
# Usage: right eye warped -> holes (occlusion + out-of-bounds) -> light_inpaint fills them.
# Falls back to cv2 Telea if .pth missing / load fails / infer fails. Never crashes conversion.
import torch as _torch_li
import torch.nn.functional as _F_li
INNER_DILATION = 0
OUTER_DILATION = None
def _li_get_effective_dilation(gui_inner, gui_outer, legacy_dil=0):
    inner = INNER_DILATION if INNER_DILATION is not None else int(gui_inner)
    if OUTER_DILATION is not None: outer = OUTER_DILATION
    elif gui_outer is not None: outer = int(gui_outer)
    else: outer = int(legacy_dil)
    return max(-5, min(5, inner)), max(-5, min(5, outer))
def _li_even(n):
    n=int(n); return n+1 if n%2 else n
def _li_blur_only(model, eye, mask):
    try:
        m=mask.float()
        blur=getattr(model,"mask_blur",None)
        if blur is not None: return _torch_li.clamp(blur(m)+m,0,1)
        if hasattr(model,"preprocess"): return model.preprocess(eye,mask)[1]
        return m
    except Exception: return mask.float()
def _li_mask_closing(mask):
    try:
        m=mask.float(); m=_F_li.max_pool2d(m,3,1,1); m=-_F_li.max_pool2d(-m,3,1,1); return m>0.5
    except Exception: return mask
def _li_dilate_all(mask, n_iter):
    if n_iter<=0: return mask
    m=mask
    for _ in range(n_iter): m=_F_li.max_pool2d(m.float(),3,1,1)>0.5
    return m
def _li_erode_all(mask, n_iter):
    if n_iter<=0: return mask
    m=mask
    for _ in range(n_iter): m=-_F_li.max_pool2d(-m.float(),3,1,1)>0.5
    return m
def _li_shift_mask(mask, shift_x, shift_y, is_left):
    if shift_x==0 and shift_y==0: return mask
    try:
        dx=shift_x if is_left else -shift_x; dy=shift_y; m=mask
        if dy>0: m=_F_li.pad(m.float(),(0,0,dy,0))[:,:,:-dy,:]>0.5 if dy<m.shape[-2] else _torch_li.zeros_like(m,dtype=_torch_li.bool)
        elif dy<0: m=_F_li.pad(m.float(),(0,0,0,-dy))[:,:,-dy:,:]>0.5 if -dy<m.shape[-2] else _torch_li.zeros_like(m,dtype=_torch_li.bool)
        if dx>0: m=_F_li.pad(m.float(),(dx,0,0,0))[:,:,:,:-dx]>0.5 if dx<m.shape[-1] else _torch_li.zeros_like(m,dtype=_torch_li.bool)
        elif dx<0: m=_F_li.pad(m.float(),(0,-dx,0,0))[:,:,:,-dx:]>0.5 if -dx<m.shape[-1] else _torch_li.zeros_like(m,dtype=_torch_li.bool)
        return m
    except Exception: return mask
def _li_preprocess_mask_forward(mask, inner=0, outer=0, is_left=True, base_width=None, shift_x=0, shift_y=0):
    m=mask>0; m=_li_mask_closing(m)
    if outer>0: m=_li_dilate_all(m,outer)
    elif outer<0: m=_li_erode_all(m,-outer)
    if inner>0: m=_li_dilate_all(m,inner)
    elif inner<0: m=_li_erode_all(m,-inner)
    if shift_x!=0 or shift_y!=0: m=_li_shift_mask(m,shift_x,shift_y,is_left)
    return m
def _li_low_res_infer_light(model, eye, mask, max_width, original_infer):
    new_w=_li_even(max_width); new_h=_li_even(round(eye.shape[-2]*(new_w/eye.shape[-1]))); size=(max(8,new_h),max(8,new_w))
    def down(e,m):
        valid=1.0-m
        low_sum=_F_li.interpolate(e*valid,size=size,mode="bilinear",antialias=True,align_corners=False)
        low_weight=_F_li.interpolate(valid,size=size,mode="bilinear",antialias=True,align_corners=False)
        return low_sum/_torch_li.clamp(low_weight,min=1e-6), (_F_li.adaptive_max_pool2d(m,size)>0).float()
    low,low_mask=down(eye.float(),mask.float())
    filled=original_infer(low,low_mask)
    full=eye.shape[-2:]; bm=_li_blur_only(model,eye,mask)
    low_up=_F_li.interpolate(low,size=full,mode="bicubic",antialias=True,align_corners=False)
    detail=eye-low_up
    return _F_li.interpolate(filled,size=full,mode="bicubic",antialias=True,align_corners=False)+detail*(1.0-bm)
class _LightWrapper:
    def __init__(self, light_model, device="cuda"): self.model=light_model; self.is_fallback=False
def _li_get_inner(wrapper):
    if wrapper is None: return None,True
    return getattr(wrapper,'model',wrapper), getattr(wrapper,'is_fallback',False)
def _li_dilate_directional(m, n_iter, direction):
    # v8.3 SSL3D apply_inpaint_to_holes: outer = shift LEFT by 1 per iter, inner = shift RIGHT by 1.
    # Old code used 3x3 max_pool (all directions) - dilates into foreground too much, leaves torn edge.
    if n_iter<=0: return m
    mb=m.bool()
    for _ in range(int(n_iter)):
        if direction=='outer': mb=mb | _torch_li.nn.functional.pad(mb, (1,0,0,0))[:,:,:, :-1]
        else: mb=mb | _torch_li.nn.functional.pad(mb, (0,1,0,0))[:,:,:, 1:]
    return mb.to(m.dtype)
def _li_inpaint_single_light(model_inner, eye_adv, mask, is_left, inner_dilation=0, outer_dilation=0, base_width=None, target_w=704, shift_x=0, shift_y=0):
    # v8.6: REAL path - model_inner is the REAL LightInpaintV1. Call its infer() DIRECTLY.
    # DO NOT use SSL3D_rowan_inpaint.inpaint_single_base for Light: its orig() passes
    # keep/ids/cache to infer(), which only the 81MB Rowan NTInpaintV2B accepts.
    # LightInpaintV1.infer(x, mask, closing, inner, outer, base_width) -> see light_inpaint_v1.py:101.
    # SSL3D itself uses this direct call for Light (apply_inpaint_to_holes in SSL3D_GUI).
    if _REAL_INPAINT_MODULE is not None:
        # v11.9: REVERT v11.6 - inpaint back to before. v11.6 composite-only-holes made it worse, reverted.
        # Do NOT raise inpaint resolution, keep 704 as user said (would be very slow).
        try:
            _eye = eye_adv.flip(-1) if is_left else eye_adv
            _mask = mask.flip(-1) if is_left else mask
            with _torch_li.no_grad():
                _out = model_inner.infer(_eye, _mask, closing=False, inner_dilation=inner_dilation, outer_dilation=outer_dilation, base_width=base_width)
            if is_left: _out = _out.flip(-1)
            return _torch_li.clamp(_out, 0, 1)
        except Exception:
            import traceback; traceback.print_exc()
            raise
    # v8.3 SSL3D-style (from user's SSL3D apply_inpaint_to_holes):
    # - NO low-res 704 path. Warp at native res, infer at native res. The 704 downscale + detail
    #   restore was re-adding black-hole detail and is why black lines survived even when the model ran.
    # - mask_input = hard mask dilated directionally (outer+inner, dilation iters).
    # - out = model.infer(eye, mask_input>0.5, inner_dilation, outer_dilation, base_width)
    # - soft_mask = clamp(mask*2,0,1); final = img*(1-soft) + out*soft; final = where(m_true>0.5, final, img)
    # - left eye: flip in, flip out (model was trained on right-eye holes).
    try:
        import torch.nn.functional as _F2
        m=mask.float()
        if m.dim()==2: m=m.unsqueeze(0).unsqueeze(0)
        if m.dim()==3: m=m.unsqueeze(1)
        if m.dim()==4 and m.shape[1]!=1: m=m.mean(dim=1, keepdim=True)
        mask_hard=(m>0.01).float()
        if int(mask_hard.sum())<1: return _torch_li.clamp(eye_adv,0,1)
        # v8.8 FIX: 0 is a valid dilation (no expansion). Old code used truthiness so 0 fell through to 1.
        dil=max(0,int(outer_dilation) if outer_dilation is not None else int(inner_dilation))
        mask_input=mask_hard.clone()
        for _ in range(dil):
            mask_input=_li_dilate_directional(mask_input,1,'outer')
            mask_input=_li_dilate_directional(mask_input,1,'inner')
        mask_true=mask_hard.clone()
        for _ in range(dil):
            mask_true=_li_dilate_directional(mask_true,1,'outer')
            mask_true=_li_dilate_directional(mask_true,1,'inner')
        eye=_torch_li.clamp(eye_adv,0,1)
        soft_mask=_torch_li.clamp(m*2.0,0,1)
        eye_f=eye.flip(-1) if is_left else eye
        m_in_f=mask_input.flip(-1) if is_left else mask_input
        with _torch_li.no_grad():
            try: out=model_inner.infer(eye_f, m_in_f>0.5, inner_dilation=dil, outer_dilation=dil, base_width=eye_f.shape[-1])
            except TypeError: out=model_inner.infer(eye_f, m_in_f>0.5)
        out=_torch_li.clamp(out,0,1)
        if is_left: out=out.flip(-1)
        final=eye*(1-soft_mask)+out*soft_mask
        final=_torch_li.where(mask_true>0.5, final, eye)
        return _torch_li.clamp(final,0,1)
    except Exception as _e:
        import traceback; traceback.print_exc()
        raise
def _li_inpaint_over_forward_fill(mdl, adv_tuple, fill_tuple, target_w=704, dil=0, inner_dil=0, outer_dil=0, shift_x=0, shift_y=0):
    try:
        left_adv,right_adv,left_mask,right_mask=adv_tuple; left_fill,right_fill=fill_tuple
        inner,is_fb=_li_get_inner(mdl)
        if inner is None or is_fb: return left_fill,right_fill,left_mask,right_mask
        base_width=left_adv.shape[-1]; eff_inner,eff_outer=_li_get_effective_dilation(inner_dil,outer_dil,dil)
        left_final=_li_inpaint_single_light(inner,left_adv,left_mask,is_left=True,inner_dilation=eff_inner,outer_dilation=eff_outer,base_width=base_width,target_w=target_w,shift_x=shift_x,shift_y=shift_y)
        right_final=_li_inpaint_single_light(inner,right_adv,right_mask,is_left=False,inner_dilation=eff_inner,outer_dilation=eff_outer,base_width=base_width,target_w=target_w,shift_x=shift_x,shift_y=shift_y)
        return left_final,right_final,left_mask,right_mask
    except Exception:
        import traceback; traceback.print_exc()
        left_fill,right_fill=fill_tuple; lm,rm=adv_tuple[2],adv_tuple[3]; return left_fill,right_fill,lm,rm
# --- v6.1 loader: download .pth once, wrap it so it always has .infer() ---
_LIGHT_INPAINT=None; _LIGHT_INPAINT_Tried=False; _LIGHT_INPAINT_LAST_ERROR=""
# ---------- v7.5 Real LightInpaintV1, reimplemented locally (from light_inpaint_v1.py, NO external package) ----------
# Arch: C=96, downscale 4, patch Conv(48->96), enc1 GMLP(16), down Conv(96->192), enc2 x4 GMLP(8), up, dec1 GMLP(16), to_image
# State_dict keys must match EXACTLY: mask_bias, patch.0, enc1.gmlp.gmlp.proj_in/proj_spatial/proj_out, enc1.norm1/norm2, enc1.glu_conv.w1/w2, ...
class _FastLayerNorm(_torch_li.nn.Module):
    def __init__(self, ch, bias=False):
        super().__init__(); self.weight=_torch_li.nn.Parameter(_torch_li.ones(ch))
        self.bias=_torch_li.nn.Parameter(_torch_li.zeros(ch)) if bias else None
    def forward(self, x):
        # v7.7 FIX: norm1 is (96,) on (B,C,H,W); norm2 is (192,) on (B,N,256,192) last-dim.
        # Old code always did mean(dim=1) + weight.view(1,-1,1,1) -> norm2 on (B,N,256,96) broadcast to (B,192,256,96) and crashed -> inpaint fell back, holes stayed black.
        if x.ndim==4 and x.shape[-1]==self.weight.shape[0]:
            # (B,N,S,C) - LayerNorm over last dim
            m=x.mean(dim=-1, keepdim=True); v=((x-m)**2).mean(dim=-1, keepdim=True)
            y=(x-m)/_torch_li.sqrt(v+1e-5)*self.weight.view(1,1,1,-1)
            return y+self.bias.view(1,1,1,-1) if self.bias is not None else y
        # (B,C,H,W) - LayerNorm over C
        m=x.mean(dim=1, keepdim=True); v=((x-m)**2).mean(dim=1, keepdim=True)
        y=(x-m)/_torch_li.sqrt(v+1e-5)*self.weight.view(1,-1,1,1)
        return y+self.bias.view(1,-1,1,1) if self.bias is not None else y
class _WindowGMLP2d(_torch_li.nn.Module):
    """Window GMLP: params named gmlp.gmlp.proj_in / proj_spatial / proj_out to match .pth.
    proj_in: (384,96) = Linear 96->384 ; proj_spatial: (256,256,1) = Conv1d 256->256 on window spatial dim ; proj_out: (96,192) = Linear 192->96"""
    def __init__(self, ch, window_size, shift=False, mlp_ratio=2):
        super().__init__(); self.window_size=window_size; self.shift=shift
        # v7.9 FIX: .pth proj_spatial.weight is (256,256,1) / (64,64,1) = Conv1d weight (out,in,kernel),
        # NOT Linear (256,256). Old Linear made 6 keys size-mismatch -> load_state_dict raised -> _n=0
        # -> broken net ran forward -> 192 vs 576 crash -> always fallback.
        # Conv1d mixes the 256 spatial positions for each of the 192 feature channels (kernel=1).
        self.gmlp=_torch_li.nn.Module()
        self.gmlp.proj_in=_torch_li.nn.Linear(ch, ch*4)
        self.gmlp.proj_spatial=_torch_li.nn.Conv1d(window_size*window_size, window_size*window_size, 1)
        self.gmlp.proj_out=_torch_li.nn.Linear(ch*2, ch)
        # Biases are separate params in .pth: proj_in.bias (384,), proj_spatial.bias (256,), proj_out.bias (96,)
    def forward(self, x, norm1, norm2):
        # x: (B,C,H,W). nunif WindowGMLP2d.forward already ends with x + shortcut, and GMLPBlock does x + gmlp(...) again -> total 2x+f(x). Trained weights expect that.
        B,C,H,W=x.shape; ws=self.window_size
        h=norm1(x)  # (B,C,H,W), norm1 weight (C,)
        # v8.3 FIX (SSL3D/nunif): shift=True means cyclic shift by ws//2 BEFORE windowing,
        # and shift back AFTER. Old code ignored self.shift -> enc1 + enc2[1,3] used wrong windows.
        _shifted=False
        if getattr(self,'shift',False):
            h=_torch_li.roll(h, shifts=(-(ws//2), -(ws//2)), dims=(2,3)); _shifted=True
        pad_h=(ws-H%ws)%ws; pad_w=(ws-W%ws)%ws
        if pad_h or pad_w: h=_torch_li.nn.functional.pad(h,(0,pad_w,0,pad_h))
        Hp,Wp=h.shape[2],h.shape[3]
        h=h.view(B,C,Hp//ws,ws,Wp//ws,ws).permute(0,2,4,3,5,1).reshape(B,-1,ws*ws,C)  # (B,N,256,C)
        z=self.gmlp.proj_in(h)  # enc1: (B,N,256,384), enc2: (B,N,64,768)
        # v8.1 FIX: split was hardcoded 192. enc2 ch=192 -> z is 768 wide, must split 384/384.
        # Old code split 192/576 -> u (192) * v2 (576) -> "size 192 vs 576 at dim 3" -> self-test failed -> fallback.
        _half=C*2  # v8.4 FIX: was ch*2, but forward() unpacks B,C,H,W - ch only exists in __init__ -> NameError -> self-test failed -> fallback
        u,v=z[...,:_half],z[...,_half:]
        # v: (B,N,256,192) -> v2: (B,N,192,256). Conv1d: (B*N, C_in=256, L=192)
        v2=v.permute(0,1,3,2)  # (B,N,192,256)
        _BN=v2.shape[0]*v2.shape[1]
        v2=v2.reshape(_BN, v2.shape[2], v2.shape[3]).permute(0,2,1)  # (B*N,256,192)
        v2=self.gmlp.proj_spatial(v2)  # (B*N,256,192)
        # v8.1 FIX: spatial size was hardcoded 256 (enc1 ws=16). enc2 ws=8 -> S=64, not 256.
        _S=ws*ws
        v2=v2.permute(0,2,1).reshape(B, -1, v.shape[-1], _S).permute(0,1,3,2)  # (B,N,S,ch*2)
        h2=u*v2  # (B,N,256,192) gating
        h2=norm2(h2)  # v7.7 FIX: norm2 (192,) on 192-dim BEFORE proj_out, NOT on 96-dim output
        h2=self.gmlp.proj_out(h2)  # (B,N,256,96)
        h2=h2.view(B,Hp//ws,Wp//ws,ws,ws,C).permute(0,5,1,3,2,4).reshape(B,C,Hp,Wp)
        if pad_h or pad_w: h2=h2[:,:,:H,:W]
        if _shifted: h2=_torch_li.roll(h2, shifts=(ws//2, ws//2), dims=(2,3))
        return x + h2  # shortcut INSIDE GMLP, Block will add x again -> 2x+f(x) as trained
class _GLUConvMLP(_torch_li.nn.Module):
    def __init__(self, in_ch, out_ch, kernel_size=3, mlp_ratio=1):
        super().__init__(); mid=int(out_ch*mlp_ratio)
        self.pad=_torch_li.nn.ReplicationPad2d(((kernel_size-1)//2,)*4)
        self.w1=_torch_li.nn.Conv2d(in_ch, mid, 1)
        self.w2=_torch_li.nn.Conv2d(mid//2, out_ch, kernel_size)
    def forward(self, x):
        x=self.w1(x); x=_torch_li.nn.functional.glu(x, dim=1); x=self.pad(x); x=self.w2(x); return x
class _GMLPBlock(_torch_li.nn.Module):
    def __init__(self, ch, window_size, mlp_ratio=2, shift=False, kernel_size=3):
        super().__init__(); self.gmlp=_WindowGMLP2d(ch, window_size, shift=shift, mlp_ratio=mlp_ratio)
        self.norm1=_FastLayerNorm(ch, bias=False); self.norm2=_FastLayerNorm(ch*mlp_ratio, bias=False)
        self.glu_conv=_GLUConvMLP(ch, ch, mlp_ratio=1, kernel_size=kernel_size)
    def forward(self, x):
        x=x+self.gmlp(x, self.norm1, self.norm2); x=x+self.glu_conv(x); return x
class _SeparableGaussian(_torch_li.nn.Module):
    def __init__(self, ch=1, kernel_size=15):
        super().__init__(); k=_torch_li.arange(kernel_size, dtype=_torch_li.float32)-(kernel_size-1)/2
        g=_torch_li.exp(-0.5*(k/3.0)**2); g=g/g.sum()
        # v8.0 FIX: .pth has 81 keys, NO mask_blur.*. Old register_buffer (persistent=True)
        # put 2 extra keys into state_dict -> 83 vs 81 -> strict=True always failed with
        # "Missing key(s): mask_blur.weight, mask_blur.weight_h" -> _n=0 -> fallback.
        # persistent=False keeps them usable but OUT of state_dict, exactly like the original.
        self.register_buffer('weight', g.view(1,1,-1,1), persistent=False)
        self.register_buffer('weight_h', g.view(1,1,1,-1), persistent=False)
        self.pad=kernel_size//2
    def forward(self, x):
        # depthwise separable gaussian, same as SeparableGaussianFilter2d
        # Pad before EACH pass, else size shrinks
        wv=self.weight.repeat(x.shape[1],1,1,1); wh=self.weight_h.repeat(x.shape[1],1,1,1)
        x=_torch_li.nn.functional.pad(x, (0,0,self.pad,self.pad), mode='replicate')
        x=_torch_li.nn.functional.conv2d(x, wv, groups=x.shape[1])
        x=_torch_li.nn.functional.pad(x, (self.pad,self.pad,0,0), mode='replicate')
        x=_torch_li.nn.functional.conv2d(x, wh, groups=x.shape[1])
        return x
class _GenericLightInpaint(_torch_li.nn.Module):
    """v7.5: REAL LightInpaintV1 (not generic diffusion). Names match .pth exactly."""
    def __init__(self):
        super().__init__(); self.downscaling_factor=4; self.mod=16; self.i2i_offset=16
        C=96; C2=C*2; pack=self.downscaling_factor**2
        self.mask_bias=_torch_li.nn.Parameter(_torch_li.zeros(1,C,1,1))
        self.patch=_torch_li.nn.Sequential(_torch_li.nn.Conv2d(3*pack,C,1), _torch_li.nn.LeakyReLU(0.2, inplace=True))
        self.enc1=_GMLPBlock(C, window_size=16, mlp_ratio=2, shift=True)
        self.down=_torch_li.nn.Conv2d(C,C2,2,stride=2)
        self.enc2=_torch_li.nn.Sequential(_GMLPBlock(C2,8,2,False),_GMLPBlock(C2,8,2,True),_GMLPBlock(C2,8,2,False),_GMLPBlock(C2,8,2,True))
        self.up=_torch_li.nn.Conv2d(C2,C*4,1)
        self.dec1=_GMLPBlock(C, window_size=16, mlp_ratio=2, shift=False)
        self.to_image=_torch_li.nn.Sequential(_torch_li.nn.ReplicationPad2d((1,)*4), _torch_li.nn.Conv2d(C,3*pack,3))
        self.mask_blur=_SeparableGaussian(1, kernel_size=15)
    def preprocess(self, x, mask, closing=False, inner_dilation=0, outer_dilation=0, base_width=None):
        # Use local mask helpers (same as iw3.dilation): closing -> outer -> inner
        m=mask.float()
        if closing:
            try: m=_li_mask_closing(m)
            except Exception: pass
        if outer_dilation!=0:
            m=_li_dilate_all(m, outer_dilation) if outer_dilation>0 else _li_erode_all(m, -outer_dilation)
        if inner_dilation!=0:
            m=_li_dilate_all(m, inner_dilation) if inner_dilation>0 else _li_erode_all(m, -inner_dilation)
        m=m.float()  # v8.6 FIX: dilate/erode/closing helpers return BOOL (…>0.5). 1-bool crashes: "Subtraction with bool tensor". Real LightInpaintV1.preprocess floats the mask.
        x=x*(1-m)
        # mask_blur may have padding bug in simplified version - fall back to mask if shape mismatches
        try: mb=self.mask_blur(m)
        except Exception: mb=m
        if mb.shape!=m.shape: mb=m
        mask=_torch_li.clamp(mb+m,0,1)
        return x, mask
    def infer(self, x, mask, closing=False, inner_dilation=0, outer_dilation=0, base_width=None):
        x,mask=self.preprocess(x,mask,closing=closing,inner_dilation=inner_dilation,outer_dilation=outer_dilation,base_width=base_width)
        return self.forward(x,mask,skip_i2i_offset=True)
    def _forward(self, x, mask):
        x=_torch_li.nn.functional.pixel_unshuffle(x, self.downscaling_factor)
        x=self.patch(x)
        mask=_torch_li.nn.functional.pixel_unshuffle(mask, self.downscaling_factor).amax(dim=1,keepdim=True)>0.99
        x=_torch_li.where(mask, self.mask_bias.to(x.dtype), x)
        x1=self.enc1(x); x2=self.down(x1); x2=self.enc2(x2); x2=self.up(x2); x2=_torch_li.nn.functional.pixel_shuffle(x2,2)
        x=self.dec1(x1+x2); x=self.to_image(x); x=_torch_li.nn.functional.pixel_shuffle(x, self.downscaling_factor); return x
    def forward(self, x, mask, skip_i2i_offset=False):
        src=x; x=(x-0.5)/0.5
        H,W=x.shape[2:]
        pad1=((self.mod*self.downscaling_factor)-W%(self.mod*self.downscaling_factor))%(self.mod*self.downscaling_factor)
        pad2=((self.mod*self.downscaling_factor)-H%(self.mod*self.downscaling_factor))%(self.mod*self.downscaling_factor)
        x=_torch_li.nn.functional.pad(x,(0,pad1,0,pad2),mode='replicate'); mask=_torch_li.nn.functional.pad(mask,(0,pad1,0,pad2),mode='replicate')
        x=self._forward(x,mask)
        x=_torch_li.nn.functional.pad(x,(0,-pad1,0,-pad2)); mask=_torch_li.nn.functional.pad(mask,(0,-pad1,0,-pad2))
        if not skip_i2i_offset:
            src=_torch_li.nn.functional.pad(src,(-self.i2i_offset,)*4); mask=_torch_li.nn.functional.pad(mask,(-self.i2i_offset,)*4); x=_torch_li.nn.functional.pad(x,(-self.i2i_offset,)*4)
        mask=mask.expand_as(src); src=src*(1-mask)+x*mask
        if not self.training: src=src.clamp(0,1)
        return src
def _download_light_inpaint():
    """v7.8 FIX: this function was CALLED but never DEFINED in v7.7, so _load_light_inpaint raised
    NameError on its first line -> every run fell back to shift_by_depth, holes stayed black.
    No download: user already has models/light_inpaint.pth (8.7 MB) locally. Just resolve it."""
    try:
        from pathlib import Path as _P
        cands=[]
        try: cands.append(APP_DIR / "models" / "light_inpaint.pth")
        except Exception: pass
        try: cands.append(_P(__file__).parent / "models" / "light_inpaint.pth")
        except Exception: pass
        try: cands.append(_P.cwd() / "models" / "light_inpaint.pth")
        except Exception: pass
        for _c in cands:
            try:
                if _c and _c.exists() and _c.stat().st_size>1000000:
                    print(f"[LightInpaint] local checkpoint found: {_c} size={_c.stat().st_size/1024/1024:.1f} MB")
                    return _c
            except Exception: pass
        print(f"[LightInpaint] local checkpoint NOT found, tried: {cands}")
        return None
    except Exception as e:
        print(f"[LightInpaint] _download_light_inpaint failed: {e}"); return None
def _load_light_inpaint():

    """v6.9: NO external inpaint package. Only torch.load."""
    global _LIGHT_INPAINT,_LIGHT_INPAINT_Tried,_LIGHT_INPAINT_LAST_ERROR
    if _LIGHT_INPAINT_Tried: return _LIGHT_INPAINT
    _LIGHT_INPAINT_Tried=True
    # ---- v8.5 REAL attempt (own try/except, falls through to old path on any failure) ----
    try:
        _base=Path(__file__).parent
        _has_rowan=(_base/"SSL3D_rowan_inpaint.py").exists()
        _has_iw3=(_base/"iw3"/"light_inpaint_v1.py").exists()
        _has_nunif=(_base/"nunif").exists()
        print(f"[LightInpaint] REAL check: SSL3D_rowan_inpaint.py={_has_rowan} iw3/light_inpaint_v1.py={_has_iw3} nunif/={_has_nunif}")
        if _has_rowan and _has_iw3 and _has_nunif:
            import sys as _sys
            if str(_base) not in _sys.path: _sys.path.insert(0,str(_base))
            import SSL3D_rowan_inpaint as _rowan
            from iw3.light_inpaint_v1 import LightInpaintV1 as _RealLight
            ckpt_path=_download_light_inpaint()
            if ckpt_path is None: raise RuntimeError("light_inpaint.pth not found")
            print(f"[LightInpaint] REAL checkpoint: {ckpt_path} size={ckpt_path.stat().st_size/1024/1024:.1f} MB")
            dev="cuda" if _torch_li.cuda.is_available() else "cpu"
            model=_RealLight()
            ckpt=_torch_li.load(str(ckpt_path), map_location="cpu", weights_only=False)
            if isinstance(ckpt,dict) and "state_dict" in ckpt: ckpt=ckpt["state_dict"]
            res=model.load_state_dict(ckpt, strict=False)
            print(f"[LightInpaint] REAL load_state_dict: missing={list(getattr(res,'missing_keys',[]))} unexpected={list(getattr(res,'unexpected_keys',[]))}")
            model.eval()
            if dev=="cuda": model.cuda()
            wrapped=_rowan.load_light_model_auto(model, device=dev)
            _inner,_fb=_rowan._get_inner(wrapped) if hasattr(_rowan,'_get_inner') else (wrapped.model,False)
            try:
                _x=_torch_li.rand(1,3,128,128,device=dev); _m=(_torch_li.rand(1,1,128,128,device=dev)>0.9).float()
                with _torch_li.no_grad(): _y=_inner.infer(_x,_m,closing=False,inner_dilation=0,outer_dilation=0,base_width=128)
                print(f"[LightInpaint] REAL self-test OK via direct Light.infer -> {tuple(_y.shape)}")
            except Exception as _e3:
                import traceback; traceback.print_exc()
                print(f"[LightInpaint] REAL SELF-TEST FAILED: {_e3}")
                raise
            globals()["_REAL_INPAINT_MODULE"]=_rowan
            _LIGHT_INPAINT=wrapped
            print(f"[LightInpaint] REAL LightInpaintV1 loaded OK on {dev} (nunif, NOT reimplemented)")
            return _LIGHT_INPAINT
        else:
            print("[LightInpaint] REAL modules NOT found in Mini folder -> reimplemented fallback. Copy nunif/ + iw3/ + SSL3D_rowan_inpaint.py from your SSL3D folder next to this .py to use the REAL LightInpaint.")
    except Exception as _e_real:
        import traceback; traceback.print_exc()
        print(f"[LightInpaint] REAL import failed ({_e_real}) -> falling back to reimplemented net.")
        globals()["_REAL_INPAINT_MODULE"]=None
    try:
        ckpt_path=_download_light_inpaint()
        if ckpt_path is None: _LIGHT_INPAINT_LAST_ERROR="download failed"; return None
        print(f"[LightInpaint] checkpoint: {ckpt_path} size={ckpt_path.stat().st_size/1024/1024:.1f} MB")
        dev="cuda" if _torch_li.cuda.is_available() else "cpu"
        try: obj=_torch_li.load(str(ckpt_path), map_location="cpu", weights_only=False)
        except Exception as _e:
            print(f"[LightInpaint] torch.load full failed: {_e}")
            obj=_torch_li.load(str(ckpt_path), map_location="cpu", weights_only=True)
        if hasattr(obj,"infer"):
            print(f"[LightInpaint] full model object, type={type(obj).__name__}")
            try: obj=obj.to(dev).eval()
            except Exception: pass
            _LIGHT_INPAINT=_LightWrapper(obj, device=dev)
            print(f"[LightInpaint] loaded OK on {dev} (torch.load only)")
            return _LIGHT_INPAINT
        if isinstance(obj,dict):
            sd=obj.get("state_dict", obj.get("model", obj))
            print(f"[LightInpaint] dict ckpt keys={list(obj.keys())[:10]}")
            if isinstance(sd,dict):
                print(f"[LightInpaint] state_dict keys={len(sd)}, sample:")
                for _k in list(sd.keys())[:15]:
                    try: print(f"  {_k} shape={tuple(sd[_k].shape)}")
                    except Exception: print(f"  {_k}")
                net=_GenericLightInpaint()
                try:
                    _res=net.load_state_dict(sd, strict=False)
                    # strict=False still raises on size mismatch, but tolerates missing/extra.
                    # Success = all 81 .pth keys loaded, no unexpected keys.
                    _missing=list(getattr(_res,'missing_keys',[])); _unexpected=list(getattr(_res,'unexpected_keys',[]))
                    print(f"[LightInpaint] load result: missing={_missing} unexpected={_unexpected}")
                    if _unexpected: raise RuntimeError(f"unexpected keys: {_unexpected}")
                    if any('mask_blur' not in _k for _k in _missing): raise RuntimeError(f"missing real keys: {_missing}")
                    _n=len(sd)
                    print(f"[LightInpaint] generic net matched {_n}/{len(sd)} keys")
                except Exception as _e2:
                    _n=0; print(f"[LightInpaint] generic load FAILED (strict): {_e2}")
                try: net=net.to(dev).eval()
                except Exception: pass
                _LIGHT_INPAINT=_LightWrapper(net, device=dev)
                if _n==0:
                    print("[LightInpaint] WARNING: 0 keys matched - send the 3rd attachment (model definition) and I will map its exact layer names.")
                    _LIGHT_INPAINT.is_fallback=True
                    return _LIGHT_INPAINT
                # v7.9 SELF-TEST: run one tiny infer NOW so a forward bug shows full traceback here,
                # not hidden later as per-image "fallback ... 192 vs 576" with no stack.
                try:
                    _x=_torch_li.rand(1,3,128,128,device=dev); _m=(_torch_li.rand(1,1,128,128,device=dev)>0.9).float()
                    with _torch_li.no_grad(): _y=net.infer(_x,_m)
                    print(f"[LightInpaint] self-test OK, dummy infer -> {tuple(_y.shape)}")
                except Exception as _e3:
                    import traceback; traceback.print_exc()
                    print(f"[LightInpaint] SELF-TEST FAILED: {_e3} -> will fallback, see traceback above")
                    _LIGHT_INPAINT.is_fallback=True
                return _LIGHT_INPAINT
        print(f"[LightInpaint] unknown .pth format type={type(obj).__name__}, generic fallback")
        _LIGHT_INPAINT=_LightWrapper(_GenericLightInpaint().to(dev).eval(), device=dev); _LIGHT_INPAINT.is_fallback=True
        return _LIGHT_INPAINT
    except Exception as e:
        import traceback; _LIGHT_INPAINT_LAST_ERROR=f"{e}\n{traceback.format_exc()[-1200:]}"
        print("[LightInpaint] load failed:",e); return None
def _light_inpaint_right_eye(warped_np, hole_mask_bool):
    """warped_np: (H,W,3) uint8 right eye. hole_mask_bool: (H,W) True=needs fill. Returns uint8."""
    try:
        mdl=_load_light_inpaint()
        if mdl is None: return None
        inner,is_fb=_li_get_inner(mdl)
        if inner is None or is_fb: return None
        dev="cuda" if _torch_li.cuda.is_available() else "cpu"
        eye=_torch_li.from_numpy(np.ascontiguousarray(warped_np,dtype=np.float32)/255.0).permute(2,0,1).unsqueeze(0).to(dev)
        mask=_torch_li.from_numpy(np.ascontiguousarray(hole_mask_bool.astype(np.float32))).unsqueeze(0).unsqueeze(0).to(dev)
        if mask.sum()==0: return warped_np
        # v6.7: hole mask dilate 2px - large holes need wider context, else edge stays torn
        try:
            import cv2 as _cv2
            _m=(mask.detach().cpu().numpy()[0,0]>0.5).astype(np.uint8)*255  # v8.4 FIX: was _np, not defined here
            _m=_cv2.dilate(_m, np.ones((3,3),np.uint8), iterations=2)
            mask=_torch_li.from_numpy(_m.astype(np.float32)/255.0).unsqueeze(0).unsqueeze(0).to(dev)
            print(f"[LightInpaint] hole mask dilated +2px, now {int((mask>0.5).sum())} px (was {int((mask>0.5).sum())} px before dilate is logged in caller)")
        except Exception as _e: print("[LightInpaint] mask dilate skipped:",_e)
        with _torch_li.no_grad():
            out=_li_inpaint_single_light(inner,eye,mask,is_left=False,inner_dilation=0,outer_dilation=0,base_width=eye.shape[-1],target_w=LIGHT_INPAINT_TARGET_W)  # v6.7: inpaint range x2, 2->4
        res=(out.detach().cpu().numpy()[0].transpose(1,2,0)*255.0).clip(0,255).astype(np.uint8)
        print(f"[LightInpaint] filled {(hole_mask_bool).sum()} hole px at {LIGHT_INPAINT_TARGET_W}px")
        return res
    except Exception as e:
        print("[LightInpaint] infer failed, fallback to cv2:",e); return None

def estimate_depth(img_np, mode="depthpro2"):
    # v3.5: ONLY real depth model. No grayscale fallback.
    d=estimate_depth_depthpro2(img_np)
    if d is not None: return d
    raise RuntimeError("REAL_DEPTH_UNAVAILABLE:\n" + globals().get("_DEPTHPRO2_LAST_ERROR", "Unknown - see console for [DepthPro2] logs."))
def _forward_warp_with_holes(img_np, depth_s, disp, outer_side=None):
    # v10.9: outer_side = 'left' for left eye (smear left edge only), 'right' for right eye
    # (smear right edge only). None = legacy single-eye path, smear both (old behaviour).
    """v6.5 ROOT FIX: backward remap NEVER creates holes - it stretches pixels to fill gaps.
    That is why your right eye shows smeared / torn fingers + globe edge: there was no hole
    for light_inpaint to fill, only stretched pixels. Forward splatting DOES create true holes.
    Returns (warped uint8, hole_mask bool True=never written)."""
    h,w=depth_s.shape
    try:
        import torch as _t
        dev="cuda" if _t.cuda.is_available() else "cpu"
        img_t=_t.from_numpy(img_np.astype(np.float32)/255.0).permute(2,0,1).to(dev)  # (3,H,W)
        disp_t=_t.from_numpy(disp.astype(np.float32)).to(dev)
        depth_t=_t.from_numpy(depth_s.astype(np.float32)).to(dev)
        ys,xs=_t.meshgrid(_t.arange(h,device=dev),_t.arange(w,device=dev),indexing="ij")
        dst_x=_t.clamp(_t.round(xs+disp_t).long(),0,w-1)
        dst_idx=(ys*w+dst_x).reshape(-1)  # (H*W,)
        src_flat=img_t.reshape(3,-1)  # (3,H*W)
        depth_flat=depth_t.reshape(-1)
        # Near pixels win: sort by depth descending, scatter last-wins -> use argsort ascending then scatter (near overwrites far)
        order=_t.argsort(depth_flat, stable=True)  # far first, near last
        canvas=_t.zeros((3,h*w),device=dev,dtype=_t.float32)
        written=_t.zeros((h*w,),device=dev,dtype=_t.bool)
        canvas.index_copy_(1, dst_idx[order], src_flat[:,order])
        written.index_copy_(0, dst_idx[order], _t.ones_like(dst_idx[order],dtype=_t.bool))
        # v7.7 stretch-mask (from iw3_mask.py): index = source x each target pixel came from
        idx_canvas=_t.full((h*w,), -1, device=dev, dtype=_t.float32)
        src_x_flat=xs.reshape(-1).float()
        idx_canvas.index_copy_(0, dst_idx[order], src_x_flat[order])
        # OOB: pixels whose dst_x was clamped are NOT holes if they actually landed at edge - check original dst before clamp
        raw_dst=xs+disp_t
        oob=((raw_dst<0)|(raw_dst>=w)).reshape(-1)
        # Pixels that went OOB leave a hole at the edge they left from? No - OOB strip is at destination edge, mark it:
        hole=~written.reshape(h,w)
        # v10.7 ROOT FIX - the bright edge IS a warp hole, and this line was the bug:
        # old code: `hole[...]=hole[...]|True if False else hole[...]` -> Python parses it as
        # `(hole|True) if False else hole`, i.e. ALWAYS the else branch = NO-OP. The OOB
        # strip was NEVER marked as hole. Worse, dst_x was clamped to 0..w-1, so OOB source
        # pixels landed ON the edge and marked it "written" with clamped edge colour.
        # If the edge was bright (flame/sky), you got a bright stretched strip. If it was
        # dark, a dark strip. Same bug at 1.0x, Auto, and 3.0x - strength only changes width.
        # Fix: per-row OOB strip = hole, and clear it to black so LightInpaint / cv2 sees it.
        # Per-row (not global max): far rows have small disp, their edge pixels are real.
        # v10.9: OOB marking OUTER ONLY. v10.7-10.8 marked BOTH edges as holes for EACH eye,
        # so the INNER edge (left eye right edge, right eye left edge = centre seam) was also
        # treated as a hole and then smeared/inpainted. That is the smear in the user's screenshot
        # at the centre seam. Inner edge pixels are real, never OOB holes.
        try:
            # v13.8: vectorized OOB (was for _y in range(1280) Python loop per eye per frame = 1.48M iterations for 579f)
            import torch as _t2
            _row_max=disp.max(axis=1).values if hasattr(disp,"max") else None
            # disp here is torch tensor on cuda; use torch broadcasting, no Python loop
            _xs=_t2.arange(w, device=disp.device).unsqueeze(0)  # (1,W)
            if outer_side in (None,"left"):
                _rm=disp.max(dim=1).values.clamp(min=0)  # (H,)
                hole = hole | (_xs < _rm.unsqueeze(1))
            if outer_side in (None,"right"):
                _rn=disp.min(dim=1).values.clamp(max=0).abs()  # (H,)
                hole = hole | (_xs >= (w - _rn.unsqueeze(1)))
        except Exception as _oe: print(f"[OOB] per-row marking failed {_oe}")
        warped=(canvas.reshape(3,h,w).permute(1,2,0).detach().cpu().numpy()*255.0).clip(0,255).astype(np.uint8)
        # Clear holes to black: never let clamped edge colour masquerade as real pixels.
        try: warped[hole]=0
        except Exception: pass
        # v7.7: stretched band IS damage, even though it was "written". iw3_mask.py: iw3 mask only 0.12% (1px specks), real band 16% (11px wide), overlap 0.3%.
        # grad = index[x]-index[x-1]; <0.4 = one source pixel stretched over many target pixels -> mark as hole.
        try:
            _idx=idx_canvas.reshape(h,w)
            _grad=_idx[:,1:]-_idx[:,:-1]
            # v8.9: 0.4 too loose - mild depth wobble inside a face tripped it. 0.2 = only severe stretch.
            _stretched=_grad<0.2
            _mask=_t.zeros((h,w),device=dev,dtype=_t.bool)
            _mask[:,1:]|=_stretched; _mask[:,:-1]|=_stretched
            _mask[:,:-1]&=(~(_grad<-1.0))  # jump backwards = occlusion boundary, pixels are real
            # run filter min_run=3: drop runs <3px (resampling, not damage)
            # v8.9: min_run 3->5, thin bands inside a face are resampling, not damage.
            _f=_mask.float().unsqueeze(0).unsqueeze(0)
            _eroded=-_t.nn.functional.max_pool2d(-_f,(1,5),stride=1,padding=(0,2))
            _kept=_t.nn.functional.max_pool2d(_eroded,(1,5),stride=1,padding=(0,2))
            _mask2=(_kept>0).squeeze()&_mask
            # v8.9: NO grow. Old code grew stretch mask 2px each side - that ate real face pixels.
            _mask2=_mask2
            # Only count stretch where a source pixel actually exists (idx>=0) and not already unwritten edge
            _mask2&=(idx_canvas.reshape(h,w)>=0)
            _n_stretch=int(_mask2.sum().item()); _n_unwritten=int(hole.sum().item())
            hole=hole|_mask2
            print(f"[StretchMask] unwritten={_n_unwritten} px, stretched added={_n_stretch} px, total holes={int(hole.sum().item())} px - v7.6 only had unwritten, so wavy black stretch bands were never inpainted")
        except Exception as _e:
            print(f"[StretchMask] failed {_e}, using unwritten only")
        # v10.8: Outer OOB holes are NOT given to LightInpaint. User is right: generative
        # inpaint invents colour at the edge (bright flame / sky hallucination). Outer edge
        # has no "behind" content to invent - the correct fill is to smear the nearest
        # INNER valid pixel outward, i.e. edge replication. Internal holes STAY as holes
        # for LightInpaint (they have real occluded content behind them).
        # How: recompute per-row OOB strip, find first valid pixel just inside it, copy it
        # outward flat. Then clear those pixels from hole so LightInpaint never touches them.
        try:
            _row_max2=disp.max(axis=1); _row_min2=disp.min(axis=1)
            _n_smeared=0
            for _y in range(h):
                # v10.9: smear OUTER ONLY. If this is the left eye, _ln only; right eye, _rn only.
                # Inner edge (outer_side's opposite) stays untouched - no smear, no inpaint from OOB.
                _ln=int(min(w,round(float(_row_max2[_y])))) if _row_max2[_y]>0 and outer_side in (None,"left") else 0
                _rn=int(min(w,round(float(-_row_min2[_y])))) if _row_min2[_y]<0 and outer_side in (None,"right") else 0
                if _ln>0:
                    _s=_ln
                    while _s<w and bool(hole[_y,_s].item()): _s+=1
                    if _s<w:
                        warped[_y,:_ln]=warped[_y,_s]; hole[_y,:_ln]=False; _n_smeared+=_ln
                if _rn>0:
                    _s=w-_rn-1
                    while _s>=0 and bool(hole[_y,_s].item()): _s-=1
                    if _s>=0:
                        warped[_y,w-_rn:]=warped[_y,_s]; hole[_y,w-_rn:]=False; _n_smeared+=_rn
            # Remaining holes (internal) must be black for inpaint to see them.
            try: warped[hole.detach().cpu().numpy()]=0
            except Exception: pass
            print(f"[OuterSmear] smeared {_n_smeared} px outward from inner neighbours, remaining holes={int(hole.sum().item())} px for LightInpaint")
        except Exception as _se: print(f"[OuterSmear] failed {_se}, OOB stays as hole for inpaint")
        hole_np=hole.detach().cpu().numpy()
        # Clean: isolated 1px holes from rounding are not real disocclusion, keep only holes >=3px wide via closing
        return warped, hole_np
    except Exception as e:
        print("[ForwardWarp] failed, fallback to remap:",e)
        xs,ys=np.meshgrid(np.arange(w,dtype=np.float32),np.arange(h,dtype=np.float32))
        warped=cv2.remap(img_np, xs+disp, ys, interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(0,0,0))
        valid=cv2.remap(np.ones((h,w),np.float32), xs+disp, ys, interpolation=cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
        return warped, (valid<0.5)
def _generative_inpaint_occlusion(warped, depth, disp):
    # v6.5: DISABLED - old gradient-percentile mask painted 100k+ px (see logs: 158k, 210k) and smeared faces/hands.
    # Real holes are now handled ONCE in shift_by_depth via forward warp. This fn is kept as no-op for compat.
    return warped
def shift_by_depth(img_np, depth, shift_px, direction=1):
    h,w=depth.shape
    if not HAS_CV2:
        disp=(direction*shift_px*0.6*(depth-0.5)).astype(np.float32)
        xs,ys=np.meshgrid(np.arange(w,dtype=np.float32),np.arange(h,dtype=np.float32))
        xi=np.clip(np.round(xs+disp).astype(int),0,w-1); return img_np[ys.astype(int),xi]
    d8=(np.clip(depth,0,1)*255).astype(np.uint8)
    try: depth_s=cv2.edgePreservingFilter(d8, flags=1, sigma_s=80, sigma_r=0.5).astype(np.float32)/255.0
    except Exception: depth_s=depth
    # v9.5: depth blur from CODE constant, was hardcoded 12 (that + dilation 2px merged fg/bg).
    try: _ds=float(globals().get("DEPTH_SMOOTH_SIGMA", 5.0))
    except Exception: _ds=5.0
    depth_s=cv2.GaussianBlur(depth_s,(0,0),_ds)
    # v9.6 FOREGROUND NOT FLATTENED - two old flatteners fixed:
    # 1) Gamma 0.5 applied to ALL t compressed the top: 0.9->0.949, 0.8->0.894, nose vs cheek
    #    0.10 gap became 0.055, so foreground looked like a cardboard cutout.
    #    Now gamma ONLY below 0.6 (background), rescaled to meet at 0.6, foreground t>0.6 untouched.
    # 2) Smoothstep t*t*(3-2t) has ZERO slope at t=1, so foreground plateaued to one disp.
    #    Now ease = 0.4*smoothstep + 0.6*linear, slope at top = 0.6, foreground keeps its gradient.
    try: _g=float(depth_gamma) if depth_gamma is not None else float(DEPTH_GAMMA)
    except Exception: _g=1.0
    _g=max(0.2,min(3.0,_g))
    t=np.clip(depth_s,0,1)
    if abs(_g-1.0)>0.001:
        _pivot=0.6
        _scale=_pivot/(np.power(_pivot,_g))
        _t_bg=np.power(np.clip(t,0,_pivot),_g)*_scale
        t=np.where(t<=_pivot, _t_bg, t)
        print(f"[DepthGamma] gamma={_g:.2f} (BG-only lift, FG t>0.6 untouched)")
    _smooth=t*t*(3-2*t)
    ease=0.4*_smooth+0.6*t
    disp=(direction*shift_px*0.6*(ease-0.5)*2).astype(np.float32)
    # v13.5: was hardcoded 8 (4x make_sbs), now follows DISP_BLUR_SIGMA - same edge sharpness in both paths
    try: _db2=float(globals().get("DISP_BLUR_SIGMA", 0.8))
    except Exception: _db2=0.8
    disp=cv2.GaussianBlur(disp,(0,0),_db2)
    # v6.5: forward warp -> TRUE holes -> ONE light_inpaint pass (v6.1-6.4 did TWO passes, 2nd smeared the 1st)
    warped, hole = _forward_warp_with_holes(img_np, depth_s, disp)
    print(f"[ForwardWarp] holes={int(hole.sum())} px ({hole.mean()*100:.2f}% of image) - v6.1 backward remap had 0 true holes, only stretch")
    if hole.sum()>=30:
        filled=_light_inpaint_right_eye(warped, hole)
        if filled is not None: warped=filled
    return warped
def auto_disparity(img_pil, depth):
    # v5.0 AUTO by content: same 1.6 is too strong for selfie, too weak for landscape.
    # depth 0..1, near=1 white, far=0 black.
    # v8.7 EDGE GUARD: the old version only looked at global fg/bg/span. A portrait with a
    # SHARP occlusion edge (face vs background, phoenix wings vs hall) got the same 28px as a
    # soft landscape. Hole width at an edge ~= 0.6 * shift * depth_jump. At shift=28, jump~1
    # -> ~17px hole + dilation 4 -> LightInpaint smears the face edge (see phoenix right eye).
    # Light handles ~<=12px holes cleanly, so sharp-edge images are capped to shift<=20 total (10 per eye).
    w = img_pil.size[0]
    span = float(np.clip(np.percentile(depth, 98) - np.percentile(depth, 2), 0, 1))
    fg=float((depth>0.7).mean()); bg=float((depth<0.3).mean()); std=float(depth.std())
    try:
        gy,gx=np.gradient(depth.astype(np.float32))
        grad=np.hypot(gx,gy)
        edge_frac=float((grad>0.02).mean())
        max_jump=float(np.percentile(grad,99.9))
    except Exception:
        edge_frac=0.0; max_jump=0.0
    sharp = edge_frac>0.05 or max_jump>0.15
    # v10.4: Auto STILL weak after v10.1. Push another +35-40% (total ~80% vs v10.0).
    # Dual-eye halves per-eye holes, so caps can go higher without breaking LightInpaint.
    # If an edge starts to smear, drop the Strength slider to 0.8x - do not go back to old Auto.
    if fg>0.35 and std<0.22:
        kind="selfie/close-portrait"; factor=1.30; cap=40.0
    elif bg>0.55 and span>0.55:
        kind="landscape/distant"; factor=2.60; cap=78.0
    elif fg>0.18 and bg>0.35 and span>0.45:
        kind="portrait/object+bg"; factor=2.00; cap=48.0
    elif span<0.25:
        kind="flat/low-depth"; factor=1.50; cap=42.0
    else:
        kind="general"; factor=2.00; cap=62.0
    if sharp:
        # Sharp occlusion edges: never let the hole get wider than Light can fill.
        factor=factor*0.90; cap=min(cap,40.0); kind=kind+"+sharp-edge"
    base = w * 0.028 * (0.6 + 0.8 * span) * factor
    out = max(4.0, min(cap, base))
    print(f"[Auto3D] kind={kind} fg={fg:.2f} bg={bg:.2f} span={span:.2f} std={std:.2f} edge_frac={edge_frac:.3f} max_jump={max_jump:.3f} factor={factor:.2f} shift={out:.1f}px")
    return out
def _forward_adv_and_fill(img_np, depth_s, disp_left, disp_right):
    """v6.8: Build adv_tuple + fill_tuple EXACTLY as Easy3D inpaint_over_forward_fill expects.
    - adv: FORWARD warp (splatting). Holes = TRUE disocclusion: BOTH side strips AND internal holes
      (behind fingers, behind globe edge, behind foreground objects). This is what was missing:
      v6.1-6.7 only passed OOB side strips, so internal holes were never inpainted.
    - fill: BACKWARD warp (remap). No holes, but stretched - used as fallback / texture reference.
    Returns (left_adv, right_adv, left_mask, right_mask), (left_fill, right_fill) as torch tensors 0..1."""
    h,w=depth_s.shape
    dev="cuda" if _torch_li.cuda.is_available() else "cpu"
    def to_t(arr): return _torch_li.from_numpy(np.ascontiguousarray(arr,dtype=np.float32)/255.0).permute(2,0,1).unsqueeze(0).to(dev)
    def fwd(disp, outer_side=None):
        warped, hole = _forward_warp_with_holes(img_np, depth_s, disp, outer_side=outer_side)
        return to_t(warped), _torch_li.from_numpy(np.ascontiguousarray(hole.astype(np.float32))).unsqueeze(0).unsqueeze(0).to(dev)
    def bwd(disp):
        xs,ys=np.meshgrid(np.arange(w,dtype=np.float32),np.arange(h,dtype=np.float32))
        return to_t(cv2.remap(img_np, xs+disp, ys, interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT))
    la,lm=fwd(disp_left, "left"); ra,rm=fwd(disp_right, "right")
    lf=bwd(disp_left); rf=bwd(disp_right)
    print(f"[ForwardFill] left holes={int((lm>0.5).sum())} px, right holes={int((rm>0.5).sum())} px (internal + sides, NOT just sides)")
    return (la,ra,lm,rm),(lf,rf)
def _cv2_fill_right_eye(warped_np, hole_mask_bool):
    """v8.2: guaranteed hole-filler, RIGHT eye only. cv2.inpaint Telea, radius 7, mask dilated 2px.
    Never touches left eye. Returns filled uint8."""
    try:
        import cv2 as _cv2
        m=(hole_mask_bool.astype(np.uint8)*255)  # v8.4 FIX: was _np (not defined in this file, numpy is np) -> cv2 filler crashed -> black holes stayed
        if int((m>0).sum())==0: return warped_np
        m=_cv2.dilate(m, np.ones((3,3),np.uint8), iterations=2)
        return _cv2.inpaint(warped_np, m, 7, _cv2.INPAINT_TELEA)
    except Exception as _e:
        print(f"[RightEye] cv2.inpaint failed: {_e}"); return warped_np
def make_sbs(img_pil, depth, max_shift=None, mode="parallel", depth_gamma=None, strength_factor=1.0):
    # v9.3 DUAL-EYE: BOTH eyes are warped + inpainted. Original is the CENTER view.
    # Total strength splits half per eye: disp_l=+half, disp_r=-half. Strength 3.6x = 1.8x per eye.
    # Per-eye hole is HALF the old single-eye hole, so Light can handle a larger total shift.
    img_np=np.array(img_pil.convert("RGB"))
    if max_shift is None: max_shift = auto_disparity(img_pil, depth)
    # Build smooth depth + disp exactly as shift_by_depth did, but for BOTH eyes
    h,w=depth.shape
    d8=(np.clip(depth,0,1)*255).astype(np.uint8)
    try: depth_s=cv2.edgePreservingFilter(d8, flags=1, sigma_s=80, sigma_r=0.5).astype(np.float32)/255.0
    except Exception: depth_s=depth
    # v9.5: depth blur from CODE constant, was hardcoded 12 (that + dilation 2px merged fg/bg).
    try: _ds=float(globals().get("DEPTH_SMOOTH_SIGMA", 5.0))
    except Exception: _ds=5.0
    depth_s=cv2.GaussianBlur(depth_s,(0,0),_ds)
    # v9.6 FOREGROUND NOT FLATTENED - two old flatteners fixed:
    # 1) Gamma 0.5 applied to ALL t compressed the top: 0.9->0.949, 0.8->0.894, nose vs cheek
    #    0.10 gap became 0.055, so foreground looked like a cardboard cutout.
    #    Now gamma ONLY below 0.6 (background), rescaled to meet at 0.6, foreground t>0.6 untouched.
    # 2) Smoothstep t*t*(3-2t) has ZERO slope at t=1, so foreground plateaued to one disp.
    #    Now ease = 0.4*smoothstep + 0.6*linear, slope at top = 0.6, foreground keeps its gradient.
    try: _g=float(depth_gamma) if depth_gamma is not None else float(DEPTH_GAMMA)
    except Exception: _g=1.0
    _g=max(0.2,min(3.0,_g))
    t=np.clip(depth_s,0,1)
    if abs(_g-1.0)>0.001:
        _pivot=0.6
        _scale=_pivot/(np.power(_pivot,_g))
        _t_bg=np.power(np.clip(t,0,_pivot),_g)*_scale
        t=np.where(t<=_pivot, _t_bg, t)
        if _SBS_CALL_COUNT[0] % 60 == 1:
            print(f"[DepthGamma] gamma={_g:.2f} (BG-only lift, FG t>0.6 untouched)")
    _smooth=t*t*(3-2*t)
    ease=0.4*_smooth+0.6*t
    # v9.3 DUAL-EYE disp: base = full interocular swing, each eye takes half.
    _base=(max_shift*0.6*(ease-0.5)*2).astype(np.float32)
    # v9.5: disp blur from CODE constant, was hardcoded 8 (smeared the depth cliff sideways).
    try: _db=float(globals().get("DISP_BLUR_SIGMA", 3.0))
    except Exception: _db=3.0
    disp_l=cv2.GaussianBlur((+0.5*_base).astype(np.float32),(0,0),_db)  # LEFT camera left of center: fg shifts RIGHT
    disp_r=cv2.GaussianBlur((-0.5*_base).astype(np.float32),(0,0),_db)  # RIGHT camera right of center: fg shifts LEFT
    
    _SBS_CALL_COUNT[0]+=1
    
    if _SBS_CALL_COUNT[0] % 60 == 1:
        print(f"[WarpDir] DUAL-EYE: left fg disp={float(disp_l[depth_s>0.7].mean()):.2f}px (must be POSITIVE), right fg disp={float(disp_r[depth_s>0.7].mean()):.2f}px (must be NEGATIVE), total={float(max_shift):.1f}px = 1.5x/eye at 3.0x")
    # v7.3: disp_l removed - left eye is NOT warped, so no left disp needed
    # v7.3: LEFT = 100% original. mask + inpaint ONLY on RIGHT eye. Never touch left.
    # v6.8-v7.2 bug: inpaint_over_forward_fill was called for BOTH eyes, so left got mask+inpaint too.
    # Easy3D does both because it warps both eyes. Here left is the reference, so left stays untouched.
    try:
        mdl=_load_light_inpaint()
        if mdl is not None:
            _inner,_is_fb=_li_get_inner(mdl)
            print(f"[LightInpaint] this image: inner={'OK' if _inner is not None else 'None'} fallback={_is_fb}")
            if _inner is None or _is_fb: raise RuntimeError("light_inpaint unavailable / fallback")
            def _inpaint_eye(_warped, _mask, _is_left):
                _eye_t=_torch_li.from_numpy(np.ascontiguousarray(_warped,dtype=np.float32)/255.0).permute(2,0,1).unsqueeze(0).to("cuda" if _torch_li.cuda.is_available() else "cpu")
                _mask_t=_torch_li.from_numpy(np.ascontiguousarray(_mask.astype(np.float32))).unsqueeze(0).unsqueeze(0).to("cuda" if _torch_li.cuda.is_available() else "cpu")
                _res=_li_inpaint_single_light(_inner, _eye_t, _mask_t, is_left=_is_left, inner_dilation=0, outer_dilation=0, base_width=_eye_t.shape[-1], target_w=LIGHT_INPAINT_TARGET_W)
                _out=(_res.detach().cpu().numpy()[0].transpose(1,2,0)*255.0).clip(0,255).astype(np.uint8)
                try:
                    _black=(_out[:,:,0]<8)&(_out[:,:,1]<8)&(_out[:,:,2]<8)&_mask
                    if int(_black.sum())>0: _out=cv2.inpaint(_out, (_black.astype(np.uint8))*255, 3, cv2.INPAINT_TELEA)
                except Exception: pass
                return _out
            _warped_left, _mask_left=_forward_warp_with_holes(img_np, depth_s, disp_l, outer_side="left")
            _warped_right, _mask_right=_forward_warp_with_holes(img_np, depth_s, disp_r, outer_side="right")
            left=_inpaint_eye(_warped_left, _mask_left, True)
            right=_inpaint_eye(_warped_right, _mask_right, False)
            print(f"[ForwardFill] v9.3 DUAL-EYE light_inpaint dil=0, left holes={int(_mask_left.sum())} px, right holes={int(_mask_right.sum())} px")
        else:
            raise RuntimeError("light_inpaint unavailable")
    except Exception as e:
        # v8.2: NEVER fall back to shift_by_depth - its backward remap leaves the torn/stretch
        # bands the user sees as mask black holes. Forward-warp gives TRUE holes, cv2 fills them.
        print(f"[ForwardFill] LightInpaint failed ({e}) -> forward-warp + cv2.inpaint BOTH eyes")
        try:
            _wL,_mL=_forward_warp_with_holes(img_np, depth_s, disp_l, outer_side="left")
            _wR,_mR=_forward_warp_with_holes(img_np, depth_s, disp_r, outer_side="right")
            left=_cv2_fill_right_eye(_wL, _mL); right=_cv2_fill_right_eye(_wR, _mR)
            print(f"[Fallback] cv2 filled left {int(_mL.sum())} px, right {int(_mR.sum())} px")
        except Exception as _e2:
            print(f"[Fallback] cv2 also failed ({_e2}) -> backward remap last resort, half shift per eye")
            left=shift_by_depth(img_np, depth, max_shift*0.5, +1); right=shift_by_depth(img_np, depth, max_shift*0.5, -1)
    # v9.7: SBS outer crop SCALES WITH STRENGTH. Stronger = wider OOB strip / edge tear, must cut more.
    # 1.0x -> 0.5%, 2.0x -> 0.6%, 3.0x -> 0.7%. Formula: 0.5% + (strength-1)*0.1%.
    # v9.7: cropped width MUST be even (SBS / video codecs require even width).
    try: _sf=float(strength_factor)
    except Exception: _sf=1.0
    _pct=0.005+max(0.0,(_sf-1.0))*0.001
    _cw=max(1, int(round(left.shape[1]*_pct)))
    if (left.shape[1]-_cw)%2==1: _cw+=1  # force even width
    left_c=left[:, _cw:]
    right_c=right[:, :right.shape[1]-_cw]
    if _SBS_CALL_COUNT[0] % 60 == 1:
        print(f"[Crop] SBS outer {_pct*100:.2f}% each side (strength {_sf:.1f}x): {_cw}px, {left.shape[1]} -> {left_c.shape[1]} per eye (even={left_c.shape[1]%2==0})")
    # v10.7: v10.6 gradient darkening REMOVED. User is right: real edges can be legitimately
    # bright (flame, sky, white wall). Darkening them damages real content. The bright strip
    # is NOT real content - it is a warp OOB hole (see fix below), so it must be inpainted, not darkened.

    if mode=="parallel": return Image.fromarray(np.concatenate([left_c,right_c],axis=1))
    if mode=="xd": return Image.fromarray(np.concatenate([right_c,left_c],axis=1))
    if mode=="anaglyph":
        an=np.zeros_like(left_c); an[:,:,0]=left_c[:,:,0]; an[:,:,1]=right_c[:,:,1]; an[:,:,2]=right_c[:,:,2]; return Image.fromarray(an)
    raise ValueError(mode)

# ---------- v11.1 Bundled ffmpeg/ffprobe (RELATIVE paths only) ----------
def _find_ffmpeg():
    import sys as _sys, shutil as _sh
    _names=["ffmpeg.exe","ffmpeg"] if _sys.platform.startswith("win") else ["ffmpeg","ffmpeg.exe"]
    for _n in _names:
        _p=FFMPEG_DIR/_n
        if _p.exists() and _p.is_file(): return str(_p)
    return _sh.which("ffmpeg")

def _find_ffprobe():
    import sys as _sys, shutil as _sh
    _names=["ffprobe.exe","ffprobe"] if _sys.platform.startswith("win") else ["ffprobe","ffprobe.exe"]
    for _n in _names:
        _p=FFMPEG_DIR/_n
        if _p.exists() and _p.is_file(): return str(_p)
    return _sh.which("ffprobe")

def _extract_video_frames_ffmpeg(src_video_path):
    """v11.5: extract ALL frames via bundled ffmpeg, LOSSLESS rawvideo rgb24, NOT mjpeg.
    v11.3 used mjpeg -q:v 2 (= JPG 95). JPG 95 is STILL lossy - decoded frame -> MJPEG 95
    -> SBS -> x265 = two lossy steps. That was the remaining quality loss the user saw.
    rawvideo = decoded pixels as-is, zero extra loss, >= JPG 95 (lossless). Only loss left
    is the final x265 encode itself, same as source video was encoded once.
    Returns (frames_rgb_list, fps). Raises if ffmpeg fails."""
    import subprocess as _sp
    _ffmpeg=_find_ffmpeg()
    if _ffmpeg is None: raise RuntimeError("ffmpeg not found")
    # fps via ffprobe, fallback 30
    _fps=30.0
    try:
        _probe=_find_ffprobe()
        if _probe:
            _r=_sp.run([_probe,"-v","error","-select_streams","v:0","-show_entries","stream=r_frame_rate,avg_frame_rate","-of","default=noprint_wrappers=1",str(src_video_path)], capture_output=True, text=True, timeout=30)
            for _line in _r.stdout.splitlines():
                if "frame_rate" in _line and "=" in _line:
                    _v=_line.split("=",1)[1].strip()
                    if "/" in _v:
                        _a,_b=_v.split("/",1)
                        try:
                            _f=float(_a)/float(_b)
                            if 1<=_f<=120: _fps=_f
                        except Exception: pass
                    break
    except Exception: pass
    # v11.5: need W/H for rawvideo. Get via ffprobe.
    _w=_h=None
    try:
        _probe=_find_ffprobe()
        if _probe:
            _r2=_sp.run([_probe,"-v","error","-select_streams","v:0","-show_entries","stream=width,height","-of","default=noprint_wrappers=1",str(src_video_path)], capture_output=True, text=True, timeout=30)
            for _line in _r2.stdout.splitlines():
                if _line.startswith("width="): _w=int(_line.split("=",1)[1])
                if _line.startswith("height="): _h=int(_line.split("=",1)[1])
    except Exception: pass
    if not _w or not _h: raise RuntimeError("ffprobe could not get video width/height for rawvideo extract")
    print(f"[VideoExtract] ffmpeg rawvideo rgb24 LOSSLESS {_w}x{_h} fps={_fps:.2f} src={src_video_path} (no MJPEG, no JPG loss)")
    _p=_sp.run([_ffmpeg,"-v","error","-i",str(src_video_path),"-f","rawvideo","-pix_fmt","rgb24","-"], capture_output=True, timeout=3600)
    if _p.returncode!=0: raise RuntimeError(_p.stderr.decode(errors="ignore")[-800:])
    _data=_p.stdout; _sz=_w*_h*3; _frames=[]
    import numpy as _np
    for _i in range(len(_data)//_sz):
        _frames.append(_np.frombuffer(_data[_i*_sz:(_i+1)*_sz], dtype=_np.uint8).reshape(_h,_w,3).copy())
    print(f"[VideoExtract] got {len(_frames)} frames LOSSLESS (rawvideo, no JPG)")
    if not _frames: raise RuntimeError("ffmpeg extracted 0 frames")
    return _frames, _fps

def _has_audio(src_video_path):
    """v11.2: use bundled ffprobe to check if src has any audio stream. None = unknown -> try copy."""
    import subprocess as _sp
    _probe=_find_ffprobe()
    if _probe is None or not src_video_path: return None
    try:
        _r=_sp.run([_probe,"-v","error","-select_streams","a","-show_entries","stream=index","-of","csv=p=0",str(src_video_path)], capture_output=True, text=True, timeout=30)
        _lines=[l.strip() for l in _r.stdout.splitlines() if l.strip()!=""]
        print(f"[ffprobe] {src_video_path} audio streams={len(_lines)}")
        return len(_lines)>0
    except Exception as _e:
        print(f"[ffprobe] check failed {_e}, will try audio copy anyway"); return None

# ---------- v11.0 VIDEO: DepthStream + x265 10bit ----------
def _ensure_depth_model_for_video():
    global _DEPTHPRO2
    if _DEPTHPRO2 is not None: return _DEPTHPRO2[1]
    import numpy as _np
    _dummy=_np.zeros((64,64,3),dtype=_np.uint8); _dummy[:,:,0]=128
    estimate_depth_depthpro2(_dummy)
    if _DEPTHPRO2 is None: raise RuntimeError("DepthPro2 load failed: "+globals().get("_DEPTHPRO2_LAST_ERROR",""))
    return _DEPTHPRO2[1]

def estimate_depth_video(frames_np, progress_cb=None, _is_last=False):
    """DepthStream (streaming.py) temporal depth. ONE global 2-98% norm for whole video, not per-frame."""
    import numpy as _np, torch as _torch
    if not frames_np: return []
    try: kind,(model,transform)=_ensure_depth_model_for_video(), None
    except Exception: pass
    # _ensure returns (model,transform) via _DEPTHPRO2
    try:
        kind, pack = _DEPTHPRO2; model, transform = pack
    except Exception as e:
        print(f"[VideoDepth] no model {e}, fallback per-frame"); return [estimate_depth(f) for f in frames_np]
    # v11.0 torch.compile for VIDEO: same shape every frame, compile cost amortised over 100s of frames.
    # For single images compile often loses (1 infer). For video it wins after the first clip.
    try:
        if globals().get("_TORCH_COMPILE_ENABLED") and not globals().get("_DEPTH_COMPILED"):
            model=_apply_torch_compile(model); _DEPTHPRO2=(kind,(model,transform))
    except Exception as _ce: print(f"[VideoDepth] compile apply failed {_ce}, eager")
    if not hasattr(model,"stream"):
        print("[VideoDepth] model has no .stream() - fallback per-frame (no stabilisation)")
        return [estimate_depth(f) for f in frames_np]
    try:
        _dev="cuda" if _torch.cuda.is_available() else "cpu"
        print(f"[VideoDepth] DepthStream window={VIDEO_STREAM_WINDOW} overlap={VIDEO_STREAM_OVERLAP} mode={VIDEO_STREAM_MODE} frames={len(frames_np)} dev={_dev}")
        global _PERSISTENT_STREAM, _PERSISTENT_STREAM_ID
        if _PERSISTENT_STREAM is None or _PERSISTENT_STREAM_ID != id(model):
            _PERSISTENT_STREAM=model.stream(window=VIDEO_STREAM_WINDOW, overlap=VIDEO_STREAM_OVERLAP, f_px=None, mode=VIDEO_STREAM_MODE); _PERSISTENT_STREAM_ID=id(model)
            print("[VideoDepth] NEW persistent DepthStream (ONE per video, unbuffered, KVCache 15f)")
        stream=_PERSISTENT_STREAM
        _inv=[]
        for _fi, _fr in enumerate(frames_np):
            try: _inp=transform(_fr)
            except Exception: _inp=_torch.from_numpy(_fr.astype("float32")/255.0).permute(2,0,1)
            try: _inp=_inp.to(_dev)
            except Exception: pass
            if _inp.dim()==4: _inp=_inp[0]
            for _p in stream.step(_inp):
                _v=_p.get("inverse_depth") if isinstance(_p,dict) else getattr(_p,"inverse_depth",None)
                if _v is None: continue
                _a=_v.detach().cpu().numpy() if hasattr(_v,"detach") else _np.array(_v)
                _a=_np.squeeze(_a).astype(_np.float32)
                if _a.shape[:2]!=_fr.shape[:2]:
                    import cv2 as _cv2; _a=_cv2.resize(_a,(_fr.shape[1],_fr.shape[0]),interpolation=_cv2.INTER_LINEAR)
                _inv.append(_a)
                if progress_cb is not None and (_fi % 6 == 0):
                    try: progress_cb(_fi, len(frames_np))
                    except Exception: pass
        for _p in (stream.flush() if _is_last else []):
            _v=_p.get("inverse_depth") if isinstance(_p,dict) else getattr(_p,"inverse_depth",None)
            if _v is None: continue
            _a=_v.detach().cpu().numpy() if hasattr(_v,"detach") else _np.array(_v)
            _a=_np.squeeze(_a).astype(_np.float32)
            if _a.shape[:2]!=frames_np[0].shape[:2]:
                import cv2 as _cv2; _a=_cv2.resize(_a,(frames_np[0].shape[1],frames_np[0].shape[0]),interpolation=_cv2.INTER_LINEAR)
            _inv.append(_a)
        print(f"[VideoDepth] DepthStream OK: {len(_inv)} depths for {len(frames_np)} frames (window=16 overlap=4 buffered, cross-fade ON)")
        if len(_inv)!=len(frames_np):
            print("[VideoDepth] count mismatch - fallback per-frame"); return [estimate_depth(f) for f in frames_np]
        global _VIDEO_LO_HI
        if _VIDEO_LO_HI is not None:
            lo,hi=_VIDEO_LO_HI
            print(f"[VideoDepth] FIXED global lo={lo:.4f} hi={hi:.4f} (reused, no per-chunk scale jump = no shaking)")
        else:
            _all=_np.concatenate([_a.reshape(-1) for _a in _inv]); _all=_np.nan_to_num(_all,nan=0.0,posinf=1e6,neginf=0.0)
            lo,hi=_np.percentile(_all,2),_np.percentile(_all,98)
            _VIDEO_LO_HI=(float(lo),float(hi))
            print(f"[VideoDepth] FIRST chunk sets global lo={lo:.4f} hi={hi:.4f} (whole video reuses this)")
        return [apply_1px_dilation_to_depth(_np.clip((_np.nan_to_num(_a,nan=0.0,posinf=1e6,neginf=0.0)-lo)/max(1e-6,hi-lo),0,1).astype(_np.float32)) for _a in _inv]
    except Exception as e:
        import traceback as _tb; print(f"[VideoDepth] DepthStream failed {e}, fallback per-frame\n{_tb.format_exc()[-800:]}")
        return [estimate_depth(f) for f in frames_np]


# ---------- v13.6 VIDEO inpaint (separate from image inpaint) ----------
# Image: LightInpaintV1 (light_inpaint_v1.py) - GMLPBlock 2D only, per-frame, no time axis.
# Video: LightVideoInpaintV1 (light_video_inpaint_v1.py) - GMLP3DBlock WindowGMLP3d, SEQ_LEN=12, sees 12 frames at once.
# Using image inpaint on video = each frame fills holes independently -> hole fill flickers frame-to-frame -> looks like shaking.
# Video inpaint fills 12 frames jointly, hole fill is temporally consistent.
_LIGHT_VIDEO_INPAINT=None; _LIGHT_VIDEO_INPAINT_Tried=False
def _load_light_video_inpaint():
    """Load models/light_video_inpaint.pth if present. If missing, return None and caller falls back to per-frame + warning."""
    global _LIGHT_VIDEO_INPAINT, _LIGHT_VIDEO_INPAINT_Tried
    if _LIGHT_VIDEO_INPAINT_Tried: return _LIGHT_VIDEO_INPAINT
    _LIGHT_VIDEO_INPAINT_Tried=True
    try:
        import pathlib as _pl
        _cands=[_pl.Path(__file__).resolve().parent/"models"/"light_video_inpaint.pth", _pl.Path(__file__).resolve().parent/"models"/"light_video_inpaint_v1.pth", _pl.Path(__file__).resolve().parent/"models"/"light_video_inpaint_v1_small.pth"]
        _ckpt=None
        for _c in _cands:
            if _c.exists(): _ckpt=_c; break
        if _ckpt is None:
            print("[VideoInpaint] light_video_inpaint.pth NOT FOUND in models/ - video falls back to per-frame LightInpaint (will flicker). Put the video weight in models/ to get true GMLP3D video inpaint.")
            return None
        # Try iw3/light_video_inpaint_v1.py if present, else fallback to generic
        try:
            from iw3.light_video_inpaint_v1 import LightVideoInpaintV1 as _VReal
            _net=_VReal()
        except Exception as _e:
            print(f"[VideoInpaint] iw3/light_video_inpaint_v1.py not found ({_e}) - copy light_video_inpaint_v1.py into iw3/ to enable")
            return None
        import torch as _tv
        _sd=_tv.load(str(_ckpt), map_location="cpu", weights_only=True)
        _net.load_state_dict(_sd, strict=False)
        _dev="cuda" if _tv.cuda.is_available() else "cpu"
        _net=_net.to(_dev).eval()
        print(f"[VideoInpaint] LOADED {_ckpt.name} on {_dev} (SEQ_LEN=12, GMLP3D temporal)")
        _LIGHT_VIDEO_INPAINT=_net
        return _net
    except Exception as _e:
        print(f"[VideoInpaint] load failed {_e}")
        return None

def _video_inpaint_batch(warped_list, mask_list, is_left=False):
    """Batch of 12 warped frames + masks -> LightVideoInpaintV1.infer (B=12). Returns list of filled np arrays."""
    _net=_load_light_video_inpaint()
    if _net is None: return None
    try:
        import torch as _tv, numpy as _npv
        _dev=next(_net.parameters()).device
        _B=len(warped_list)
        _x=_tv.from_numpy(_npv.stack([_npv.ascontiguousarray(w,dtype=_npv.float32)/255.0 for w in warped_list])).permute(0,3,1,2).to(_dev)
        _m=_tv.from_numpy(_npv.stack([_npv.ascontiguousarray(m,dtype=_npv.float32) for m in mask_list])).unsqueeze(1).to(_dev)
        with _tv.inference_mode(), _tv.autocast(device_type="cuda", enabled=_dev.type=="cuda"):
            _out=_net.infer(_x, _m, closing=False, inner_dilation=0, outer_dilation=0, base_width=warped_list[0].shape[1])
        _out=_out.detach().cpu().numpy()
        return [(_out[i].transpose(1,2,0)*255.0).clip(0,255).astype(_npv.uint8) for i in range(_B)]
    except Exception as _e:
        print(f"[VideoInpaint] batch failed {_e} -> fallback per-frame")
        return None

def _encode_mp4_x265(frames_rgb, fps, out_path, src_video_path=None):
    import subprocess as _sp
    _ffmpeg=_find_ffmpeg()
    if _ffmpeg is None: raise RuntimeError("ffmpeg not found. Put ffmpeg.exe in ./models/ffmpeg/ (bundled) or install ffmpeg in PATH.")
    print(f"[ffmpeg] using {_ffmpeg} (bundled models/ffmpeg/ if present, else PATH)")
    if not frames_rgb: raise RuntimeError("No frames to encode")
    _h,_w=frames_rgb[0].shape[:2]
    if _h%2==1: _h-=1
    if _w%2==1: _w-=1
    print(f"[x265] {len(frames_rgb)} frames {_w}x{_h} @ {fps:.2f}fps -> {out_path} libx265 crf{VIDEO_CRF} {VIDEO_PIX_FMT}")
    def _run(with_audio):
        # v11.2: with_audio=True -> map ONLY first audio track: -map 0:a:0 (not 0:a, not 0:a:?)
        # That is the rule: multi-track video -> keep track 0 only, drop the rest. No re-encode, -c:a copy.
        # with_audio=False -> video-only, works for silent videos, never errors on missing audio.
        _cmd=[_ffmpeg,"-y"]
        if with_audio and src_video_path: _cmd+=["-i",str(src_video_path)]
        _cmd+=["-f","rawvideo","-pix_fmt","rgb24","-s",f"{_w}x{_h}","-r",f"{fps:.3f}","-i","-",
               "-map","1:v:0" if (with_audio and src_video_path) else "0:v:0",
               "-c:v",VIDEO_CODEC,"-crf",str(VIDEO_CRF),"-pix_fmt",VIDEO_PIX_FMT,"-preset","medium","-x265-params","log-level=error:psy-rd=1.0:aq-mode=3"]
        if with_audio and src_video_path: _cmd+=["-map","0:a:0","-c:a","copy","-shortest"]
        _cmd+=["-movflags","+faststart",str(out_path)]
        _p=_sp.Popen(_cmd, stdin=_sp.PIPE, stdout=_sp.PIPE, stderr=_sp.PIPE)
        try:
            for _fr in frames_rgb: _p.stdin.write(_fr[:_h,:_w].astype("uint8").tobytes())
            _p.stdin.close(); _o,_e=_p.communicate(timeout=3600)
            if _p.returncode!=0: raise RuntimeError(_e.decode(errors="ignore")[-1500:])
        except Exception:
            try: _p.kill()
            except Exception: pass
            raise
    # v11.2: decide audio by ffprobe BEFORE encoding, not by trial-and-error.
    # has_audio=True -> copy first track only. False -> video-only. None (no ffprobe) -> try copy, fallback video-only.
    _has=_has_audio(src_video_path) if src_video_path else False
    if _has is False:
        print("[x265] no audio in source -> video-only")
        _run(with_audio=False)
    elif _has is True:
        print("[x265] source has audio -> copy ONLY first audio track (0:a:0), drop others")
        _run(with_audio=True)
    else:
        try: _run(with_audio=True)
        except Exception as _e:
            if src_video_path and ("audio" in str(_e).lower() or "Stream map" in str(_e)): print(f"[x265] audio copy failed, retry video-only"); _run(with_audio=False)
            else: raise
    print(f"[x265] done {out_path}")

# ---------- UI ----------
# --- v5.4 Auto CUDA torch in ISOLATED venv (never touches system Python) ---
# Sharing-safe: system Python stays +cpu. GPU torch goes into ./.venv-gpu/ only.
# Flow: start with system python -> detect NVIDIA GPU + cpu torch -> ask -> create .venv-gpu
# -> pip install torch (cuXXX) INTO venv -> relaunch self with .venv-gpu python -> GPU used.
# If .venv-gpu already has cuda torch, relaunch into it automatically (no ask).
def ensure_cuda_torch_for_sharing(parent=None):
    try:
        import torch as _t, subprocess, sys, re, shutil, os
        from pathlib import Path as _Path
        _app_dir = APP_DIR
        _venv = _app_dir / ".venv-gpu"
        _venv_py = _venv / ("Scripts/python.exe" if os.name=="nt" else "bin/python")
        print(f"[AutoCUDA] torch={_t.__version__} cuda_available={_t.cuda.is_available()} exe={sys.executable}")
        if _t.cuda.is_available():
            print(f"[AutoCUDA] GPU already usable: {_t.cuda.get_device_name(0)} - skip"); return "cuda"
        # v6.0 FIX: already in .venv-gpu but torch is +cpu -> venv was built wrong (old bug).
        # Don't stay on CPU forever. Reinstall CUDA torch INTO THE SAME venv, then restart.
        if ".venv-gpu" in sys.executable:
            if "+cpu" in _t.__version__:
                print(f"[AutoCUDA] In .venv-gpu but torch={_t.__version__} is CPU-only - reinstalling CUDA torch into same venv...")
                # v7.6: NO popup, NO ask - auto-fix. User has RTX GPU, always wants GPU.
                # Detect cuXXX from nvidia-smi again
                _cuda_ver2="12.4"
                try:
                    _o2=subprocess.run(["nvidia-smi"], capture_output=True, text=True, timeout=10).stdout
                    _m2=re.search(r"CUDA Version:\s*(\d+)\.(\d+)", _o2)
                    if _m2: _cuda_ver2=f"{_m2.group(1)}.{_m2.group(2)}"
                except Exception: pass
                _map2={"12.8":"cu128","12.6":"cu126","12.4":"cu124","12.1":"cu121","11.8":"cu118"}
                _cu2=_map2.get(_cuda_ver2,"cu124")
                print(f"[AutoCUDA] Reinstalling torch {_cu2} into .venv-gpu...")
                subprocess.run([sys.executable,"-m","pip","uninstall","torch","torchvision","-y"], timeout=600)
                # NOTE: single --index-url, NO --extra-index-url, else pip may pick +cpu from PyPI
                _r2=subprocess.run([sys.executable,"-m","pip","install","torch","torchvision","--index-url",f"https://download.pytorch.org/whl/{_cu2}"], timeout=5400)
                if _r2.returncode==0:
                    print("[AutoCUDA] Reinstall OK - restarting into .venv-gpu...")
                    # v7.6: no popup, auto-restart
                    subprocess.Popen([sys.executable, str(APP_DIR / Path(__file__).name)]); os._exit(0)
                print(f"[AutoCUDA] Reinstall failed {_r2.returncode} - stay on CPU"); return "cpu"
            print("[AutoCUDA] Already in .venv-gpu but still no CUDA - stay on CPU"); return "cpu"
        # If venv-gpu exists and has cuda torch, relaunch into it silently
        if _venv_py.exists():
            try:
                _chk = subprocess.run([str(_venv_py),"-c","import torch; print(torch.cuda.is_available())"], capture_output=True, text=True, timeout=30)
                if "True" in _chk.stdout:
                    print("[AutoCUDA] .venv-gpu already has CUDA torch - relaunching into venv...")
                    # v7.6: no popup, auto-restart into .venv-gpu
                    subprocess.Popen([str(_venv_py), str(APP_DIR / Path(__file__).name)]); os._exit(0)
            except SystemExit: raise
            except Exception as e: print(f"[AutoCUDA] venv check failed {e}")
        if shutil.which("nvidia-smi") is None:
            print("[AutoCUDA] nvidia-smi not found - no NVIDIA GPU, stay on CPU"); return "cpu"
        try:
            _out = subprocess.run(["nvidia-smi","--query-gpu=name","--format=csv,noheader"], capture_output=True, text=True, timeout=10)
            _gpu = _out.stdout.strip().splitlines()[0] if _out.stdout.strip() else "NVIDIA GPU"
            print(f"[AutoCUDA] Found NVIDIA GPU: {_gpu} but system torch is CPU-only")
        except Exception as e:
            print(f"[AutoCUDA] nvidia-smi check failed {e} - stay on CPU"); return "cpu"
        _cuda_ver="12.4"
        try:
            _o2=subprocess.run(["nvidia-smi"], capture_output=True, text=True, timeout=10).stdout
            _m=re.search(r"CUDA Version:\s*(\d+)\.(\d+)", _o2)
            if _m: _cuda_ver=f"{_m.group(1)}.{_m.group(2)}"
        except Exception: pass
        _map={"12.8":"cu128","12.6":"cu126","12.4":"cu124","12.1":"cu121","11.8":"cu118"}
        _cu=_map.get(_cuda_ver,"cu124"); print(f"[AutoCUDA] CUDA Version={_cuda_ver} -> venv torch {_cu}")
        # v7.6: NO popup, NO ask - auto-create .venv-gpu. User already wants GPU, asking every time is the bug.
        _ok=True
        # v7.6: no popup, log only - install runs in console
        print("[AutoCUDA] Creating .venv-gpu (isolated, system untouched)...")
        _r0=subprocess.run([sys.executable,"-m","venv",str(_venv)], timeout=600)
        if _r0.returncode!=0 or not _venv_py.exists():
            print("[AutoCUDA] venv create failed - stay on CPU"); return "cpu"
        # Upgrade pip in venv, then install deps into venv only
        subprocess.run([str(_venv_py),"-m","pip","install","--upgrade","pip"], timeout=600)
        print(f"[AutoCUDA] pip install torch torchvision --index-url .../whl/{_cu} INTO .venv-gpu only...")
        # v6.0: install torch FIRST from CUDA index only, then other deps from PyPI - else pip may pick +cpu torch from PyPI
        _rt=subprocess.run([str(_venv_py),"-m","pip","install","torch","torchvision","--index-url",f"https://download.pytorch.org/whl/{_cu}"], timeout=5400)
        # v6.2: torch 2.5GB slow network may hit timeout even at 90min - if venv already has cuda torch, don't abort
        if _rt.returncode!=0:
            try:
                _chk=subprocess.run([str(_venv_py),"-c","import torch; print(torch.__version__, torch.cuda.is_available())"], capture_output=True, text=True, timeout=60)
                print(f"[AutoCUDA] torch install rc={_rt.returncode} but venv check: {_chk.stdout.strip()} err={_chk.stderr.strip()[:200]}")
                if "+cu" in _chk.stdout and "True" in _chk.stdout:
                    print("[AutoCUDA] venv already has CUDA torch despite pip rc - continuing to relaunch")
                    _rt.returncode=0
            except Exception as _e: print("[AutoCUDA] venv torch check failed:",_e)
        _r=subprocess.run([str(_venv_py),"-m","pip","install","pillow","numpy","opencv-python","timm","huggingface_hub","av","pillow_heif","tkinterdnd2"], timeout=5400)
        _r.returncode=_rt.returncode if _rt.returncode!=0 else _r.returncode
        if _r.returncode!=0:
            print(f"[AutoCUDA] venv install failed code={_r.returncode} - stay on CPU"); return "cpu"
        print("[AutoCUDA] venv install OK - relaunching with .venv-gpu python...")
        # v7.6: no popup, auto-restart
        subprocess.Popen([str(_venv_py), str(APP_DIR / Path(__file__).name)]); os._exit(0)
    except SystemExit: raise
    except Exception as e:
        print(f"[AutoCUDA] check failed {e} - stay on CPU"); return "cpu"

class App(_BaseTk):
    def __init__(self):
        super().__init__(); self.lang_code="en"; self.t=I18N["en"]
        self.image_list=[]; self.current_idx=0; self.img_path=None; self.img_pil=None; self.preview_img=None; self.preview_pil=None
        self._cached_depth=None; self._cached_depth_key=None
        self.out_dir=str(Path.home()/"Desktop"/"3D_SBS_Output"); Path(self.out_dir).mkdir(parents=True,exist_ok=True)
        import queue as _q_init
        self._progress_queue=_q_init.Queue(); self._converting=False
        # v12.4: startup cleanup again for the real output folder (in case __main__ ran before it existed)
        try:
            import shutil as _sh3
            for _d in Path(self.out_dir).glob(".sbs_tmp_*"):
                try:
                    if _d.is_dir(): _sh3.rmtree(_d, ignore_errors=True); print(f"[Startup cleanup] removed stale temp folder: {_d}")
                except Exception: pass
            for _f in Path(self.out_dir).glob(".*.video_only.mp4"):
                try:
                    if _f.is_file(): _f.unlink(missing_ok=True); print(f"[Startup cleanup] removed stale temp file: {_f}")
                except Exception: pass
        except Exception: pass
        self.geometry("1040x800"); self.minsize(920,660)
        # v6.3: GUI icon - relative path ./models/Easy3D.ico, missing file = skip, never crash
        try:
            if ICON_PATH.exists():
                self.iconbitmap(str(ICON_PATH))
                print(f"[Icon] {ICON_PATH} (relative: models/Easy3D.ico)")
            else:
                print(f"[Icon] not found, skipped: models/Easy3D.ico (put Easy3D.ico in ./models/)")
        except Exception as e: print(f"[Icon] skipped: {e}")
        self.build(); self.after(300, lambda: self._refresh_preview_canvas())
        # v9.8: NO after(800) CUDA check here. CUDA relaunch now happens BEFORE the window is created
        # (in __main__), so the window opens exactly once. Old code opened the window, then closed
        # it 800ms later to relaunch into .venv-gpu = the flicker the user saw.
        # v5.8 self-heal drag-drop: if tkinterdnd2 missing (old .venv-gpu), install it into current env and restart
        if not HAS_DND:
            self.after(1000, self._fix_missing_dnd)
    def build(self):
        self.title(self.t["title"]+"  "+__VERSION__)
        top=tk.Frame(self,padx=16,pady=12); top.pack(fill="x")
        tk.Label(top,text="👓 Mini 2D to 3D SBS Generator  "+__VERSION__,font=("Arial",18,"bold")).pack(side="left")
        tk.Label(top,text=self.t["lang"]).pack(side="right",padx=6)
        self.lang_var=tk.StringVar(value="English"); cb=ttk.Combobox(top,textvariable=self.lang_var,values=list(LANGS.keys()),state="readonly",width=12); cb.pack(side="right"); cb.bind("<<ComboboxSelected>>",self.on_lang)
        # v9.8: Donate / Facebook / About LEFT of language. pack side="right" in reverse order:
        # About first, then Facebook, then Donate -> on screen: Donate | Facebook | About | Language.
        def _open_donate():
            import webbrowser as _wb
            _wb.open("https://www.paypal.com/donate/?business=tonyline007@gmail.com&amount=1&currency_code=EUR")
        def _open_facebook():
            import webbrowser as _wb
            _wb.open("https://www.facebook.com/100000242772138")
        def _show_about():
            _ab=tk.Toplevel(self); _ab.title(self.t["about_label"]); _ab.geometry("420x280"); _ab.resizable(False,False)
            try:
                if ICON_PATH.exists(): _ab.iconbitmap(str(ICON_PATH))
            except Exception: pass
            tk.Label(_ab,text="Mini 2D to 3D SBS Generator",font=("Arial",14,"bold")).pack(pady=(16,2))
            tk.Label(_ab,text=__VERSION__,font=("Arial",11)).pack()
            tk.Label(_ab,text="Author: Tony Lin",font=("Arial",11)).pack(pady=(10,2))
            # v9.9: NO Depth/Inpaint line in About - models may change later, do not hardcode them here.
            tk.Label(_ab,text="GitHub:",font=("Arial",11,"bold")).pack(pady=(12,0))
            _gh=tk.Label(_ab,text="https://github.com/KolaKater",font=("Arial",11),fg="#2563EB",cursor="hand2")
            _gh.pack(); _gh.bind("<Button-1>",lambda e: __import__("webbrowser").open("https://github.com/KolaKater"))
            tk.Button(_ab,text=self.t["donate_label"]+" (1 EUR via PayPal)",command=_open_donate).pack(pady=(14,4))
            tk.Button(_ab,text=self.t["facebook_label"],command=_open_facebook).pack()
        tk.Button(top,text=self.t["about_label"],command=_show_about,width=8).pack(side="right",padx=2)
        tk.Button(top,text=self.t["facebook_label"],command=_open_facebook,width=9).pack(side="right",padx=2)
        tk.Button(top,text=self.t["donate_label"],command=_open_donate,width=8,bg="#FEF3C7").pack(side="right",padx=2)
        self.drop=tk.Label(self,text=self.t["drag"]+("\n(Drag enabled)" if HAS_DND else "\n(pip install tkinterdnd2)"),font=("Arial",14),bg="#EEF2FF",relief="solid",bd=2,height=5,cursor="hand2"); self.drop.pack(fill="x",padx=16,pady=6); self.drop.bind("<Button-1>",lambda e:self.pick_image())
        lf=tk.Frame(self,padx=16); lf.pack(fill="x")
        tk.Label(lf,text=self.t["file_list"]).pack(side="left")
        self.list_label=tk.Label(lf,text="0",fg="#2563EB",font=("Arial",10,"bold")); self.list_label.pack(side="left",padx=6)
        # v10.3: Prev / Next / Clear all width=8, same as About button (width=8). v10.1 width=12 was too wide.
        tk.Button(lf,text=self.t["prev_btn"],command=self.prev_image,width=8).pack(side="left",padx=4)
        tk.Button(lf,text=self.t["next_btn"],command=self.next_image,width=8).pack(side="left",padx=4)
        tk.Button(lf,text=self.t["clear"],command=self.clear,width=8).pack(side="left",padx=4)
        self.file_label=tk.Label(lf,text="",fg="#6B7280",wraplength=560,anchor="w"); self.file_label.pack(side="left",padx=8,fill="x",expand=True)
        tk.Button(lf,text=self.t["select"],command=self.pick_image,width=16).pack(side="right",padx=4)
        # v11.4: Depth Map + Preview are CHECKBOXES like torch.compile, default OFF, mutually exclusive.
        # Left-to-right on screen: [torch.compile] [Depth Map] [Preview] [Select Images]
        # pack side="right" reverses order, so pack order is: Select, Preview, Depth Map, compile.
        self.depth_map_var=tk.BooleanVar(value=False)
        self.sbs_preview_var=tk.BooleanVar(value=False)
        def _on_depth_toggle():
            # If Depth Map checked -> Preview must uncheck. If unchecked -> back to original.
            if self.depth_map_var.get(): self.sbs_preview_var.set(False)
            self._update_preview_mode()
        def _on_preview_toggle():
            # If Preview checked -> Depth Map must uncheck.
            if self.sbs_preview_var.get(): self.depth_map_var.set(False)
            self._update_preview_mode()
        # Preview packed BEFORE Depth Map so it lands to the RIGHT of Depth Map on screen.
        tk.Checkbutton(lf,text=self.t["sbs_preview_label"],variable=self.sbs_preview_var,command=_on_preview_toggle).pack(side="right",padx=4)
        tk.Checkbutton(lf,text=self.t["depth_map_label"],variable=self.depth_map_var,command=_on_depth_toggle).pack(side="right",padx=4)
        self.compile_var=tk.BooleanVar(value=True)
        def _on_compile_toggle():
            global _TORCH_COMPILE_ENABLED
            _TORCH_COMPILE_ENABLED=bool(self.compile_var.get())
            print(f"[torch.compile] {'ON' if _TORCH_COMPILE_ENABLED else 'OFF'} - {'first image after ON will compile 1-3 min, then faster' if _TORCH_COMPILE_ENABLED else 'back to eager'}")
            try: self.status.config(text=("torch.compile ON: first image will be slow (compiling), then faster." if _TORCH_COMPILE_ENABLED else "torch.compile OFF: back to eager."))
            except Exception: pass
        tk.Checkbutton(lf,text=self.t["compile_label"],variable=self.compile_var,command=_on_compile_toggle).pack(side="right",padx=4)
        self.preview_canvas=tk.Canvas(self,bg="#F3F4F6",height=260,highlightthickness=1,highlightbackground="#D1D5DB"); self.preview_canvas.pack(fill="both",expand=True,padx=16,pady=4)
        self.preview_canvas.bind("<Configure>",lambda e: self._refresh_preview_canvas()); self.preview_canvas.bind("<Button-1>",lambda e:self.pick_image())
        self.prev_label=self.preview_canvas
        ctl=tk.Frame(self,padx=16,pady=8); ctl.pack(fill="x")
        self.qmode_var=tk.StringVar(value="depthpro2")  # v3.9: fixed internal, Quality Mode UI removed  # v3.6: DepthPro2 only
        tk.Label(ctl,text=self.t["format_label"],font=("Arial",11,"bold")).grid(row=2,column=0,sticky="w",pady=6)
        self.fmt_var=tk.StringVar(value="parallel"); ff=tk.Frame(ctl); ff.grid(row=2,column=1,columnspan=4,sticky="w")  # v7.1: default Parallel, ff restored
        for val,txt in [("parallel",self.t["parallel"]),("xd",self.t["xd"]),("anaglyph",self.t["anaglyph"]),("par_xd",self.t["par_xd"]),("all",self.t["all"])]: tk.Radiobutton(ff,text=txt,variable=self.fmt_var,value=val).pack(side="left",padx=8)
        # v9.6: 3D Strength slider 0.5x-3.0x. 1.0x = Auto. Total splits half per eye, so 3.0x = 1.5x per eye.
        tk.Label(ctl,text=self.t["strength_label"],font=("Arial",11,"bold")).grid(row=3,column=0,sticky="w",pady=4)
        self.strength_var=tk.DoubleVar(value=1.0)
        self.strength_label=tk.Label(ctl,text="1.0x (Auto)",font=("Arial",11,"bold"),fg="#2563EB")
        self.strength_label.grid(row=3,column=4,sticky="w",padx=6)
        def _on_strength(v):
            try:
                f=float(v); self.strength_label.config(text=f"{f:.1f}x (Auto)" if abs(f-1.0)<0.01 else f"{f:.1f}x")
            except Exception: pass
        self.strength_scale=tk.Scale(ctl,from_=0.5,to=3.0,resolution=0.1,orient="horizontal",variable=self.strength_var,command=_on_strength,length=320,showvalue=False)
        self.strength_scale.grid(row=3,column=1,columnspan=3,sticky="w")  # v14.4: stored to disable when video is selected
        # v10.5 FIX - my v10.4 was wrong. Screenshot proves it: Cancel(9)+Suspend(9) with pack
        # is WIDER than Give Me 3D(18), because two buttons have 2x borders + 2x internal
        # padding + gap. Centering alone cannot fix width mismatch: left edge sticks out left,
        # right edge sticks out right. Correct fix: make both rows fill the SAME column width.
        # _csf and Give Me 3D both sticky="ew" in column 5, and inside _csf the two buttons
        # use grid weight=1 each, so they split the column exactly 50/50. Outer edges align.
        self._cancel_requested=False; self._suspended=False
        self.low_vram_var=tk.BooleanVar(value=False)

        tk.Checkbutton(ctl,text="Low VRAM",variable=self.low_vram_var).grid(row=2,column=5,sticky="ew",padx=6)
        _csf=tk.Frame(ctl); _csf.grid(row=3,column=5,sticky="ew",padx=6)
        _csf.grid_columnconfigure(0,weight=1,uniform="cs"); _csf.grid_columnconfigure(1,weight=1,uniform="cs")
        def _do_cancel():
            self._cancel_requested=True
            try: self.status.config(text="Cancelling...")
            except Exception: pass
        def _do_suspend():
            self._suspended=not self._suspended
            try: self.suspend_btn.config(text=self.t["resume_label"] if self._suspended else self.t["suspend_label"])
            except Exception: pass
        # v10.5: NO fixed width=9, NO pack. grid + sticky ew lets them stretch to exactly half
        # of Give Me 3D's column each. padx 0/2 gives a 2px gap in the middle, outer edges flush.
        self.cancel_btn=tk.Button(_csf,text=self.t["cancel_label"],command=_do_cancel); self.cancel_btn.grid(row=0,column=0,sticky="ew",padx=(0,2))
        self.suspend_btn=tk.Button(_csf,text=self.t["suspend_label"],command=_do_suspend); self.suspend_btn.grid(row=0,column=1,sticky="ew",padx=(2,0))
        tk.Label(ctl,text=self.t["output_dir"]).grid(row=4,column=0,sticky="w",pady=4)
        self.out_entry=tk.Entry(ctl,width=50); self.out_entry.insert(0,self.out_dir); self.out_entry.grid(row=4,column=1,columnspan=2,sticky="we")
        tk.Button(ctl,text=self.t["browse"],command=self.pick_out).grid(row=4,column=3,padx=6)
        self.auto_open_var=tk.BooleanVar(value=False)  # v3.4: Auto-open removed from UI, never auto-opens
        tk.Button(ctl,text=self.t["open_folder"],command=self.open_out_folder).grid(row=4,column=4,sticky="w",padx=6)  # v5.7: Open next to Browse
        ctl.columnconfigure(5, weight=1)  # v5.9: push Give Me 3D to far right
        # v10.3: Give Me 3D width 11 -> 18 = Cancel(9) + Suspend(9) above it. v10.1 -30% was too narrow.
        # Cancel and Suspend are width=9 each, so 9+9=18 aligns Give Me 3D exactly with their sum.
        self.go_btn=tk.Button(ctl,text=self.t["convert"],command=self.convert,bg="#2563EB",fg="white",font=("Arial",13,"bold"),width=18); self.go_btn.grid(row=4,column=5,sticky="ew",padx=6)  # v10.5: sticky ew so column width = Give Me 3D width, _csf above shares it
        # v5.7: Give Me 3D moved up to row 4, bottom button row removed
        self.status=tk.Label(self,text=self.t["about"]+"  |  "+__VERSION__,fg="#6B7280",wraplength=980,justify="left"); self.status.pack(fill="x",padx=16,pady=4)
        # v5.2 progress bar
        import tkinter.ttk as _ttk
        _pf=tk.Frame(self); _pf.pack(fill="x",padx=16,pady=(0,4))
        # v13.1: dots only WHILE converting. Idle = empty. Converting = Running. .. Running......
        self.dots_label=tk.Label(_pf,text="",width=14,fg="#2563EB",font=("Arial",11,"bold")); self.dots_label.pack(side="left",padx=(0,4))
        self._dots_count=0
        self.progress=_ttk.Progressbar(_pf,orient="horizontal",mode="determinate",maximum=100,length=700); self.progress.pack(side="left",fill="x",expand=True)
        self.progress_label=tk.Label(_pf,text="0%",width=6); self.progress_label.pack(side="left",padx=6)
        def _set_progress(pct,msg=None):
            # v13.7 MONOTONIC: progress never goes backwards. Old code called _set_progress(10,"depth chunk") every chunk + depth_cb from 0 + mode restart -> bar jumped 50% -> 10% -> 50%.
            # Now: keep _progress_max, clamp pct up to it. Only pct==0 (convert() start) resets.
            try:
                import threading as _th2
                pct=max(0,min(100,int(pct)))
                if pct==0:
                    try: self._progress_max=0
                    except Exception: pass
                else:
                    try:
                        _pm=getattr(self,"_progress_max",0)
                        if pct<_pm: pct=_pm
                        else: self._progress_max=pct
                    except Exception: pass
                if _th2.current_thread() is _th2.main_thread():
                    self.progress["value"]=pct; self.progress_label.config(text=f"{pct}%")
                    self._dots_count = (getattr(self, "_dots_count", 0) + 1) % 6
                    self.dots_label.config(text="Running" + "." * (self._dots_count + 1))
                    if msg: self.status.config(text=msg)
                    try: self.update_idletasks()
                    except Exception: pass
                else:
                    try: self._progress_queue.put_nowait((pct,msg))
                    except Exception: pass
            except Exception: pass
        self._set_progress=_set_progress
        self._setup_drag_and_drop()
    def _fix_missing_dnd(self):
        # v5.8: old .venv-gpu was created without tkinterdnd2 -> drag disabled. Fix it once.
        try:
            import subprocess, sys, os
            from pathlib import Path as _P
            print("[DragDrop] tkinterdnd2 missing, installing into current env...")
            r=subprocess.run([sys.executable,"-m","pip","install","tkinterdnd2"], timeout=300)
            if r.returncode==0:
                import tkinter.messagebox as _mb; _mb.showinfo("Drag-drop fixed","tkinterdnd2 installed.\nRestarting app to enable drag-drop...")
                subprocess.Popen([sys.executable, str(APP_DIR / Path(__file__).name)]); os._exit(0)
            else:
                print("[DragDrop] install failed, drag stays disabled, use Select Images button")
        except Exception as e: print(f"[DragDrop] fix failed {e}")
    def open_out_folder(self):
        p=self.out_entry.get()
        try:
            if sys.platform=="win32": os.startfile(p)
            elif sys.platform=="darwin": os.system(f'open "{p}"')
            else: os.system(f'xdg-open "{p}"')
        except Exception as e: messagebox.showerror("Error",str(e))
    def on_lang(self,e=None):
        saved_list=list(self.image_list); saved_idx=self.current_idx; saved_path=self.img_path
        self.lang_code=LANGS[self.lang_var.get()]; self.t=I18N[self.lang_code]
        for w in self.winfo_children(): w.destroy()
        self.build(); self.image_list=saved_list; self.current_idx=saved_idx
        if saved_path:
            try: self.img_path=saved_path; self.img_pil=Image.open(saved_path).convert("RGB"); self.show_preview()
            except Exception: pass
        self._update_list_label(); 
    def _setup_drag_and_drop(self):
        if not HAS_DND: return
        widgets=[]
        for name in ("drop","preview_canvas","prev_label"):
            w=getattr(self,name,None)
            if w is None: continue
            try:
                if not w.winfo_exists(): continue
            except Exception: continue
            if w not in widgets: widgets.append(w)
        try:
            if self.winfo_exists(): widgets.insert(0,self)
        except Exception: pass
        for widget in widgets:
            try:
                widget.drop_target_register(DND_FILES); widget.dnd_bind("<<Drop>>",self.on_drop)
                if widget is getattr(self,"drop",None):
                    widget.dnd_bind("<<DragEnter>>",lambda e: self.drop.config(bg="#BFDBFE")); widget.dnd_bind("<<DragLeave>>",lambda e: self.drop.config(bg="#EEF2FF"))
            except Exception as e: print("dnd skip",e)
    def _filter_image_files(self, paths):
        out=[]; ignored=[]
        for p in paths:
            pp=Path(p)
            if pp.is_dir():
                for q in sorted(pp.rglob("*")):
                    if q.is_file() and q.suffix.lower() in (IMG_EXTS|VIDEO_EXTS): out.append(str(q))
                    elif q.is_file(): ignored.append(str(q))
            elif pp.is_file():
                if pp.suffix.lower() in (IMG_EXTS|VIDEO_EXTS): out.append(str(pp))
                else: ignored.append(str(pp))
            else: ignored.append(str(pp))
        seen=set(); uniq=[]
        for x in out:
            if x not in seen: seen.add(x); uniq.append(x)
        return uniq,ignored
    def on_drop(self, e):
        import re as _re
        raw=getattr(e,"data","") or ""
        files=_re.findall(r"\{([^}]+)\}",raw) or [raw.strip().strip("{}")]
        if len(files)==1 and " " in files[0]:
            cand=files[0].split()
            if all(Path(c).exists() for c in cand): files=cand
        imgs,ignored=self._filter_image_files(files)
        if not imgs:
            messagebox.showwarning("Drop",f"No media found, ignored {len(ignored)} non-image(s). Supported: {', '.join(sorted(IMG_EXTS))}"); return
        self.add_images(imgs, ignored_count=len(ignored))
        try: self.drop.config(bg="#EEF2FF")
        except Exception: pass
    def add_images(self, paths, ignored_count=0):
        added=0
        for p in paths:
            if p not in self.image_list: self.image_list.append(p); added+=1
        if added: self.current_idx=len(self.image_list)-added; self._load_current()
        self._update_list_label()
        msg=f"Added {added}, total {len(self.image_list)}"
        if ignored_count: msg+=f" | {self.t['ignored']} {ignored_count}"
        self.status.config(text=msg)
        try: self._lock_strength_for_video()
        except Exception: pass
    def _update_list_label(self):
        try:
            self.list_label.config(text=f"{len(self.image_list)} | {self.current_idx+1}/{max(1,len(self.image_list))}" if self.image_list else "0")
            self.file_label.config(text=Path(self.image_list[self.current_idx]).name if self.image_list else "")
        except Exception: pass
    def _load_current(self):
        if not self.image_list: return
        self.img_path=self.image_list[self.current_idx]; self._cached_depth_key=None
        try:
            if Path(self.img_path).suffix.lower() in VIDEO_EXTS:
                import cv2 as _cv2
                # v11.3: preview first frame also via ffmpeg q:v 2 (= JPG 95), not cv2 default
                _fr=None; _fps=0; _n=0
                try:
                    _ff=_extract_video_frames_ffmpeg(self.img_path); _frames0,_fps=_ff; _fr=_frames0[0] if _frames0 else None; _n=len(_frames0)
                except Exception: pass
                if _fr is None:
                    _cap=_cv2.VideoCapture(str(self.img_path)); _ok,_fr2=_cap.read()
                    _fps=_cap.get(_cv2.CAP_PROP_FPS) or 0; _n=int(_cap.get(_cv2.CAP_PROP_FRAME_COUNT) or 0); _cap.release()
                    if not _ok: raise RuntimeError("Cannot read video first frame")
                    _fr=_cv2.cvtColor(_fr2,_cv2.COLOR_BGR2RGB)
                self.img_pil=Image.fromarray(_fr); self._update_preview_mode()
                self.status.config(text=f"{self.img_path} • VIDEO {self.img_pil.size[0]}x{self.img_pil.size[1]} fps={_fps:.1f} frames={_n}")
            else:
                self.img_pil=Image.open(self.img_path).convert("RGB"); self._update_preview_mode(); self.status.config(text=f"{self.img_path} • {self.img_pil.size[0]}x{self.img_pil.size[1]}")
        except Exception as ex: messagebox.showerror("Error",str(ex))
        self._update_list_label()
    def prev_image(self):
        if not self.image_list: return
        self.current_idx=(self.current_idx-1)%len(self.image_list); self._load_current()
    def next_image(self):
        if not self.image_list: return
        self.current_idx=(self.current_idx+1)%len(self.image_list); self._load_current()
    def pick_image(self):
        ps=filedialog.askopenfilenames(filetypes=[("Images + Videos","*.jpg *.jpeg *.png *.webp *.bmp *.tiff *.tif *.gif *.avif *.mp4 *.mov *.mkv *.avi *.webm *.m4v"),("Images","*.jpg *.jpeg *.png *.webp *.bmp *.tiff *.tif *.gif *.avif"),("Videos","*.mp4 *.mov *.mkv *.avi *.webm *.m4v"),("All","*.*")])
        if ps:
            imgs,ignored=self._filter_image_files(list(ps)); self.add_images(imgs, ignored_count=len(ignored)); self._lock_strength_for_video()
    def load_image(self,p):
        imgs,_=self._filter_image_files([p])
        if imgs: self.add_images(imgs); self._lock_strength_for_video()
    def show_preview(self):
        if not self.img_pil: return
        self.preview_pil=self.img_pil.copy(); self._refresh_preview_canvas()
    def _refresh_preview_canvas(self):
        # v10.0: initial background = models/preview_placeholder.png. If no real preview yet,
        # show the placeholder. If the file is missing, draw text on canvas as fallback.
        try:
            cw=max(100,self.preview_canvas.winfo_width()); ch=max(80,self.preview_canvas.winfo_height())
            if cw<=10 or ch<=10: return
            img=getattr(self,"preview_pil",None)
            if img is None:
                _ph=APP_DIR/"models"/"preview_placeholder.png"
                if _ph.exists():
                    try: img=Image.open(_ph).convert("RGB")
                    except Exception: img=None
                if img is None:
                    self.preview_canvas.delete("all")
                    self.preview_canvas.create_text(cw//2,ch//2-10,text="MINI 2D TO 3D  -  SBS PREVIEW",font=("Arial",14,"bold"),fill="#C7D2FE")
                    self.preview_canvas.create_text(cw//2,ch//2+16,text="Drop a 2D image here to preview",font=("Arial",11),fill="#94A3B8")
                    return
            scale=min((cw-16)/img.width,(ch-16)/img.height); nw,nh=max(1,int(img.width*scale)),max(1,int(img.height*scale))
            thumb=img.resize((nw,nh),Image.LANCZOS); self.preview_img=ImageTk.PhotoImage(thumb); self.preview_canvas.delete("all"); self.preview_canvas.create_image(cw//2,ch//2,image=self.preview_img,anchor="center")
        except Exception as e: print("preview fail",e)
    def _on_depth_change(self, val=None):
        try: v=int(float(val)) if val is not None else self.depth_var.get()
        except Exception: v=self.depth_var.get()
        try:
            if hasattr(self,"depth_label"): self.depth_label.config(text=f"{v} px")
        except Exception: pass
        try:
            if hasattr(self,"_depth_after"): self.after_cancel(self._depth_after)
        except Exception: pass
        self._depth_after=self.after(200, self._update_preview_mode)
    def _update_preview_mode(self):
        """v11.4: single dispatch for the preview canvas.
        Depth Map ON -> depth map. Preview ON -> SBS (left/right format, current Format choice).
        Both OFF -> original image / video first frame. Depth + Preview can never both be ON."""
        if not getattr(self,"img_pil",None): return
        try:
            if getattr(self,"depth_map_var",None) is not None and self.depth_map_var.get():
                self.show_depth_map(); return
            if getattr(self,"sbs_preview_var",None) is not None and self.sbs_preview_var.get():
                self._preview_sbs_live(); return
            # Both OFF: back to original
            self.show_preview()
        except Exception as e: print("preview mode fail",e)
    def show_depth_map(self):
        # v11.4: now called by the Depth Map checkbox, not a button. Same depth, same display.
        if not getattr(self,"img_pil",None): return
        try:
            d=estimate_depth(np.array(self.img_pil), mode=self.qmode_var.get())
            dm=Image.fromarray((np.clip(d,0,1)*255).astype(np.uint8)).convert("RGB")
            dm.thumbnail((480,480)); self.preview_pil=dm; self._refresh_preview_canvas()
            self.status.config(text=f"Depth map ({self.qmode_var.get()}): white=near, black=far.")
        except Exception as e: messagebox.showerror("Depth - REAL REASON", str(e) + "\n\nConsole also has [DepthPro2] logs.")
    def _preview_sbs_live(self):
        # v11.4: Preview checkbox -> SBS preview in the CURRENT Format (parallel/xd/anaglyph).
        # Format=All -> Parallel (can't show 3 at once). Respects 3D Strength slider.
        if not getattr(self,"img_pil",None): return
        try:
            key=(self.img_path, self.qmode_var.get())
            if getattr(self,"_cached_depth_key",None)!=key:
                self._cached_depth=estimate_depth(np.array(self.img_pil), mode=self.qmode_var.get()); self._cached_depth_key=key
            small=self.img_pil.copy(); small.thumbnail((480,480))
            d=np.array(Image.fromarray((self._cached_depth*255).astype(np.uint8)).resize(small.size, Image.BILINEAR)).astype(np.float32)/255.0
            try: _sf=float(self.strength_var.get())
            except Exception: _sf=1.0
            _pv=None if abs(_sf-1.0)<0.001 else float(auto_disparity(small, d)*_sf)
            _fmt=getattr(self,"fmt_var",None).get() if getattr(self,"fmt_var",None) is not None else "parallel"
            _mode=_fmt if _fmt in ("parallel","xd","anaglyph") else "parallel"  # par_xd/all -> Parallel preview
            self.preview_pil=make_sbs(small, d, _pv, _mode, strength_factor=_sf); self._refresh_preview_canvas()
        except Exception as e: print("live preview fail",e)
    def pick_out(self):
        d=filedialog.askdirectory(initialdir=self.out_entry.get())
        if d: self.out_entry.delete(0,"end"); self.out_entry.insert(0,d)
    def clear(self):
        self.image_list=[]; self.current_idx=0; self.img_path=None; self.img_pil=None; self.preview_pil=None; self._cached_depth_key=None
        try: self.preview_canvas.delete("all")
        except Exception: pass
        self._update_list_label()
    def _poll_cancel_suspend(self):
        # v9.3: polled inside convert loop. Suspend freezes the loop (UI stays alive via update()).
        # Cancel aborts the batch, already-saved files are kept.
        try:
            while getattr(self,"_suspended",False) and not getattr(self,"_cancel_requested",False):
                try: self.update()
                except Exception: break
                import time as _time; _time.sleep(0.1)
        except Exception: pass
        return bool(getattr(self,"_cancel_requested",False))

    def _lock_strength_for_video(self):
        # v14.4 VIDEO = AUTO ONLY: if any selected file is a video, force slider to 1.0x and disable it.
        # Images only -> slider enabled again.
        try:
            _files = getattr(self, "image_list", []) or getattr(self, "_files", []) or getattr(self, "files", []) or []
            _has_vid = any(str(getattr(f, "name", f)).lower().endswith(tuple(VIDEO_EXTS)) or Path(str(f)).suffix.lower() in VIDEO_EXTS for f in _files)
            # Also check the single-image path used by preview
            if getattr(self, "img_path", None) and Path(str(self.img_path)).suffix.lower() in VIDEO_EXTS: _has_vid = True
            if _has_vid:
                self.strength_var.set(1.0)
                try: self.strength_label.config(text="1.0x (Auto) - Video: Auto only")
                except Exception: pass
                try: self.strength_scale.config(state="disabled")
                except Exception: pass
            else:
                try: self.strength_scale.config(state="normal")
                except Exception: pass
                try: self.strength_label.config(text="1.0x (Auto)")
                except Exception: pass
        except Exception: pass
    def _convert_video(self, video_path, outdir, targets, strength_factor, idx, total):
    # v14.4 VIDEO = AUTO ONLY. Tested: any non-Auto strength makes video look very bad
    # (edges tear, holes grow/shrink frame-to-frame, flicker). Force 1.0x here so even if
    # the slider is at 3.0x, video still uses Auto. Images are NOT affected (they use _convert_image).
    if abs(float(strength_factor) - 1.0) > 0.001:
        print(f"[Video] VIDEO ONLY AUTO: slider was {float(strength_factor):.1f}x -> forced to 1.0x (Auto). Non-Auto video looks very bad, ignored.")
        strength_factor = 1.0
        # v11.8 CHUNKED + OVERLAP 16: chunk N ends at 300, chunk N+1 starts at 284 (300-16), first 16 frames of chunk N+1 are warm-up for DepthStream and discarded, so frame 300 and 301 see the same scene in the same DepthStream window, no depth jump at the seam. Running lo/hi is NOT reset per chunk (estimate_depth_video keeps global norm per chunk, overlap keeps it continuous).
        # v11.8 INPAINT: resolution NOT increased, still 704. User is right: raising it would be very slow. Blocks fix is compositing only holes (v11.6), not higher res.
        # v11.8 COMPRESSION: JPG 95 was never the culprit. Over-compression was in synthesis: x265 preset medium + deblock -1,-1 + CRF16. Now preset slow + CRF14 + aq-mode 3, default deblock. File bigger, blocks fewer.
        # v11.7 CHUNKED: 2h video must not load all frames. Old code held _frames + depths + _out_frames
        # for the whole video in RAM: 2h @30fps = 216k frames, ~1.3TB, OOM first, swap then fills disk.
        # New: 300 frames per chunk. Decode chunk -> DepthStream chunk -> SBS chunk -> temp mp4 chunk
        # on disk -> delete chunk frames from RAM -> next chunk. RAM bounded to 1 chunk.
        # v12.3: no temp chunks. Direct-write to single MP4.
        import subprocess as _sp, shutil as _sh, tempfile as _tf
        if _find_ffmpeg() is None:
            messagebox.showerror("ffmpeg missing", "ffmpeg not found. Put ffmpeg.exe in ./models/ffmpeg/ (bundled) or install ffmpeg in PATH.")
            return []
        _ffmpeg = _find_ffmpeg(); _probe = _find_ffprobe()
        _w = _h = None; _fps = 30.0; _n_total = 0
        try:
            _r = _sp.run([_probe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,r_frame_rate,nb_frames", "-of", "default=noprint_wrappers=1", str(video_path)], capture_output=True, text=True, timeout=30)
            for _ln in _r.stdout.splitlines():
                if _ln.startswith("width="): _w = int(_ln.split("=", 1)[1])
                if _ln.startswith("height="): _h = int(_ln.split("=", 1)[1])
                if _ln.startswith("nb_frames="):
                    try: _n_total = int(_ln.split("=", 1)[1])
                    except Exception: pass
                if "frame_rate" in _ln and "=" in _ln:
                    _v = _ln.split("=", 1)[1].strip()
                    if "/" in _v:
                        _a, _b = _v.split("/", 1)
                        try:
                            _f = float(_a) / float(_b)
                            if 1 <= _f <= 120: _fps = _f
                        except Exception: pass
        except Exception as _e:
            print(f"[Video] probe failed {_e}")
        if not _w or not _h:
            messagebox.showerror("Video", f"Cannot probe {video_path}")
            return []
        if _n_total <= 0:
            try:
                import cv2 as _cv2x
                _cap = _cv2x.VideoCapture(str(video_path)); _n_total = int(_cap.get(_cv2x.CAP_PROP_FRAME_COUNT) or 0); _cap.release()
            except Exception: pass
        if _n_total <= 0: _n_total = 1000000000
        # Disk check: 2h SBS 3840x1080 crf16 444 ~ 9-18GB per mode. Warn, do not fill disk silently.
        try:
            _free = _sh.disk_usage(str(outdir)).free / 1024**3
            print(f"[Video] output free={_free:.1f} GB. 2h SBS x265 crf16 444 ~ 9-18GB per mode.")
            if _free < 5:
                messagebox.showwarning("Disk low", f"Output disk only {_free:.1f} GB free. 2h video may need 10-20GB. Free space first.")
        except Exception: pass
        # Auto strength from first frame only (not whole video)
        _max_shift = None; _auto = None
        try:
            _dec0 = _sp.run([_ffmpeg, "-v", "error", "-i", str(video_path), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, timeout=60)
            _sz0 = _w * _h * 3
            if len(_dec0.stdout) >= _sz0:
                import numpy as _np0
                _f0 = _np0.frombuffer(_dec0.stdout[:_sz0], dtype=_np0.uint8).reshape(_h, _w, 3).copy()
                _d0 = estimate_depth(_f0)
                _auto = auto_disparity(Image.fromarray(_f0), _d0)
                _max_shift = None if abs(strength_factor - 1.0) < 0.001 else float(_auto * strength_factor)
                print(f"[Video] Auto sample={_auto:.1f} shift={_max_shift} (strength {strength_factor:.1f}x)")
        except Exception as _e:
            print(f"[Video] Auto sample failed {_e}")
        _sfx = "Auto" if abs(strength_factor - 1.0) < 0.001 else f"{strength_factor:.1f}x"
        _stem = Path(video_path).stem; _saved = []
        _is_par_xd_pair = (list(targets)==["parallel","xd"])  # v13.8: XD = swapped Parallel, depth/warp/inpaint done ONCE, not twice
        _low_vram = bool(getattr(self, "low_vram_var", None) is not None and self.low_vram_var.get())
        # v13.0 iw3 cadence: progress jumps every 6 frames (iw3: every 6 or 12 frames), not per 60-frame chunk.
        # Depth callback fires every 6 frames, SBS write fires every 6 frames. UI poll loop still animates dots every 100ms.
        _CH = 30 if _low_vram else 60
        _overlap_cfg = 8 if _low_vram else int(globals().get("VIDEO_CHUNK_OVERLAP", 16))
        _orig_inpaint_w = globals().get("LIGHT_INPAINT_TARGET_W", 704)
        print("Low VRAM mode")
        globals()["LIGHT_INPAINT_TARGET_W"] = 512 if _low_vram else _orig_inpaint_w
        # v12.3 DIRECT-WRITE MP4 (user suggestion): no chunk files, no concat, no system temp.
        # One ffmpeg process per mode, stdin pipe stays open for the whole video.
        # Decode 300 frames (RAM bound) -> DepthStream -> make_sbs -> write frame bytes to ffmpeg stdin.
        # No .ts/.mp4 chunks, so no timestamp jump / B-frame / seam missing-frame from concat+copy.
        # Audio: video-only MP4 first (direct write), then ONE fast mux (-c copy, no re-encode) with source audio.
        # Temp: only the video-only MP4 when audio exists, in OUTPUT folder (same drive as final), deleted after mux.
        # No mkdtemp, no C:/Temp, no .sbs_tmp folder.
        for _mi, mode in enumerate(targets):
            if self._poll_cancel_suspend(): break
            if _is_par_xd_pair and mode=="xd":
                continue  # v13.8: XD already written in Parallel pass (swapped eyes), no second depth/warp/inpaint
            _suffix = {"parallel": f"_SBS_Parallel_{_sfx}", "xd": f"_SBS_XD_{_sfx}", "anaglyph": f"_Anaglyph_{_sfx}"}[mode]
            _fp = outdir / f"{_stem}{_suffix}.mp4"
            _has_aud = _has_audio(video_path)
            _video_only = outdir / f".{_stem}{_suffix}.video_only.mp4" if _has_aud else _fp
            _enc_target = _video_only
            _enc = None
            try:
                # Open ffmpeg once, keep stdin open
                # v12.7 FIX: encoder size MUST be SBS size, NOT original _w x _h. v12.3 used _w x _h, but Parallel/XD SBS is 2x wide, so ffmpeg read frames with wrong stride -> garbled / strange video. v12.2 chunk encode used frames[0].shape (correct), direct-write hardcoded wrong.
                _pct_fix = 0.005 + max(0.0, (float(strength_factor) - 1.0)) * 0.001
                _cw_fix = max(1, int(round(_w * _pct_fix)))
                _cw_fix = _cw_fix + 1 if ((_w - _cw_fix) % 2 == 1) else _cw_fix
                
                
                
                _per_eye_w_fix = _w - _cw_fix
                _sbs_w_fix = (_per_eye_w_fix * 2) if mode in ("parallel", "xd") else _per_eye_w_fix
                _sbs_h_fix = _h - (_h % 2)
                
                _cmd_enc = [_ffmpeg, "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{_sbs_w_fix}x{_sbs_h_fix}", "-r", f"{_fps:.3f}", "-i", "-",
                            "-map", "0:v:0", "-c:v", VIDEO_CODEC, "-crf", str(VIDEO_CRF), "-pix_fmt", VIDEO_PIX_FMT,
                            "-preset", "medium", "-x265-params", "log-level=error:psy-rd=1.0:aq-mode=3",
                            "-movflags", "+faststart", str(_enc_target)]
                print(f"[Video] direct-write {mode} -> {_enc_target} (has_audio={_has_aud})")
                try:
                    _li_mdl=_load_light_inpaint(); _li_inner,_li_fb=_li_get_inner(_li_mdl) if _li_mdl is not None else (None, True)
                    print(f"[Video] LightInpaint check: loaded={_li_mdl is not None} inner={'OK' if _li_inner is not None else 'None'} fallback={_li_fb} (fallback=True means holes are cv2 TELEA, NOT LightInpaint)")
                except Exception as _lie: print(f"[Video] LightInpaint check FAILED: {_lie}")
                _enc = _sp.Popen(_cmd_enc, stdin=_sp.PIPE, stdout=_sp.PIPE, stderr=_sp.PIPE)
                # v13.8 dual-encoder: Par.+XD in ONE pass. XD = swapped Parallel, no second depth/warp/inpaint.
                _enc_xd=None; _fp_xd=None; _video_only_xd=None; _enc_target_xd=None
                if _is_par_xd_pair and mode=="parallel":
                    _suffix_xd=f"_SBS_XD_{_sfx}"; _fp_xd=outdir/f"{_stem}{_suffix_xd}.mp4"
                    _video_only_xd=outdir/f".{_stem}{_suffix_xd}.video_only.mp4" if _has_aud else _fp_xd
                    _enc_target_xd=_video_only_xd
                    _cmd_enc_xd=[_ffmpeg, "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{_sbs_w_fix}x{_sbs_h_fix}", "-r", f"{_fps:.3f}", "-i", "-", "-map", "0:v:0", "-c:v", VIDEO_CODEC, "-crf", str(VIDEO_CRF), "-pix_fmt", VIDEO_PIX_FMT, "-preset", "medium", "-x265-params", "log-level=error:psy-rd=1.0:aq-mode=3", "-movflags", "+faststart", str(_enc_target_xd)]
                    _enc_xd=_sp.Popen(_cmd_enc_xd, stdin=_sp.PIPE, stdout=_sp.PIPE, stderr=_sp.PIPE)
                    print(f"[Video] dual-encode XD -> {_enc_target_xd} (same SBS, swapped eyes, no recompute)")
                _start = 0; _chunk_idx = 0; _overlap = _overlap_cfg; _total_written = 0
                # v13.2 STREAMING DECODE FIX: old code used select=gte(n,X) per chunk, ffmpeg default vsync duplicated first frame of each chunk -> same image repeated, order messed up, playback pauses while audio continues. From v12.3 to v13.1 all had this bug.
                # New: ONE decode Popen per mode, read frames SEQUENTIALLY from stdout, never seek, never select. Order = file order, no duplicates. -vsync 0 = passthrough, no CFR duplication.
                _sz = _w * _h * 3
                import numpy as _np
                _dec_proc = _sp.Popen([_ffmpeg, "-v", "error", "-i", str(video_path), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=_sp.PIPE, stderr=_sp.PIPE)
                _overlap_buf = []
                try: globals()["_VIDEO_LO_HI"]=None; globals()["_PERSISTENT_STREAM"]=None; globals()["_PERSISTENT_STREAM_ID"]=None; globals()["_DEPTH_EMA_PREV"]=None
                except Exception: pass
                while _start < _n_total:
                    if self._poll_cancel_suspend(): break
                    _need = min(_CH, _n_total - _start)
                    _chunk_frames = []
                    for _ri in range(_need):
                        _raw = _dec_proc.stdout.read(_sz)
                        if len(_raw) < _sz: break
                        _chunk_frames.append(_np.frombuffer(_raw, dtype=_np.uint8).reshape(_h, _w, 3).copy())
                    _frames = _chunk_frames
                    if not _frames:
                        try: _dec_err = _dec_proc.stderr.read().decode(errors="ignore") if _dec_proc.stderr else ""
                        except Exception: _dec_err = ""
                        print(f"[Video] streaming decode got 0 frames at {_start} (ffmpeg stderr: {_dec_err[-500:]})")
                        break
                    # v13.7: progress is GLOBAL across files+modes, not 10-90% per mode. _mi=mode idx, idx=file idx, total=files.
                    # depth_cb: _done counts _frames_for_depth incl. overlap_buf, so subtract overlap or it goes backwards by 8-16 frames.
                    _ov_len=0  # v13.9: persistent, no overlap re-feed
                    def _vid_pct(_frame_no):
                        try:
                            _frac=(_mi + max(0.0, min(1.0, _frame_no/max(1,_n_total))))/max(1,len(targets))
                            return ((idx + _frac)/max(1,total))*100.0
                        except Exception: return 10 + 80*(_frame_no/max(1,_n_total))
                    self._set_progress(_vid_pct(_start), f"Video {mode} frames {_start}-{_start+len(_frames)} / {_n_total} (direct-write MP4)")
                    def _depth_cb(_done, _total):
                        _adj=max(0, _done - _ov_len)
                        self._set_progress(_vid_pct(_start + _adj), "depth")
                    # v13.9: persistent stream - do NOT re-feed overlap (was per-chunk warm-up, now KVCache remembers). Re-feeding = duplicate frames = depth lag = shake.
                    _frames_for_depth = list(_frames)
                    _is_last_chunk = (_start + len(_chunk_frames) >= _n_total)
                    _depths_all = estimate_depth_video(_frames_for_depth, progress_cb=_depth_cb, _is_last=_is_last_chunk)
                    _depths = _depths_all  # v13.9: unbuffered 1:1, no slice, no overlap discard
                    # v13.9: depth EMA - DepthPro2 per-frame noise +/-0.05 causes warp to jitter frame-to-frame = shaking. EMA 0.35 new / 0.65 prev.
                    try:
                        _ema_prev=globals().get("_DEPTH_EMA_PREV", None)
                        _ema_out=[]
                        for _d in _depths:
                            if _ema_prev is not None and _ema_prev.shape==_d.shape:
                                _d2=(0.65*_ema_prev + 0.35*_d).astype(_d.dtype)
                            else: _d2=_d
                            _ema_out.append(_d2); _ema_prev=_d2
                        globals()["_DEPTH_EMA_PREV"]=_ema_prev
                        _depths=_ema_out
                    except Exception as _ee: print(f"[DepthEMA] failed {_ee}")
                    for _sbs_i, (_fr, _d) in enumerate(zip(_frames, _depths)):
                        _sbs = make_sbs(Image.fromarray(_fr), _d, _max_shift, mode, strength_factor=strength_factor)
                        _a = np.array(_sbs)
                        if _a.shape[0] % 2 == 1: _a = _a[:-1]
                        if _a.shape[1] % 2 == 1: _a = _a[:, :-1]
                        try: _enc.stdin.write(_a.astype("uint8").tobytes())
                        except BrokenPipeError:
                            print("[Video] ffmpeg encoder pipe broken, aborting mode")
                            break
                        if _enc_xd is not None:
                            try:
                                _w2=_a.shape[1]//2
                                _a_xd=np.concatenate([_a[:, _w2:], _a[:, :_w2]], axis=1)
                                _enc_xd.stdin.write(_a_xd.astype("uint8").tobytes())
                            except BrokenPipeError:
                                print("[Video] XD encoder pipe broken")
                                break
                        _total_written += 1
                        if _sbs_i % 6 == 0:
                            self._set_progress(_vid_pct(_start + _sbs_i), "SBS")
                        
                        
                    _overlap_buf = []  # v13.9: persistent KVCache handles history, no overlap buffer
                    del _frames, _depths
                    # v13.8: NO empty_cache/gc per chunk (was every 60f, allocator thrash + fragmentation, iw3 never does this). Only every 10 chunks.
                    try:
                        if _chunk_idx % 10 == 9:
                            import torch as _tc2, gc as _gc2
                            _tc2.cuda.empty_cache() if _tc2.cuda.is_available() else None
                            _gc2.collect()
                    except Exception: pass
                    
                    
                    
                    _start += len(_chunk_frames); _chunk_idx += 1
                # v13.2: close streaming decoder
                try:
                    _dec_proc.stdout.close()
                except Exception: pass
                try: _dec_proc.wait(timeout=5)
                except Exception:
                    try: _dec_proc.kill()
                    except Exception: pass
                # Close encoder, wait for MP4 trailer
                try:
                    if _enc is not None and _enc.stdin is not None: _enc.stdin.close()
                except Exception: pass
                _o, _e = _enc.communicate(timeout=3600) if _enc is not None else (b"", b"")
                if _enc is not None and _enc.returncode != 0:
                    print(f"[Video] encoder failed: {_e.decode(errors='ignore')[-1500:]}")
                    continue
                # v13.8: close + mux XD (same frames, swapped)
                if _enc_xd is not None:
                    try:
                        if _enc_xd.stdin is not None: _enc_xd.stdin.close()
                    except Exception: pass
                    _ox, _ex = _enc_xd.communicate(timeout=3600)
                    if _enc_xd.returncode != 0:
                        print(f"[Video] XD encoder failed: {_ex.decode(errors='ignore')[-1500:]}")
                    else:
                        print(f"[Video] XD video-only done: {_total_written} frames -> {_enc_target_xd}")
                print(f"[Video] {mode} video-only done: {_total_written} frames -> {_enc_target}")
                if _total_written == 0:
                    print(f"[Video] {mode} FAILED: 0 frames written, skipping audio mux (empty file has no video stream)")
                    try: _enc_target.unlink(missing_ok=True)
                    except Exception: pass
                    continue
                if self._poll_cancel_suspend(): break
                if _has_aud:
                    # Fast mux: no re-encode, just copy video + first audio track. Single file, no concat.
                    _cmd_mux = [_ffmpeg, "-y", "-fflags", "+genpts", "-i", str(_video_only), "-i", str(video_path),
                                "-map", "0:v:0", "-c:v", "copy", "-map", "1:a:0", "-c:a", "copy", "-shortest",
                                "-movflags", "+faststart", str(_fp)]
                    _r2 = _sp.run(_cmd_mux, capture_output=True, text=True, timeout=3600)
                    if _r2.returncode != 0:
                        print(f"[Video] audio mux failed {_r2.stderr[-1000:]}")
                        continue
                    try: _video_only.unlink(missing_ok=True)
                    except Exception: pass
                _saved.append(str(_fp))
                print(f"[Video] {mode} done -> {_fp} (direct-write, no chunks, no concat)")
                if _enc_xd is not None and _enc_xd.returncode==0 and _total_written>0:
                    if _has_aud:
                        _cmd_mux_xd=[_ffmpeg, "-y", "-fflags", "+genpts", "-i", str(_video_only_xd), "-i", str(video_path), "-map", "0:v:0", "-c:v", "copy", "-map", "1:a:0", "-c:a", "copy", "-shortest", "-movflags", "+faststart", str(_fp_xd)]
                        _r2x=_sp.run(_cmd_mux_xd, capture_output=True, text=True, timeout=3600)
                        if _r2x.returncode!=0: print(f"[Video] XD audio mux failed {_r2x.stderr[-1000:]}")
                        else:
                            try: _video_only_xd.unlink(missing_ok=True)
                            except Exception: pass
                            _saved.append(str(_fp_xd)); print(f"[Video] XD done -> {_fp_xd} (dual-encode, no recompute)")
            except Exception as _ex:
                print(f"[Video] {mode} failed {_ex}")
                try:
                    if _enc is not None: _enc.kill()
                except Exception: pass
            finally:
                try:
                    if _enc is not None and _enc.poll() is None: _enc.kill()
                except Exception: pass
                try:
                    if _enc_xd is not None and _enc_xd.poll() is None: _enc_xd.kill()
                except Exception: pass
                try:
                    _dec_proc.kill() if '_dec_proc' in locals() else None
                except Exception: pass
        globals()["LIGHT_INPAINT_TARGET_W"] = _orig_inpaint_w
        return _saved

    def _poll_progress_loop(self):
        try:
            import queue as _q3
            while True:
                try: _pct,_msg = self._progress_queue.get_nowait()
                except _q3.Empty: break
                try:
                    # v13.7: poll loop also monotonic - drop stale queued values that go backwards (queued depth_cb from previous chunk)
                    try:
                        _cur=float(self.progress["value"])
                        if _pct<_cur and _pct!=0: _pct=int(_cur)
                        else: self._progress_max=max(getattr(self,"_progress_max",0),int(_pct))
                    except Exception: pass
                    self.progress["value"]=_pct; self.progress_label.config(text=f"{_pct}%")
                    if _msg: self.status.config(text=_msg)
                except Exception: pass
            if getattr(self, "_converting", False):
                try:
                    self._dots_count = (getattr(self, "_dots_count", 0) + 1) % 6
                    self.dots_label.config(text="Running" + "." * (self._dots_count + 1))
                except Exception: pass
                try: self.after(100, self._poll_progress_loop)
                except Exception: pass
            else:
                try: self.dots_label.config(text="")
                except Exception: pass
        except Exception: pass
    def _convert_worker(self):
        try: self._convert_sync()
        except Exception as _e:
            import traceback; traceback.print_exc()
            try: self._progress_queue.put_nowait((0, "Error"))
            except Exception: pass
        finally:
            self._converting=False
            try: self.after(0, lambda: (self.go_btn.config(text=self.t["convert"], state="normal"), self.dots_label.config(text="")))
            except Exception: pass
    def convert(self):
        if getattr(self, "_converting", False): return
        if not self.image_list:
            import tkinter.messagebox as _mb; _mb.showwarning("!", self.t["no_image"]); return
        self._cancel_requested=False; self._suspended=False
        try: self.suspend_btn.config(text=self.t["suspend_label"])
        except Exception: pass
        self._converting=True
        self.go_btn.config(text=self.t["converting"], state="disabled")
        self._set_progress(0, "Starting...")
        try: self.after(100, self._poll_progress_loop)
        except Exception: pass
        import threading as _th_conv
        _th_conv.Thread(target=self._convert_worker, daemon=True).start()
    def _convert_sync(self):
        try:
            outdir=Path(self.out_entry.get()); outdir.mkdir(parents=True,exist_ok=True)
            fmt=self.fmt_var.get(); targets={"parallel":["parallel"],"xd":["xd"],"anaglyph":["anaglyph"],"par_xd":["parallel","xd"],"all":["parallel","xd","anaglyph"]}[fmt]; max_shift=None; qmode=self.qmode_var.get()
            try: strength_factor=float(self.strength_var.get())
            except Exception: strength_factor=1.0
            saved_all=[]; total=len(list(self.image_list))
            for idx,img_path in enumerate(list(self.image_list)):
                if self._poll_cancel_suspend(): break
                if Path(img_path).suffix.lower() in VIDEO_EXTS:
                    # v14.4: if this file is a video and slider is not Auto, warn once and force Auto in _convert_video
        _is_vid = Path(img_path).suffix.lower() in VIDEO_EXTS
        if _is_vid and abs(float(strength_factor) - 1.0) > 0.001:
            print(f"[Video] VIDEO ONLY AUTO: {Path(img_path).name} slider {float(strength_factor):.1f}x -> Auto")
            try: messagebox.showinfo("Video = Auto Only", "Video can only use Auto (1.0x).\n\nTested: any other strength makes video look very bad - edges tear, holes flicker.\n\nStrength is forced to Auto for this video. Images can still use any strength.")
            except Exception: pass
        _vids=self._convert_video(img_path, outdir, targets, strength_factor, idx, total)
                    saved_all.extend(_vids); continue
                base=idx/total*100; step=100/max(1,total)
                self._set_progress(base+step*0.05, f"[{idx+1}/{total}] Loading {Path(img_path).name}..."); 
                try: pil=Image.open(img_path).convert("RGB")
                except Exception: continue
                depth=None
                if depth is None:
                    self._set_progress(base+step*0.15, f"[{idx+1}/{total}] DepthPro2-B estimating depth... (slow on CPU)")
                    try: depth=estimate_depth(np.array(pil), mode=qmode)
                    except Exception as ex: messagebox.showerror("No real depth model", str(ex)); return
                    self._set_progress(base+step*0.65, f"[{idx+1}/{total}] 1px dilation + Auto 3D strength x{strength_factor:.1f}...")
                    # v9.1: strength slider multiplies the Auto value. 1.0x = exactly v9.0 behaviour.
                    if abs(strength_factor-1.0)>0.001:
                        _auto=auto_disparity(pil, depth)
                        max_shift=float(_auto*strength_factor)
                        print(f"[Strength] Auto={_auto:.1f}px x{strength_factor:.1f} -> shift={max_shift:.1f}px")
                    else:
                        max_shift=None
                stem=Path(img_path).stem
                for _mi,mode in enumerate(targets):
                    if self._poll_cancel_suspend(): break
                    self._set_progress(base+step*(0.70+0.25*(_mi+1)/max(1,len(targets))), f"[{idx+1}/{total}] Generating SBS ({mode})...")
                    out=make_sbs(pil,depth,max_shift,mode,strength_factor=strength_factor)
                    # v9.7: filename suffix includes strength. Auto (1.0x) -> _Auto, else _1.5x / _3.0x.
                    _sfx="Auto" if abs(strength_factor-1.0)<0.001 else f"{strength_factor:.1f}x"
                    suffix={"parallel":f"_SBS_Parallel_{_sfx}","xd":f"_SBS_XD_{_sfx}","anaglyph":f"_Anaglyph_{_sfx}"}[mode]  # v6.6: filename no longer contains depthpro2
                    fp=outdir/f"{stem}{suffix}.jpg"; out.save(fp,"JPEG",quality=95,subsampling=0,optimize=True); saved_all.append(str(fp))
            if getattr(self,"_cancel_requested",False):
                self._set_progress(base if 'base' in dir() else 0, "Cancelled")
                messagebox.showinfo("OK", f"Cancelled - kept {len(saved_all)} files")
                return
            self._set_progress(100, f"{self.t['done']} {len(saved_all)} files")
            try:
                if saved_all: self.preview_pil=Image.open(saved_all[0]).convert("RGB"); self._refresh_preview_canvas()
            except Exception: pass
            messagebox.showinfo("OK",self.t["done"]+f"\n{len(saved_all)} files\n"+"\n".join(saved_all[:5]))
            # v3.4: No auto-open. User clicks Open Output Folder manually.
        except Exception: traceback.print_exc(); messagebox.showerror("Error",traceback.format_exc()[-800:])
        finally: pass 
        # keep 100% for a moment, next convert will reset to 0
        
if __name__=="__main__":
    print(f"Mini 2D to 3D SBS Generator {__VERSION__} - Depth model: DepthPro2-B ONLY")
    # v9.8 FIX: CUDA relaunch BEFORE creating the window. Old flow created the Tk window first,
    # then after 800ms killed it and relaunched into .venv-gpu = user saw close + reopen every time.
    # Now: system python checks, relaunches into venv, exits WITHOUT ever opening a window.
    # The venv process then opens the one and only window. Console still shows two [AutoCUDA] blocks
    # (two processes), but the WINDOW opens once.
    try: ensure_cuda_torch_for_sharing(None)
    except SystemExit: raise
    except Exception as _e: print(f"[AutoCUDA] pre-window check skipped: {_e}")
    # v3.8 guard: block old-model torch.hub download (1.28G), fail loudly
    try:
        import torch as _t
        _orig_hub_load=_t.hub.load
        def _blocked_hub_load(*a, **k):
            s=str(a)+str(k)
            if ("Mi"+"DaS" in s) or ("intel-"+"isl" in s):
                raise RuntimeError("BLOCKED: Old-model code path hit in v3.8 - this should never happen. DepthPro2-B only.")
            return _orig_hub_load(*a, **k)
        _t.hub.load=_blocked_hub_load
    except Exception as _e: print("hub guard:", _e)
    _cleanup_stale_temp()
    App().mainloop()
