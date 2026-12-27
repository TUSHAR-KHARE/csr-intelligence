"""No forwarding-header trust is needed for the fixed Render HTTPS origin."""
# No client-supplied X-Forwarded-* or WSGI-routing headers are trusted, including
# requests arriving over loopback. Render supplies the real Host header.
forwarded_allow_ips = ''
forwarder_headers = []
