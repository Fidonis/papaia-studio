"""Pure domain library for papaia Studio governance rules.

Covers data classes, the app manifest, canonical scopes, principals and
qualification, presets, risk tiers, effective-rights evaluation, capability
diffs, separation of duties, the bundle check pipeline, user-facing messages,
governance-trail hash chaining and pseudonymisation. It performs no network
or database I/O so that every service and the CLI evaluate policy
identically. The public API is listed in ``packages/core/README.md``.

Part of papaia Studio. See ``docs/architecture/spec.md`` for the binding specification.
"""

__all__ = ["__version__"]

__version__ = "0.2.0"
