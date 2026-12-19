# Wiresploit

## 1. Create the new `.env` file

Save this as `core/backend/.env`.

```dotenv
WIRESPLOIT_MDNS=on
```


## 2. Open Docker Desktop

Open Docker Desktop and wait until it says the Docker Engine is running.

## 3. Start Core

From the `wiresploit` project root, run:

```bash
docker compose up -d --build
```

Open `http://localhost:8080` on the Core computer or `http://<core-ip>:8080` from another computer.

## 4. Connect a Pi

```bash
python3 ~/wiresploit-node/agent/node_agent.py
```

## 5. Pi IDs

```bash
mopi : SFIFH-HV2GL
repi : DUDER-6OJZQ
```
