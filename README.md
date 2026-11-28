# Mini 2D to 3D SBS Generator

Convert a 2D image or video into a 3D Side-by-Side (SBS) image / video.

- Depth, warp and inpaint are done automatically — you only choose the format and the strength.
- Output: Parallel, XD (cross-eye), Anaglyph, Par.+XD, All.

> **WARNING — VIDEO: USE AUTO ONLY**
>
> **For video, keep the 3D Strength at `1.0x (Auto)`. Do not use 0.5x / 1.5x / 3.0x for video.**
>
> Tested: with any non-Auto strength, video output looks very bad — edges tear, holes grow / shrink frame-to-frame, and the whole video flickers.
>
> Images can use any strength. **Video: Auto only.** In the app, when a video is selected the Strength slider is disabled and forced to `Auto`.
<img width="1041" height="830" alt="图片" src="https://github.com/user-attachments/assets/4b504de4-334f-4d00-a8fe-b41a49c6beff" />

<img width="1041" height="831" alt="图片" src="https://github.com/user-attachments/assets/f383deb5-a36a-4e99-be3c-7d03655b4981" />

<img width="1041" height="831" alt="图片" src="https://github.com/user-attachments/assets/5aefb317-55b0-4bd8-90bf-bf5ebe04512e" />

---

## Download

- `Mini_2dTo3d_SBS_installer.exe` — single file.
- Double-click it, choose an install folder, done.

The installer is in English by default. On first install it sets up the GPU environment automatically. This takes 10–30 minutes. Do not close it.

After install, start the app from the Desktop or Start Menu shortcut.

## Usage

1. Double-click the app.
2. Drop an image / video into the window, or click Select.
3. Choose an output folder.
4. Choose a 3D format:
   - `Parallel` — parallel-eye SBS
   - `XD` — cross-eye SBS
   - `Anaglyph` — red / cyan
   - `Par.+XD` — Parallel + XD together
   - `All` — all three formats
5. **Video: leave Strength at `1.0x (Auto)`.** See the warning above.
6. Click Convert.

Video keeps its original audio. No re-encoding of audio.

## Requirements

- Windows 10 / 11, 64-bit.
- NVIDIA GPU recommended. CPU works but is much slower.
- Enough free disk space — the installer and the GPU setup are large.

## Troubleshooting

| Symptom | Fix |
|---|---|
| Video flickers / shakes | Make sure Strength is `Auto`. Non-Auto strengths break video. |
| First install is slow | Normal. The GPU setup download is large. |
| 2GB VRAM can work for small images with "Low VRAM" on. For large images, use smaller images or CPU mode if you get a CUDA out of memory error.|

## Models / Credits

- Depth Pro 2: Apple, 2026. Research use only.
- `LightInpaintV1` / `LightVideoInpaintV1` — video inpaint, by Nagadomi

## Author / Contact

- Tony Lin
- Facebook: https://www.facebook.com/100000242772138

## License — Non-Commercial Use Only

This app is for **personal, non-commercial use only**.

Do not use it, or its output, for commercial purposes — no selling, no paid services, no commercial distribution, no embedding it in a paid product or service.

This app is provided as-is. Third-party models keep their own licenses (notably Depth Pro 2, research use only).
