# Wiresploit

## 1. Create the new `.env` file

Save this as `core/backend/.env`.

```dotenv
WIRESPLOIT_NODES="repi=http://repi:8701,mopi=http://mopi:8701"
ES_URL=http://100.95.111.97:9200
WIRESPLOIT_NODE_TOKEN=wvjGFsMsVZnFwlVGsdaetn148gpHNAWCM0x2JgwDZvo
ES_API_KEY=U3BGMFg2SUJ5MVJtMDItSnUwUTE6ZU1ScHZ1VTNJRFQyVEhWdVNsMWdCUQ==
```

Keep this README within the team. Compose uses its bundled Elasticsearch. `ES_URL` and `ES_API_KEY` apply when running Core outside Compose.

## 2. Open Docker Desktop

Open Docker Desktop and wait until it says the Docker Engine is running.

## 3. Start Core

From the `wiresploit` project root, run:

```bash
docker compose up -d --build
```

Open `http://localhost:8080` on the Core computer or `http://<core-ip>:8080` from another computer.

## 4. Connect a Pi

On the Pi, run from `~/wiresploit-node`. Replace `<core-ip>` with the IP of the teammate running Core.

```bash
CORE_HOST='<core-ip>'
CORE_URL="http://${CORE_HOST}:8000" \
FLUENT_BIT_URL="http://${CORE_HOST}:9880/packets" \
python3 agent/node_agent.py
```

### Example using Bishoy’s Core Mac

```bash
CORE_HOST=100.113.211.125
CORE_URL="http://${CORE_HOST}:8000" \
FLUENT_BIT_URL="http://${CORE_HOST}:9880/packets" \
python3 agent/node_agent.py
```
