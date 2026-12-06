# Capture test page (`web_ui`)

A small Flask page for trying pi5la monitor sessions by hand on a Pi: start and
stop a session, watch its bursts arrive on a timeline, and see each burst's
decoded bytes. Monitor mode is the only mode here (D-31); continuous capture and
live listening stay on the `pi5la` command line and `uart-listen`.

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
