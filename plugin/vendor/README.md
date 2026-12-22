`kipy` is an unmodified copy of kicad-python 0.9.3 (MIT license, see `kipy/LICENSE`), without
its `packaging` tools.

It is included because the published package only accepts pynng 0.9, which cannot be installed
on Python 3.15. `requirements.txt` lists what `kipy` needs instead, with pynng 1.0 on Python
3.15. Once kicad-python itself supports 3.15, delete this folder and require it as before.
