# tools/

## deploy.py

Pushes `.py` files to the Pico over the Adafruit Web Workflow HTTP API.

```bash
# Default: uploads code.py, boot.py, and all src/*.py
python3 tools/deploy.py

# Custom host / password
python3 tools/deploy.py --host pico.local --password hunter2

# Upload specific files only
python3 tools/deploy.py --files code.py src/uplink.py
```

The deploy script:
1. Reads `CIRCUITPY_WEB_API_PASSWORD` from the local `settings.toml`,
   or prompts if not set.
2. POSTs each file to `http://<host>/fs/<path>` with HTTP Basic Auth.
3. The Pico auto-reloads `code.py` after ~3 s.

No external dependencies — uses Python's stdlib `urllib.request` and `getpass`.
