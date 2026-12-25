"""Shared Python HTTP helper that refuses redirects before following them."""

from urllib.request import HTTPRedirectHandler, Request, build_opener


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = build_opener(_NoRedirect)


def open_no_redirect(url, timeout=8, headers=None):
    target = Request(url, headers=headers) if headers else url
    return _OPENER.open(target, timeout=timeout)
