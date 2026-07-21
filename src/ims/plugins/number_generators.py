from base64 import b32encode
from hashlib import sha256

# The year part of a number comes from the BUSINESS year the invoice is
# issued in (context["invoice"]["businessyear_start"]), not from today's
# calendar year. Sequences count per business year; a calendar-year prefix
# (as in gen1) collides annually for any business year not starting Jan 1:
# the Apr-Mar year 2025/26 issues 26-00001 in January, and the next year
# restarts positions and issues 26-00001 again in May. For calendar-aligned
# business years both definitions coincide.
#
# `max` is NOT a limit the engine enforces: it is an informational hint of
# how large the number string grows over the business year (the padded
# generator reaches five digits at 99999; the Fibonacci generator explodes
# by index 25). `start` is likewise not a shared knob - only the Fibonacci
# generator reads it, to begin its series at 5 rather than at the degenerate
# leading 0,1,1,2,3. `seq_of` inverts a generated number back to the
# zero-based position; any client-derived, one-way field in the number
# (the Fibonacci hash) carries no position and is ignored when inverting.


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

    def seq_of(self, number: str) -> int:
        return int(number.rsplit("-", 1)[1]) - 1


class YearBase64Fibonacci:
    id = "7178cf70"
    version = "0.3"
    name = "Year-Base64(Sha256(client))-Fibonacci"
    desc = (
        "Two-digit business year, first 5 chars of base64 encoded hashed client's name, Fibonacci "
        "sequence number (demonstrates non-linear numbering)."
    )
    max = 25
    start = 5
    examples = [
        ("12-UDRKD-233", "BusinessYear(2012) - base64(client) - Fibonacci(13)"),
        ("15-NPVWW-28657", "BusinessYear(2015) - base64(client) - Fibonacci(23)"),
    ]

    @staticmethod
    def _fib(n: int) -> int:
        a, b = 0, 1
        for _ in range(n):
            a, b = b, a + b
        return a

    @staticmethod
    def _fib_index(value: int) -> int:
        """Smallest n with ``_fib(n) == value``; ValueError if ``value`` is not
        a Fibonacci number. The series starts at position ``start`` (= 5),
        where Fibonacci is strictly increasing, so values are unambiguous."""
        a, b = 0, 1
        n = 0
        while a < value:
            a, b = b, a + b
            n += 1
        if a != value:
            raise ValueError(f"{value} is not a Fibonacci number")
        return n

    def gen_nr(self, seq: int, context: dict) -> str:
        year = context["invoice"]["businessyear_start"]
        client_name = context["invoice"]["client"]["name_full"]
        #return f"{year:%y}-{b64}-{self._fib(seq + self.start)}"
        b32 = b32encode(sha256(client_name.encode('utf-8')).digest()).decode()
        return f"{year:%y}-{b32[:5]}-{self._fib(seq + self.start)}"

    def seq_of(self, number: str) -> int:
        return self._fib_index(int(number.rsplit("-", 1)[1])) - self.start

