# Certificate assets and verification URLs

Place the approved image files at these paths before issuing PDFs, or configure
the corresponding absolute paths with `CERTIFICATE_LOGO_PATH` and
`CERTIFICATE_SIGNATURE_PATH`:

- `static/certificates/nimma_guru_logo.png`
- `static/certificates/authorized_signature.jpg`

The PDF generator verifies both paths at generation time, preserves each
image's aspect ratio, and fails with a configuration error if either asset is
missing. Existing PDF files are refreshed when generated or downloaded after a
certificate design update.

Set `CERTIFICATE_PUBLIC_BASE_URL` to the public base URL of the Django site. In
production it must be an HTTPS URL with a public hostname; certificate PDF
generation will fail rather than encode localhost, a private IP, or a local
file URL. Do not copy the example URL from this document as a deployment value.

For local testing, `127.0.0.1` refers to the computer running Django, not the
phone. To scan a locally generated QR code, connect the phone and computer to
the same Wi-Fi network, set `CERTIFICATE_PUBLIC_BASE_URL` to the computer's
reachable LAN address (for example, `http://192.168.1.25:8000`), allow that host
in `ALLOWED_HOSTS`, run Django bound to `0.0.0.0`, and allow the server port
through the computer's firewall. Replace the sample LAN address with the
computer's actual address. Alternatively, scan a PDF generated with the
deployed HTTPS domain. A successful local test-client request does not verify
external network access or phone scanning.
