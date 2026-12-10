# Hints

## General

- Normalize the input first: convert letters to lowercase, keep digits `0`–`9` unchanged, and discard spaces and punctuation before mapping characters.
- When `direction == "encode"`, group the transformed characters into space-separated blocks of 5 characters; when `direction == "decode"`, emit the transformed characters without spaces.

## Approach Selection

Two common AWK representations implement the Atbash mapping:

1. **Lookup table with `FPAT` field splitting**
   - Precompute a 36-entry associative array in `BEGIN` mapping `"a"`..`"z"` to `"z"`..`"a"` and `"0"`..`"9"` to themselves, set `FPAT = "[[:alpha:][:digit:]]"` with `OFS = ""`, lowercase `$0`, and map each `$i`.
   - **Trade-off**: Easy to adapt to arbitrary substitution keys and avoids AWK extensions, at the cost of storing both the lookup array and `$1..$NF` fields before slicing 5-character blocks in a second loop.
2. **Codepoint arithmetic with streaming output (`@load "ordchr"`)**
   - Strip non-alphanumeric characters on a string with `gsub(/[^a-z0-9]/, "", line)`, compute the mirrored letter directly via `chr(ord("a") + ord("z") - ord(ch))` for `[a-z]`, and emit spaces before every 5th output character while encoding (`i > 1 && (i - 1) % 5 == 0`).
   - **Trade-off**: Eliminates the lookup table, `FPAT` field array, and second grouping pass, but still requires `O(N)` additional memory to store the normalized input in `line` (not `O(1)` total memory), and requires GNU AWK's `ordchr` extension with contiguous ASCII lowercase letters `a`–`z`.

## Worked Example

Encoding `"OMG"`:

1. Lowercase and filter non-alphanumeric characters: `"OMG"` -> `"omg"`.
2. Transform each letter (position `0`-based from `'a'` reflects to `25 - pos`, or `ord("a") + ord("z") - ord(ch)`):
   - `'o'` (index `14`) -> `'l'` (index `11`)
   - `'m'` (index `12`) -> `'n'` (index `13`)
   - `'g'` (index `6`) -> `'t'` (index `19`)
3. Length is `3` (`<= 5`), so no group space is inserted; result is `"lnt"`.

For a longer input such as `"Testing,1 2 3"`:

- Normalized input: `testing123`
- Atbash output: `gvhgrmt123`
- Grouped output: `gvhgr mt123`
