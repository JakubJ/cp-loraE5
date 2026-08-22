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
2. Waits for the workflow to answer, then creates any missing parent
   directories.
3. **PUT**s each file to `http://<host>/fs/<path>` with HTTP Basic Auth.
   The Web Workflow accepts GET, OPTIONS, PUT, DELETE and MOVE — not POST.
   Auth is `Basic base64(":" + password)`, with an empty username.
4. The Pico auto-reloads `code.py` after ~3 s.

`settings.toml` is never uploaded — secrets go over USB once.

## watch.py

Tails the CircuitPython REPL over the Web Workflow WebSocket, reconnecting
whenever CircuitPython closes the socket (it does so ~0.4 s after the last
byte, which is normal).

```bash
python3 tools/watch.py --seconds 60      # 0 = run until interrupted
python3 tools/watch.py --host 10.0.0.5 --quiet
```

## repl.py

One-shot REPL interactions over the same WebSocket.

```bash
python3 tools/repl.py --reload            # Ctrl-D: restart code.py
python3 tools/repl.py --send 'print(1+1)'
```

Both use a hand-rolled WebSocket client: `websockets` (v13+) rejects frames
containing non-UTF-8 bytes, and `websocket-client` chokes on CircuitPython's
fragmented window-title frames.

All three tools default to `pico.local`, overridable with `--host` or
`$PICO_HOST`.

No external dependencies — host-side stdlib only.
