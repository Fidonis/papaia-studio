"""Static content server for immutable app bundles on a separate origin.

The app-host serves ``/a/<tenant>/<digest>/<path>`` from the read-only bundle
store with the security headers of spec section 3, refuses everything it does
not explicitly allow, and stops serving killed releases. See README.md and
``docs/architecture/spec.md``.
"""

__all__ = ["__version__"]

__version__ = "0.2.0"
