# C2 generation notes

- Method: Pillow renders 180 PNG frames at 30 fps; ffmpeg encodes H.264 MP4.
- No video generation model, no external API, no external image/video assets.
- Reproduce: `python3 render.py` from this directory.
- Output: `output.mp4`, 1280x720 (16:9), 6.0s, 30fps, silent.
- Fonts: local Droid Sans Fallback (Chinese) and Noto Sans (Latin).
