# Hints

## Record and Field Splitting

- Each test invokes `gawk` with a single input line containing two space-separated coordinates, `x` and `y` (for example `-9 9`, `0 10`, or `-5 0`).
- Because AWK splits each record on [the default field separator][field-sep] (`FS = " "`) and executes a patternless `{ ... }` action once per record, `$1` holds `x` and `$2` holds `y` without needing a `BEGIN` block or `split()`.
- Using `$1` and `$2` in arithmetic expressions implicitly [coerces them to numbers][str-to-num].

## Standalone Micro-Example

With default `FS = " "`, AWK strips leading and trailing spaces and collapses runs of whitespace into a single separator:

```awk
# Default FS = " " trims leading/trailing spaces and collapses whitespace runs
{
    printf "NF=%d x=[%s] y=[%s] sum=%g\n", NF, $1, $2, $1 + $2
}
```

Running this on `"  3  -4 "` outputs:

```text
NF=2 x=[3] y=[-4] sum=-1
```

## Pitfall: Regex `FS = "[ ]"` vs Default `FS = " "`

A learner might assume setting `FS = "[ ]"` in `BEGIN` behaves identically to default `FS = " "`, and still expect `$1` to be `3` and `$2` to be `-4`:

```awk
# Setting FS to a regex like "[ ]" disables AWK's special whitespace mode
BEGIN { FS = "[ ]" }
{
    printf "NF=%d x=[%s] y=[%s] sum=%g\n", NF, $1, $2, $1 + $2
}
```

Running this on the same input `"  3  -4 "` outputs:

```text
NF=6 x=[] y=[] sum=0
```

**Why the outcomes differ**: When `FS` is a regular expression such as `[ ]`, AWK splits at each matching space character. Unlike the special default `FS = " "`, this does not automatically collapse leading, repeated, and trailing spaces. As a result, `"  3  -4 "` produces empty leading fields (`$1 = ""`, `$2 = ""`) that silently coerce to `0` in arithmetic (`$1 + $2 == 0`).

**Takeaway**: Leave `FS` at its default `" "` for whitespace-delimited coordinates, and remember that non-numeric or empty fields coerce silently to `0` in arithmetic.

[field-sep]: https://www.gnu.org/software/gawk/manual/html_node/Field-Separators.html
[str-to-num]: https://www.gnu.org/software/gawk/manual/html_node/Strings-And-Numbers.html
