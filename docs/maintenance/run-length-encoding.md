# Run-Length Encoding: Encoder Cost and Scaling

## 1. Input Domain and Unit Definition

- **Input unit**: `1` character (split via `FPAT = "."` in `BEGIN` when `type == "encode"`, so `NF` equals the line length $N$ in characters).
- **Valid domain** (`exercises/practice/run-length-encoding/.docs/instructions.md`): variable-length strings drawn from `[A-Za-z ]` (letters `A-Z`, `a-z`, and spaces), with no fixed maximum length.
- **Empty input**: when `NF == 0`, the pattern `NF { @processor() }` does not match, so `encoder()` is skipped and nothing is printed.
- **Single vs repeated characters**: `encoder()` prints `(n == 1 ? "" : n)` followed by `prev`, omitting the count when `n == 1` and writing the decimal run length before the character when `n >= 2`.

## 2. How `encoder()` Works and Algorithmic Cost

In `exercises/practice/run-length-encoding/.meta/example.awk`:

1. **Field splitting (`FPAT = "."`)**: GNU AWK splits the $N$-character record into `$1 .. $NF` in $O(N)$ time and $O(N)$ field storage.
2. **Single-pass loop (`for (i = 1; i <= NF; i++)`)**: executes $N$ iterations with no nested loops.
   - Run continuation (`$i == prev`): increments `n++`.
   - Run boundary (`$i != prev`): flushes the prior run via `printf "%s%s", (n == 1 ? "" : n), prev` (when `i > 1`), then resets `prev = $i` and `n = 1`.
3. **Final flush**: emits the last run with `printf "%s%s\n", (n == 1 ? "" : n), prev`.

Because runs are streamed directly with `printf` rather than accumulated with repeated string concatenation, `encoder()` performs **$O(N)$ work** with **$O(1)$ extra working variables** (`i`, `n`, `prev`).

## 3. Measurement Methodology

- **Benchmark command**: `gawk -f run-length-encoding.awk -v type=encode` executed inside a temporary copy with `.meta/example.awk` substituted for `run-length-encoding.awk`.
- **Input pattern**: repetitions of the 10-character mixed-run pattern `"AABBBCCCC "` (only `[A-Za-z ]`, encoding deterministically to `"2A3B4C "`), exercising both run continuation (`n++`) and run-boundary `printf` flushes (`n = 2, 3, 4` and single-character `' '` with `n = 1`).
- **Selected input sizes**:
  - `N = 0` (`""`, startup and AWK compile baseline where `encoder()` is not invoked)
  - `N = 1,000` (`100` copies of `"AABBBCCCC "`)
  - `N = 10,000` (`1,000` copies of `"AABBBCCCC "`)
  - `N = 100,000` (`10,000` copies of `"AABBBCCCC "`)
- **Repetitions and correctness gate**: `7` identical repetitions per size (`>= 5`) with constant environment and `stdin` payload; every repetition asserts `returncode == 0` and exact output match before recording elapsed wall-clock time via `time.perf_counter()`, then reports the median.

## 4. Measured Results and Startup Separation

Measured via `python3 work/R06-T005/check.py` (GNU Awk 5.4.2, Python 3.14.7, macOS Apple Silicon):

| Input Size (`N` chars) | Role | Repetitions | Expected vs Actual | Median Wall Time | Incremental Over `N = 0` |
|---|---|---|---|---|---|
| `0` | Startup / compile baseline | `7` | Exact match (`0` chars) | `5.305 ms` | `0.000 ms` |
| `1,000` | Small valid input | `7` | Exact match (`700` chars) | `5.771 ms` | `0.466 ms` |
| `10,000` | Medium valid input | `7` | Exact match (`7,000` chars) | `9.284 ms` | `3.979 ms` |
| `100,000` | Large valid input | `7` | Exact match (`70,000` chars) | `47.650 ms` | `42.345 ms` |

*(Exact values from `work/R06-T005/evidence.json`; re-running `python3 work/R06-T005/check.py` refreshes all measurements.)*

- **Startup vs algorithmic work**: At `N = 1,000`, `fork`/`exec` and AWK startup (`5.305 ms`) dominate the `0.466 ms` of encoding work. Subtracting the `N = 0` baseline isolates `FPAT="."` splitting and the `encoder()` loop, which scales linearly (~10.6x incremental time for 10x input from `N = 10,000` to `N = 100,000`).

## 5. Limits of the Conclusion

- Measurements reflect single-record inputs on GNU Awk 5.4.2 (`FPAT = "."` extension). Other AWK implementations without `FPAT` or multi-record streaming inputs are not measured here.
- Subprocess wall-clock timing includes OS scheduling jitter; using 7 repetitions and reporting the median reduces outlier impact, while `N = 0` separates fixed process startup from $O(N)$ algorithmic cost.
