"""Secure connections (HTTPS) of BankTools: Claude API and GitHub updates. Always verified."""
from __future__ import annotations


def ssl_context():
    """Certificates for HTTPS (the connection is ALWAYS verified):
    1) the computer's own certificates (truststore: macOS Keychain / Windows store; also works
       in company networks with their own certificates),
    2) the official certificate bundle (certifi) - fixes python.org Python on a Mac,
    3) Python's default."""
    import ssl
    try:
        import truststore
        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:
        pass
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()
