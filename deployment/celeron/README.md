# celeron

Wheels of `pywhispercpp` and `llama-cpp-python`, built on zotac1 for SSE 4.2 only. The Celeron N4100 has no AVX, and the wheels on PyPI stop with an illegal instruction on it.

- `run.bat native` of the voice client builds the wheels into `components\discord_voice_code\.local_assets\wheels`. Copy them here and commit them.
- At each start, the launcher of the voice client installs the wheels of this folder that agree with its Python version and with the pins in `requirements-audio.txt`. It does this again only when the list of wheels changes.
- After a change of a pin or of the Python version, build the wheels again.
