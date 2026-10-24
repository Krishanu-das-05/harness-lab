"""TLS via the OS trust store (works behind a corporate TLS proxy). Verification is never off."""

from __future__ import annotations

import ssl

import truststore


def make_ssl_context() -> ssl.SSLContext:
    ctx = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    if ctx.verify_mode != ssl.CERT_REQUIRED or not ctx.check_hostname:
        raise RuntimeError("TLS context must verify certificates and hostnames")
    return ctx
