"""HTTP helpers shared by the provider clients and the WSGI surface.

Split into two narrow modules:

* :mod:`gamas.http.provider_errors` — bounded provider error-body reads and
  sanitization, shared by the note-generation transport.
* :mod:`gamas.http.wsgi` — WSGI-level response/request helpers used by the
  web surface.
"""
