"""MCP server with synthetic data for previews, reviews and training.

Serves deterministic data of a fictional company over Streamable HTTP and
validates gateway STS tokens (audience, app binding, per-tool scope). See
README.md and ``docs/connectors/conformance.md``.
"""

__all__ = ["__version__"]

__version__ = "0.2.0"
