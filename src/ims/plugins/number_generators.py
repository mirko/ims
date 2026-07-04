from base64 import b64encode

# The year part of a number comes from the BUSINESS year the invoice is
# issued in (context["invoice"]["businessyear_start"]), not from today's
# calendar year. Sequences count per business year; a calendar-year prefix
# (as in gen1) collides annually for any business year not starting Jan 1:
# the Apr-Mar year 2025/26 issues 26-00001 in January, and the next year
# restarts positions and issues 26-00001 again in May. For calendar-aligned
# business years both definitions coincide.


class YearPaddedSequence:
    id = "e4a7e4c8"
    version = "0.3"
    name = "Year-Number (incremental, padded)"
    desc = "Two-digit business year, dash, zero-padded sequence number."
    max = 99999
    start = 1
    examples = [
        ("15-02342", "BusinessYear(2015) - IncrementAndPad(2342)"),
        ("12-00005", "BusinessYear(2012) - IncrementAndPad(5)"),
    ]

    def gen_nr(self, seq: int, context: dict) -> str:
        year = context["invoice"]["businessyear_start"]
        return f"{year:%y}-{seq + 1:05d}"


class YearBase64Fibonacci:
    id = "7178cf70"
    version = "0.3"
    name = "Year-Base64(client)-Fibonacci"
    desc = (
        "Two-digit business year, base64 of the client name, Fibonacci "
        "sequence number (demonstrates non-linear numbering)."
    )
    max = 25
    start = 5
    examples = [
        ("15-TWlya28gVm9ndA-28657", "BusinessYear(2015) - base64(client) - Fibonacci(23)"),
        ("12-Zm9vYmFy-233", "BusinessYear(2012) - base64(client) - Fibonacci(13)"),
    ]

    @staticmethod
    def _fib(n: int) -> int:
        a, b = 0, 1
        for _ in range(n):
            a, b = b, a + b
        return a

    def gen_nr(self, seq: int, context: dict) -> str:
        year = context["invoice"]["businessyear_start"]
        client_name = context["invoice"]["client"]["name_full"]
        b64 = b64encode(client_name.encode("utf-8")).decode("ascii").rstrip("=")
        return f"{year:%y}-{b64}-{self._fib(seq + self.start)}"
