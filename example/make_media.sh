#!/bin/sh
# Makes three small test files for cut.json. Needs FFmpeg.
cd "$(dirname "$0")" || exit 1
ffmpeg -v error -y -f lavfi -i testsrc2=s=1920x1080:r=50:d=6 -pix_fmt yuv420p camera.mp4
ffmpeg -v error -y -f lavfi -i "color=orange@0.6:s=1080x300:r=25:d=2,format=yuva444p10le,pad=1080:1920:0:1300:black@0" -c:v prores_ks -profile:v 4444 title.mov
ffmpeg -v error -y -f lavfi -i sine=d=10 music.wav
