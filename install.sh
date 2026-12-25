#!/bin/bash
# Installs the build tools and builds nrsc5 next to this script. For Debian, Ubuntu and Raspberry Pi OS.
set -e
cd "$(dirname "$(readlink -f "$0")")"
echo "Installing build tools (you may be asked for your password)..."
sudo apt-get update
sudo apt-get install -y git build-essential cmake autoconf libtool libao-dev libfftw3-dev libusb-1.0-0-dev python3
command -v pacat >/dev/null || command -v aplay >/dev/null || sudo apt-get install -y alsa-utils
[ -d nrsc5 ] || git clone https://github.com/theori-io/nrsc5.git
mkdir -p nrsc5/build && cd nrsc5/build
case "$(uname -m)" in
  aarch64|armv7l) cmake -DUSE_NEON=ON .. ;;
  x86_64)         cmake -DUSE_SSE=ON .. ;;
  *)              cmake .. ;;
esac
make -j2
echo
echo "Done. Start the player with:  python3 hdradio.py"
