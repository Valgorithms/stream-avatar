# For coding agents and contributors

- Read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) first. Python in `streamavatar/`, the avatar's drawing in `web/stage.js`.
- Run the tests: `python -m pip install -r requirements-dev.txt`, then `python -m pytest`. A test that needs a program you don't have is skipped and says so. Drawing tests need Edge or Chrome, or `STREAMAVATAR_BROWSER`.
- After changing `web/stage.js`: `cd web && npm install && npm run build`.
- After changing the API table or a setting: `python -m streamavatar docs`. A test fails if the docs are behind.
- Every setting needs a line in `settingsdoc.py`, every command in `moves.py` a line in `HELP` and `docs/MOVES.md`.
- Before changing tracking, run `python tests/truth.py tests/data/front.mp4 tests/data/front.json`, and again after. Say both numbers.
- `python -m streamavatar simulate` plays the whole app on pretend hardware and fails when a scene leaves its limits ([docs/SIMULATION.md](docs/SIMULATION.md)). Play the scenes that your change touches. Never call something tested on real devices because a scene passed.
- Never commit an avatar, an export of one, a skin, or a picture of somebody's character. They go in `data/` or a private repository. The only avatar here is the free sample, listed in [THIRD_PARTY.md](THIRD_PARTY.md). `.gitignore` and a test guard this; don't get past them with `git add -f`.
- Never commit `data/`: it holds keys, avatars and recordings.
- Keep these promises: pictures and sound stay out of logs, status and reports; the app listens on this computer only until the person opens it; the person's stop beats everything; programs can't widen their own access; one drawing serves every output; a part that is off uses nothing.
- Texts that people read are short and plain, and say what to do.
- Don't add anything that takes avatars out of VRChat, or plays VRChat by itself.
