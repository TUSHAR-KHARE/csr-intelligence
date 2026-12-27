"""Explicit opt-in Render entry point; the local launcher remains unchanged."""
import os
import re

from src.web import create_app


def create_render_app():
    if os.environ.get('CSR_PUBLIC_MODE') != '1':
        raise RuntimeError('Render requires explicit CSR_PUBLIC_MODE=1')
    host = os.environ.get('RENDER_EXTERNAL_HOSTNAME', '')
    if not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.onrender\.com', host):
        raise RuntimeError('Expected the exact Render-managed public hostname')
    # HTTPS terminates at Render. Use a fixed origin, never forwarded client headers,
    # for security decisions. No ProxyFix, host wildcard or client-IP rewriting.
    return create_app({'TRUSTED_HOSTS': [host], 'PUBLIC_ORIGIN': 'https://' + host})


app = create_render_app()
