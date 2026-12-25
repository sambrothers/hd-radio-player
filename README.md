# HD Radio Player

A simple car-stereo-style player for digital FM stations, using an inexpensive RTL-SDR dongle. It runs in your browser on the same computer.

![The player showing a station, song title and HD channels](docs/screenshot.png)

- Station buttons, plus instant switching between HD1, HD2, HD3 and HD4
- Song title, artist, station logo and album art, when the station sends them
- Signal strength and a list of recently played songs
- Plain Python, with no extra Python packages

## What you need

- An [RTL-SDR](https://www.rtl-sdr.com/) dongle and an antenna
- Linux: Debian, Ubuntu or Raspberry Pi OS
- To be in range of a station that broadcasts HD Radio, which is used in North America

## Install

```bash
git clone https://github.com/sambrothers/hd-radio-player.git
cd hd-radio-player
bash install.sh
```

This installs the build tools and builds [nrsc5](https://github.com/theori-io/nrsc5), which does the decoding.

## Use

```bash
python3 hdradio.py
```

The page opens at <http://localhost:8095>. Press Ctrl+C in the terminal to stop.

The starting stations are for Washington, DC. Type your own under **Tune to** and choose **Save this station**. Choose **Remove this station** for any you don't want. They're kept in `stations.json`.

## If something goes wrong

| Problem | Try this |
|---|---|
| "I can't open the radio" | Close other programs using the dongle, such as SDR++ or Gqrx. |
| Still can't open it | Newer dongles may need a newer driver. See the [RTL-SDR setup guide](https://www.rtl-sdr.com/rtl-sdr-quick-start-guide/). |
| It never locks on | Move the antenna near a window. The digital signal is much weaker than regular FM. |
| No sound | Check that `pacat` or `aplay` is installed, and that the right speaker is selected. |

If nrsc5 is already built somewhere else, point to it with `NRSC5_DIR=/path/to/nrsc5 python3 hdradio.py`.

## Privacy

The page can only be opened on the computer running it, and the player sends nothing to the internet. Songs and artwork stay in memory.

## Test without a dongle

```bash
xz -dk nrsc5/support/sample.xz
HD_TEST=nrsc5/support/sample python3 hdradio.py
```

## Credits and license

The decoding is all done by [nrsc5](https://github.com/theori-io/nrsc5) from Theori. This player was written with the help of Claude, an AI assistant.

Licensed under the GNU General Public License, version 3 or later. See [LICENSE](LICENSE).

HD Radio is a trademark of its owner. This project isn't affiliated with or endorsed by them.
