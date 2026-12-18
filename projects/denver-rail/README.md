# Denver Rail

Which Denver corridors are worth rebuilding in a modern mode, using the historic Denver Tramway network as a corridor map and comparing it with today's RTD ridership, planned rapid transit, and Census commute flows. Planning is tracked with OpenSpec in `openspec/` (run `openspec` commands from this folder).

## Setup

Run these from `projects/denver-rail/` in PowerShell. Always use the `py` launcher or the venv's interpreter: on this machine, bare `python` opens the Microsoft Store.

1. Check that Python 3.12 or newer is available. If this command fails, install Python with `winget install Python.Python.3.12`.

   ```powershell
   py -3.12 --version
   ```

2. Create the virtual environment and check that it runs.

   ```powershell
   py -3.12 -m venv .venv
   ```

   ```powershell
   .\.venv\Scripts\python.exe --version
   ```

3. Install dependencies. The project uses the standard library only, so this installs nothing today.

   ```powershell
   .\.venv\Scripts\pip install -r requirements.txt
   ```

## Folders

| Folder | Contents | In git? |
|---|---|---|
| `data/raw/` | Downloads, never edited | No |
| `data/reference/` | Hand-curated CSVs (the human-owned inputs) | Yes |
| `data/clean/` | Derived GeoJSON/JSON, fully regenerable | No |
| `scripts/` | Pipeline stages and helpers | Yes |
| `tests/` | Unit tests and small synthetic fixtures | Yes |
| `out/` | `map.html` and `layer_stats.json` | Yes |
| `docs/` | Scorecard export and other reference documents | Yes |

## Test

Run this from `projects/denver-rail/`. The `-I` flag keeps Python from importing anything from the current folder or the environment.

```powershell
.\.venv\Scripts\python.exe -I -m unittest discover -s tests
```

## Run

```powershell
# how to run it
```

## Notes

- 
