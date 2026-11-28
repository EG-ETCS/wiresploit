# node_config

`node/lib/node_config.py`: finds the Node root folder and loads `node.conf`.
Used by `sr2es.py` and the capture test page. Node settings include the Fluent
Bit HTTP input URL, with environment variables overriding `node.conf` values.

::: node_config
