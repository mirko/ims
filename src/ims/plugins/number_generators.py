from base64 import b64encode
from datetime import date


class YearPaddedSequence:
    id = "e4a7e4c8"
    version = "0.2"
    name = "Year-Number (incremental, padded)"
    desc = "Two-digit year, dash, zero-padded sequence number."
    max = 99999
    start = 1
    examples = [
        ("15-02342", "Year(2015) - IncrementAndPad(2342)"),
        ("12-00005", "Year(2012) - IncrementAndPad(5)"),
    ]

    def gen_nr(self, seq: int, context: dict) -> str:
        return f"{date.today():%y}-{seq + 1:05d}"


class YearBase64Fibonacci:
    id = "7178cf70"
    version = "0.2"
    name = "Year-Base64(client)-Fibonacci"
    desc = (
        "Two-digit year, base64 of the client name, Fibonacci sequence "
        "number (demonstrates non-linear numbering)."
    )
    max = 25
    start = 5
    examples = [
        ("15-TWlya28gVm9ndA-28657", "Year(2015) - base64(client) - Fibonacci(23)"),
        ("12-Zm9vYmFy-233", "Year(2012) - base64(client) - Fibonacci(13)"),
    ]

    @staticmethod
    def _fib(n: int) -> int:
        a, b = 0, 1
        for _ in range(n):
            a, b = b, a + b
        return a

    def gen_nr(self, seq: int, context: dict) -> str:
        client_name = context["invoice"]["client"]["name_full"]
        b64 = b64encode(client_name.encode("utf-8")).decode("ascii").rstrip("=")
        return f"{date.today():%y}-{b64}-{self._fib(seq + self.start)}"
