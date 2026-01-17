# Remove Webserver - Use File-Based Recommendations

## Goal
Remove webserver since recommendations will be exported as files to the project.
Keep notifications but show relative path of recommendation file.

## Tasks

- [x] Delete `server.py`
- [x] Remove webserver imports and `cmd_serve` from `main.py`
- [x] Auto-export improvements to files when found
- [x] Update notification to show file path instead of URL
- [x] Remove `DEFAULT_PORT` from `config.py`

## Review

### Changes Made

1. **Deleted** `scripts/reflect/server.py` (entire webserver module)

2. **Updated** `main.py`:
   - Removed imports: `HTTPServer`, `DEFAULT_PORT`, `ReflectionHandler`, `is_port_in_use`
   - Removed `cmd_serve` function
   - Removed `serve` from argparse and commands dict
   - Updated `cmd_reflect` to auto-export each improvement to a file
   - Notification now shows relative path (e.g., `improvement-1.md`)

3. **Updated** `config.py`:
   - Removed `DEFAULT_PORT = 9823`

### How it works now

When improvements are found:
1. Each improvement is inserted into the database
2. Immediately exported to `improvement-{id}.md` in the project directory
3. Notification shows the relative path of the exported file

No more webserver needed - just review the markdown files in your project.
