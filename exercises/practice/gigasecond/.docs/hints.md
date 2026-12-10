# Hints

## Date and Time Contract

A gigasecond is `10^9` (`1,000,000,000`) seconds. Broken down into whole days and remaining time:

- `1,000,000,000 / 86,400` = `11,574` full days with a remainder of `6,400` seconds
- `6,400` seconds = `1` hour, `46` minutes, `40` seconds (`01:46:40`)

Every input to `gigasecond.awk` is an ISO-8601 UTC date (`YYYY-MM-DD`) or date-time (`YYYY-MM-DDTHH:MM:SS`). When only a date is supplied, the exercise treats it as midnight (`00:00:00`) at the start of that date in UTC:

- Adding `11,574` days plus `01:46:40` to `T00:00:00` explains why every date-only test case produces an output ending in `T01:46:40`.
- GNU AWK's [`mktime(datespec, 1)` and `strftime(format, timestamp, 1)`][time-functions] accept a non-zero third/second UTC flag (`1`) so conversions happen in UTC rather than the host's local timezone or daylight saving rules.

## Walkthrough of the Three Date-Only Cases

1. **`date only specification of time`** (`2011-04-25` -> `2043-01-01T01:46:40`):
   Interpreted as `2011-04-25T00:00:00` UTC. Advancing `11,574` days crosses 8 leap years (`2012`, `2016`, `2020`, `2024`, `2028`, `2032`, `2036`, `2040`), landing on `2043-01-01`, and the remainder shifts midnight to `01:46:40`.

2. **`second test for date only specification of time`** (`1977-06-13` -> `2009-02-19T01:46:40`):
   Interpreted as `1977-06-13T00:00:00` UTC. Advancing `11,574` days crosses 8 leap years (`1980`, `1984`, `1988`, `1992`, `1996`, `2000`, `2004`, `2008`, including the century leap year `2000`), landing on `2009-02-19T01:46:40`.

3. **`third test for date only specification of time`** (`1959-07-19` -> `1991-03-27T01:46:40`):
   Interpreted as `1959-07-19T00:00:00` UTC. This timestamp precedes the Unix epoch (`1970-01-01T00:00:00Z`), so `mktime` returns a negative epoch value before adding `1,000,000,000` seconds reaches `1991-03-27T01:46:40` (crossing 8 leap years from `1960` through `1988`).

## Decision Table

| Test case | Exact input | Expected output | Contract explanation |
|---|---|---|---|
| `date only specification of time` | `2011-04-25` | `2043-01-01T01:46:40` | Date-only input defaults to `00:00:00` UTC; `+11,574` days across 8 leap years plus `01:46:40` reaches `2043-01-01T01:46:40`. |
| `second test for date only specification of time` | `1977-06-13` | `2009-02-19T01:46:40` | Date-only input defaults to `00:00:00` UTC; `+11,574` days across 8 leap years (including `2000`) plus `01:46:40` reaches `2009-02-19T01:46:40`. |
| `third test for date only specification of time` | `1959-07-19` | `1991-03-27T01:46:40` | Date-only pre-1970 input defaults to `00:00:00` UTC (`mktime` negative epoch); `+10^9` seconds (`11,574` days + `01:46:40` across 8 leap years) reaches `1991-03-27T01:46:40`. |

## What the Exercise Leaves Unspecified

The instructions and test suite only specify valid `YYYY-MM-DD` and `YYYY-MM-DDTHH:MM:SS` inputs interpreted in UTC. The exercise does not require or specify:

- Rejecting or coercing malformed, empty, or extra-field inputs, nor any specific error message or non-zero exit code for invalid input.
- Handling explicit timezone suffixes (such as `Z` or `+05:30`), fractional seconds, or leap seconds.
- Supporting dates outside the platform `mktime`/`strftime` range, or prescribing input-record ordering beyond single-line timestamps.

[time-functions]: https://www.gnu.org/software/gawk/manual/html_node/Time-Functions.html
