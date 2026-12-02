# Capture test page (`web_ui`)

A small Flask page for trying pi5la monitor sessions by hand on a Pi: start and
stop a session, watch its bursts arrive on a timeline, and see each burst's
decoded bytes. Monitor mode is the only mode here (D-31); continuous capture and
live listening stay on the `pi5la` command line and `uart-listen`.

Each new session captures UART and SPI together and shows both timeline lanes.
The defaults are UART RX on CH0 at 115200 baud and SPI CLK, MOSI and CS on
CH1, CH2 and CH3 in mode 0. Closed bursts are decoded and sent automatically
through the configured `FLUENT_BIT_URL`. If the URL is missing or invalid,
the page shows a warning and keeps bursts on disk.

Select a burst to see UART and SPI previews in their own coloured panels.
Each panel can decode the saved waveform with its own settings. Forwarding
uses the capture settings, and each request carries one UART or SPI event.
The live feed requires a DUT ID. Set `DUT_ID` in `node.conf` or enter it before
starting a capture with forwarding. An acknowledgment counts events accepted
by Fluent Bit's HTTP input. Core's `/ingest` reports its own acceptance counts.

It follows the Wiresploit design system. The brand tokens, fonts and logos are
copied into `static/brand/` from the brand kit, with the font licences, so the
page makes no external request.

**This is a local testing tool, not the Wiresploit product UI.** Real capture
commands come from Wiresploit Core. Don't build features on top of this page.

- It has **no authentication**. Bind it to `127.0.0.1`, or keep it on a trusted
  bench network only.
- Defaults (pi5la binary, captures folder, bind address and port) come from
  `node.conf` in the Node folder. See `node/node.conf.example`. Every
  command-line flag overrides them.

```bash
python3 <install_dir>/web_ui/app.py              # uses node.conf
python3 <install_dir>/web_ui/app.py --host 127.0.0.1 --port 9090
```

Tests: `tests/test_args.py` checks the form-to-argument translation in
`args.py`, and `tests/test_app.py` the session, preview and capture routes.
Both run on any machine; `test_app.py` needs Flask.
