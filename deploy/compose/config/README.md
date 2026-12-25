# Local configuration (standalone Compose stack)

Config-as-code for `papaia-studio admin apply -f deploy/compose/config`: the demo connector with
synthetic data. The control plane does not read these files itself. A new connector waits for a
second administrator; run the command again after the approval, and it adds the functions.
The role mapping of the development realm is a gateway setting in `.env`.

[`../../config-examples/`](../../config-examples/) is the starting point for production
(connectors, data sources, data views, LLM catalog).
