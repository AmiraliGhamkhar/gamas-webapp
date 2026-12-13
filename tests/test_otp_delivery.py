"""One-time-code delivery providers: configuration, retry, redaction, integration.

Unit tests cover configuration validation, controlled retry, delivery status
and error redaction for every provider. The integration tests speak real SMTP
and real HTTP against local servers, exercising :class:`SmtpOtpSender` through
:mod:`smtplib` and :class:`HttpJsonOtpSender` through :mod:`urllib` end to end
— the same code paths a production relay or JSON API will hit. Live provider
credentials are not available in CI; operators must still complete one
staging delivery with their real provider (see docs/CONFIGURATION.md).
"""

from __future__ import annotations

import json
import os
import smtplib
import threading
import unittest
import urllib.error
import urllib.request
from email import message_from_bytes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import StreamRequestHandler, ThreadingTCPServer
from unittest import mock

from gamas.otp_delivery import (
    CODE_TTL_MINUTES,
    DELIVERED,
    DevOutboxSender,
    HttpJsonOtpSender,
    OtpConfigError,
    PERMANENT_FAILURE,
    REJECTED,
    SmtpOtpSender,
    otp_sender_from_env,
)
from gamas import web_auth

# The delivered message advertises the same lifetime the verifier enforces.
assert CODE_TTL_MINUTES * 60 == web_auth.OTP_TTL_SECONDS


class _SmtpHandler(StreamRequestHandler):
    """Just enough ESMTP to receive one message (no TLS, no auth)."""

    def handle(self) -> None:
        server = self.server
        server.assert_lock = getattr(server, "assert_lock", threading.Lock())
        self.wfile.write(b"220 test ESMTP\r\n")
        in_data = False
        data_lines: list[bytes] = []
        while True:
            raw = self.rfile.readline()
            if not raw:
                break
            if in_data:
                if raw in (b".\r\n", b".\n"):
                    in_data = False
                    with server.assert_lock:
                        server.messages.append(b"".join(data_lines))
                    self.wfile.write(b"250 OK\r\n")
                else:
                    data_lines.append(raw.lstrip(b"."))
                continue
            command = raw.decode("ascii", "replace").strip().upper()
            if command.startswith("EHLO"):
                self.wfile.write(b"250-test\r\n250 OK\r\n")
            elif command.startswith("HELO"):
                self.wfile.write(b"250 OK\r\n")
            elif command.startswith("MAIL") or command.startswith("RCPT"):
                self.wfile.write(b"250 OK\r\n")
            elif command.startswith("DATA"):
                in_data = True
                data_lines = []
                self.wfile.write(b"354 End data with <CR><LF>.<CR><LF>\r\n")
            elif command.startswith("RSET") or command.startswith("NOOP"):
                self.wfile.write(b"250 OK\r\n")
            elif command.startswith("QUIT"):
                self.wfile.write(b"221 Bye\r\n")
                break
            else:
                self.wfile.write(b"500 Error\r\n")


class MiniSmtpServer(ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _SmtpHandler)
        self.messages: list[bytes] = []


class _JsonHandler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        server = self.server
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        with server.assert_lock:
            server.requests.append(
                {
                    "body": body,
                    "authorization": self.headers.get("Authorization"),
                    "custom": self.headers.get("X-API-Key"),
                }
            )
            status = server.statuses.pop(0) if server.statuses else 200
        if status == 200:
            payload = b"{}"
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        else:
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.end_headers()

    def log_message(self, *args) -> None:  # keep test output clean
        pass


class MiniHttpServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _JsonHandler)
        self.requests: list[dict] = []
        self.statuses: list[int] = []
        self.assert_lock = threading.Lock()


class SmtpSenderTests(unittest.TestCase):
    # ---------------------------------------------------------- validation
    def test_configuration_validation_names_the_problem(self) -> None:
        with self.assertRaises(OtpConfigError):
            SmtpOtpSender(host="", from_addr="a@b.co")
        with self.assertRaises(OtpConfigError):
            SmtpOtpSender(host="mail.example.com", from_addr="a@b.co", port=0)
        with self.assertRaises(OtpConfigError):
            SmtpOtpSender(host="mail.example.com", from_addr="not-an-email")
        with self.assertRaises(OtpConfigError):
            SmtpOtpSender(
                host="mail.example.com",
                from_addr="a@b.co",
                starttls=True,
                use_ssl=True,
            )
        with self.assertRaises(OtpConfigError):
            SmtpOtpSender(host="mail.example.com", from_addr="a@b.co", timeout=500)
        with self.assertRaises(OtpConfigError):
            SmtpOtpSender(host="mail.example.com", from_addr="a@b.co", max_attempts=9)
        with self.assertRaises(OtpConfigError):
            SmtpOtpSender(
                host="mail.example.com", from_addr="a@b.co", username="user"
            )

    # ------------------------------------------------------------- retry
    def test_transient_failures_are_retried_then_delivered(self) -> None:
        calls: list[int] = []

        class FlakySMTP:
            def __init__(self, host, port, timeout=None):
                calls.append(1)

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def ehlo(self):
                pass

            def send_message(self, message):
                if len(calls) < 3:
                    raise smtplib.SMTPServerDisconnected("connection lost")

        sender = SmtpOtpSender(
            host="mail.example.com",
            from_addr="a@b.co",
            starttls=False,
            max_attempts=3,
            smtp_factory=FlakySMTP,
            sleep=lambda _s: None,
        )
        self.assertTrue(
            sender.send(to_email="u@x.co", purpose="password_reset", code="123456")
        )
        self.assertEqual(len(calls), 3)
        self.assertEqual(sender.last_status.outcome, DELIVERED)

    def test_permanent_rejection_is_not_retried(self) -> None:
        attempts: list[int] = []

        class RefusingSMTP:
            def __init__(self, host, port, timeout=None):
                attempts.append(1)

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def ehlo(self):
                pass

            def send_message(self, message):
                raise smtplib.SMTPRecipientsRefused({"u@x.co": (550, b"no such user")})

        sender = SmtpOtpSender(
            host="mail.example.com",
            from_addr="a@b.co",
            starttls=False,
            max_attempts=3,
            smtp_factory=RefusingSMTP,
            sleep=lambda _s: None,
        )
        self.assertFalse(
            sender.send(to_email="u@x.co", purpose="password_reset", code="123456")
        )
        self.assertEqual(len(attempts), 1)
        self.assertEqual(sender.last_status.outcome, REJECTED)

    def test_retries_exhausted_reports_permanent_failure(self) -> None:
        class DeadSMTP:
            def __init__(self, host, port, timeout=None):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def ehlo(self):
                raise TimeoutError("timed out")

        sender = SmtpOtpSender(
            host="mail.example.com",
            from_addr="a@b.co",
            starttls=False,
            max_attempts=2,
            smtp_factory=DeadSMTP,
            sleep=lambda _s: None,
        )
        self.assertFalse(
            sender.send(to_email="u@x.co", purpose="password_reset", code="654321")
        )
        self.assertEqual(sender.last_status.outcome, PERMANENT_FAILURE)

    # ----------------------------------------------------------- redaction
    def test_failures_never_echo_the_code_or_credentials(self) -> None:
        class ExplodingSMTP:
            def __init__(self, host, port, timeout=None):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def ehlo(self):
                pass

            def login(self, user, password):
                raise smtplib.SMTPAuthenticationError(
                    535, b"bad credentials for " + password.encode()
                )

        sender = SmtpOtpSender(
            host="mail.example.com",
            from_addr="a@b.co",
            starttls=False,
            username="user",
            password="super-secret-pass",
            max_attempts=1,
            smtp_factory=ExplodingSMTP,
            sleep=lambda _s: None,
        )
        self.assertFalse(
            sender.send(to_email="u@x.co", purpose="password_reset", code="918273")
        )
        detail = sender.last_status.detail or ""
        self.assertNotIn("918273", detail)
        self.assertNotIn("super-secret-pass", detail)

    def test_starttls_login_and_timeout_are_wired(self) -> None:
        seen: dict[str, object] = {}

        class RecordingSMTP:
            def __init__(self, host, port, timeout=None):
                seen["host"] = host
                seen["port"] = port
                seen["timeout"] = timeout

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def ehlo(self):
                seen["ehlo"] = seen.get("ehlo", 0) + 1

            def starttls(self, context=None):
                seen["starttls"] = context is not None

            def login(self, user, password):
                seen["login"] = (user, password)

            def send_message(self, message):
                seen["message"] = message

        sender = SmtpOtpSender(
            host="mail.example.com",
            port=2525,
            from_addr="Gamas <a@b.co>",
            username="user",
            password="pass",
            timeout=7.5,
            smtp_factory=RecordingSMTP,
        )
        self.assertTrue(
            sender.send(to_email="u@x.co", purpose="email_verification", code="111222")
        )
        self.assertEqual(seen["host"], "mail.example.com")
        self.assertEqual(seen["port"], 2525)
        self.assertEqual(seen["timeout"], 7.5)
        self.assertEqual(seen["ehlo"], 2)  # before and after STARTTLS
        self.assertTrue(seen["starttls"])
        self.assertEqual(seen["login"], ("user", "pass"))
        message = seen["message"]
        self.assertEqual(message["To"], "u@x.co")
        self.assertEqual(message["Subject"], "Verify your Gamas email")

    # -------------------------------------------------------- integration
    def test_delivers_through_a_real_smtp_server(self) -> None:
        server = MiniSmtpServer()
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            sender = SmtpOtpSender(
                host="127.0.0.1",
                port=server.server_address[1],
                from_addr="Gamas <no-reply@gamas.example>",
                starttls=False,
                max_attempts=1,
            )
            self.assertTrue(
                sender.send(
                    to_email="sara@example.com",
                    purpose="password_reset",
                    code="424242",
                )
            )
            self.assertEqual(sender.last_status.outcome, DELIVERED)
        finally:
            server.shutdown()
            thread.join(timeout=5)
        self.assertEqual(len(server.messages), 1)
        message = message_from_bytes(server.messages[0])
        self.assertEqual(message["To"], "sara@example.com")
        self.assertEqual(message["Subject"], "Your Gamas password reset code")
        self.assertIn("424242", message.get_payload(decode=True).decode("utf-8"))
        self.assertIn(f"valid for {CODE_TTL_MINUTES} minutes", message.get_payload(decode=True).decode("utf-8"))


class HttpJsonSenderTests(unittest.TestCase):
    def test_configuration_validation(self) -> None:
        with self.assertRaises(OtpConfigError):
            HttpJsonOtpSender(url="ftp://x/y", api_key="k")
        with self.assertRaises(OtpConfigError):
            HttpJsonOtpSender(url="http://api.example.com/send", api_key="k")
        with self.assertRaises(OtpConfigError):
            HttpJsonOtpSender(url="https://api.example.com/send", api_key="")
        with self.assertRaises(OtpConfigError):
            HttpJsonOtpSender(
                url="https://api.example.com/send", api_key="k", template="{oops"
            )
        with self.assertRaises(OtpConfigError):
            HttpJsonOtpSender(
                url="https://api.example.com/send", api_key="k", max_attempts=9
            )

    def test_template_substitution_escapes_json_values(self) -> None:
        recorded: dict[str, object] = {}

        def opener(request, timeout=None):
            recorded["body"] = request.data
            recorded["auth"] = request.get_header("Authorization")

            class Response:
                status = 200

                def __enter__(self):
                    return self

                def __exit__(self, *exc):
                    return False

            return Response()

        sender = HttpJsonOtpSender(
            url="http://127.0.0.1:9/x",
            api_key="secret-key",
            from_addr="Gamas <a@b.co>",
            template=(
                '{"from": "{from}", "to": ["{to}"], "subject": "{subject}",'
                ' "text": "{text}", "tag": "{purpose}"}'
            ),
            opener=opener,
        )
        self.assertTrue(
            sender.send(to_email="u@x.co", purpose="password_reset", code="777888")
        )
        payload = json.loads(recorded["body"].decode("utf-8"))
        self.assertEqual(payload["from"], "Gamas <a@b.co>")
        self.assertEqual(payload["to"], ["u@x.co"])
        self.assertEqual(payload["tag"], "password_reset")
        self.assertIn("777888", payload["text"])
        # Newlines and quotes in substituted values must survive JSON encoding.
        self.assertIn("\n", payload["text"])
        self.assertEqual(recorded["auth"], "Bearer secret-key")

    def test_4xx_is_permanent_and_5xx_is_retried(self) -> None:
        statuses = iter([500, 200])
        calls: list[int] = []

        def opener(request, timeout=None):
            calls.append(1)
            code = next(statuses)
            if code >= 400:
                raise urllib.error.HTTPError(
                    "http://127.0.0.1:9/x", code, "err", {}, None
                )

            class Response:
                status = code

                def __enter__(self):
                    return self

                def __exit__(self, *exc):
                    return False

            return Response()

        sender = HttpJsonOtpSender(
            url="http://127.0.0.1:9/x",
            api_key="k",
            max_attempts=3,
            opener=opener,
            sleep=lambda _s: None,
        )
        self.assertTrue(
            sender.send(to_email="u@x.co", purpose="password_reset", code="121212")
        )
        self.assertEqual(len(calls), 2)

        calls.clear()

        def reject(request, timeout=None):
            calls.append(1)
            raise urllib.error.HTTPError(
                "http://127.0.0.1:9/x", 422, "err", {}, None
            )

        sender = HttpJsonOtpSender(
            url="http://127.0.0.1:9/x",
            api_key="k",
            max_attempts=3,
            opener=reject,
            sleep=lambda _s: None,
        )
        self.assertFalse(
            sender.send(to_email="u@x.co", purpose="password_reset", code="121212")
        )
        self.assertEqual(len(calls), 1)
        self.assertEqual(sender.last_status.outcome, REJECTED)

    def test_api_key_and_code_never_appear_in_status(self) -> None:
        def opener(request, timeout=None):
            import urllib.error

            raise urllib.error.URLError("connect refused for key-holder")

        sender = HttpJsonOtpSender(
            url="http://127.0.0.1:9/x",
            api_key="live_secret_key_1",
            max_attempts=1,
            opener=opener,
            sleep=lambda _s: None,
        )
        self.assertFalse(
            sender.send(to_email="u@x.co", purpose="password_reset", code="555666")
        )
        detail = sender.last_status.detail or ""
        self.assertNotIn("live_secret_key_1", detail)
        self.assertNotIn("555666", detail)
        self.assertEqual(sender.last_status.outcome, PERMANENT_FAILURE)

    # -------------------------------------------------------- integration
    def test_delivers_through_a_real_http_server(self) -> None:
        server = MiniHttpServer()
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        try:
            sender = HttpJsonOtpSender(
                url=f"http://127.0.0.1:{port}/send",
                api_key="live-key",
                template=(
                    '{"from": "{from}", "to": "{to}", "subject": "{subject}",'
                    ' "text": "{text}"}'
                ),
                from_addr="Gamas <no-reply@gamas.example>",
                max_attempts=1,
                # The default opener (urllib.request.urlopen) honours
                # HTTP(S)_PROXY from the environment, which would route this
                # loopback request through a developer's or CI runner's proxy.
                # An explicit no-proxy opener keeps the test hermetic without
                # touching production behaviour.
                opener=urllib.request.build_opener(urllib.request.ProxyHandler({})).open,
            )
            self.assertTrue(
                sender.send(
                    to_email="sara@example.com",
                    purpose="email_verification",
                    code="909090",
                )
            )
            self.assertEqual(sender.last_status.outcome, DELIVERED)
        finally:
            server.shutdown()
            thread.join(timeout=5)
        self.assertEqual(len(server.requests), 1)
        payload = json.loads(server.requests[0]["body"].decode("utf-8"))
        self.assertEqual(payload["to"], "sara@example.com")
        self.assertIn("909090", payload["text"])
        self.assertEqual(server.requests[0]["authorization"], "Bearer live-key")


class EnvConfigurationTests(unittest.TestCase):
    def _env(self, **values: str):
        return mock.patch.dict(os.environ, values, clear=True)

    def test_absent_configuration_means_no_provider(self) -> None:
        with self._env():
            self.assertIsNone(otp_sender_from_env())

    def test_auto_prefers_smtp_then_http_then_outbox(self) -> None:
        with self._env(GAMAS_OTP_SMTP_HOST="mail.example.com", GAMAS_OTP_SMTP_FROM="a@b.co"):
            self.assertIsInstance(otp_sender_from_env(), SmtpOtpSender)
        with self._env(GAMAS_OTP_HTTP_URL="https://api.example.com/send", GAMAS_OTP_HTTP_API_KEY="k"):
            self.assertIsInstance(otp_sender_from_env(), HttpJsonOtpSender)
        with self._env(GAMAS_OTP_OUTBOX_DIR="/tmp/otp-outbox"):
            self.assertIsInstance(otp_sender_from_env(), DevOutboxSender)

    def test_explicit_provider_is_honored(self) -> None:
        with self._env(
            GAMAS_OTP_PROVIDER="http",
            GAMAS_OTP_HTTP_URL="https://api.example.com/send",
            GAMAS_OTP_HTTP_API_KEY="k",
            GAMAS_OTP_SMTP_HOST="mail.example.com",
            GAMAS_OTP_SMTP_FROM="a@b.co",
        ):
            self.assertIsInstance(otp_sender_from_env(), HttpJsonOtpSender)

    def test_invalid_provider_is_rejected(self) -> None:
        with self._env(GAMAS_OTP_PROVIDER="carrier-pigeon"):
            with self.assertRaises(OtpConfigError):
                otp_sender_from_env()

    def test_incomplete_smtp_configuration_fails_fast_naming_variables(self) -> None:
        with self._env(GAMAS_OTP_PROVIDER="smtp"):
            with self.assertRaisesRegex(OtpConfigError, "GAMAS_OTP_SMTP_HOST"):
                otp_sender_from_env()
        with self._env(
            GAMAS_OTP_PROVIDER="smtp",
            GAMAS_OTP_SMTP_HOST="mail.example.com",
            GAMAS_OTP_SMTP_USER="user",
        ):
            with self.assertRaisesRegex(OtpConfigError, "GAMAS_OTP_SMTP_PASSWORD"):
                otp_sender_from_env()
        with self._env(
            GAMAS_OTP_PROVIDER="smtp",
            GAMAS_OTP_SMTP_HOST="mail.example.com",
        ):
            with self.assertRaisesRegex(OtpConfigError, "GAMAS_OTP_SMTP_FROM"):
                otp_sender_from_env()
        with self._env(
            GAMAS_OTP_PROVIDER="smtp",
            GAMAS_OTP_SMTP_HOST="mail.example.com",
            GAMAS_OTP_SMTP_FROM="a@b.co",
            GAMAS_OTP_SMTP_PORT="not-a-port",
        ):
            with self.assertRaisesRegex(OtpConfigError, "GAMAS_OTP_SMTP_PORT"):
                otp_sender_from_env()

    def test_incomplete_http_configuration_fails_fast_naming_variables(self) -> None:
        with self._env(GAMAS_OTP_PROVIDER="http", GAMAS_OTP_HTTP_URL="https://x/y"):
            with self.assertRaisesRegex(OtpConfigError, "GAMAS_OTP_HTTP_API_KEY"):
                otp_sender_from_env()

    def test_development_outbox_is_refused_in_production(self) -> None:
        with self._env(
            GAMAS_ENV="production",
            GAMAS_OTP_OUTBOX_DIR="/tmp/otp-outbox",
        ):
            with self.assertRaisesRegex(OtpConfigError, "production"):
                otp_sender_from_env()
        # The same configuration is fine outside production.
        with self._env(GAMAS_ENV="development", GAMAS_OTP_OUTBOX_DIR="/tmp/otp-outbox"):
            self.assertIsInstance(otp_sender_from_env(), DevOutboxSender)

    def test_outbox_provider_without_directory_is_rejected(self) -> None:
        with self._env(GAMAS_OTP_PROVIDER="outbox"):
            with self.assertRaisesRegex(OtpConfigError, "GAMAS_OTP_OUTBOX_DIR"):
                otp_sender_from_env()

    def test_error_messages_never_contain_secrets(self) -> None:
        with self._env(
            GAMAS_OTP_PROVIDER="smtp",
            GAMAS_OTP_SMTP_HOST="mail.example.com",
            GAMAS_OTP_SMTP_FROM="a@b.co",
            GAMAS_OTP_SMTP_PORT="70000",
        ):
            try:
                otp_sender_from_env()
            except OtpConfigError as exc:
                self.assertNotIn("70000", str(exc))  # values stay out of messages
            else:
                self.fail("expected OtpConfigError")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
