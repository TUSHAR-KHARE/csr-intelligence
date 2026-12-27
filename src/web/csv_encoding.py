"""Conservative detection for the protected reader's existing encoding allowlist."""
import codecs
import re

from ..ingestion.readers import _decode
from ..ingestion.models import IngestionError


class EncodingChoiceRequired(ValueError):
    """A sanitized request for an explicit source encoding, never a guessed repair."""


def _clean(text):
    return not any((ord(char) < 32 and char not in '\t\r\n') or 127 <= ord(char) <= 159
                   or char == '\ufffd' for char in text)


def detect_csv_encoding(payload, explicit=None):
    if explicit:
        try:
            text, encoding = _decode(payload, explicit)
        except IngestionError as error:
            raise EncodingChoiceRequired() from error
        if not _clean(text):
            raise EncodingChoiceRequired()
        return encoding

    # A BOM is authoritative. Never reinterpret a damaged BOM-bearing file as CP1252.
    if payload.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE, codecs.BOM_UTF8)):
        candidates = ['utf-16' if payload.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)) else 'utf-8-sig']
    elif b'\x00' in payload:
        # BOM-less UTF-16 must have readable ASCII CSV headers in exactly one byte order.
        candidates = ['utf-16-le', 'utf-16-be']
    else:
        candidates = ['utf-8-sig', 'cp1252']
    for encoding in candidates:
        try:
            text, encoding = _decode(payload, encoding)
        except IngestionError:
            continue
        if not _clean(text):
            if encoding in {'utf-8','utf-8-sig'}:
                raise EncodingChoiceRequired()
            continue
        if encoding.startswith('utf-16') and not re.search(r'Billing\s+Date', text.splitlines()[0] if text else '', re.I):
            continue
        # These lead characters commonly indicate misdecoded/truncated UTF-8.
        # Ask the owner rather than repair text or silently merge altered names.
        if re.search(r'[\u00c3\u00c2\u00e2\u00f0]', text):
            raise EncodingChoiceRequired()
        return encoding
    raise EncodingChoiceRequired()
