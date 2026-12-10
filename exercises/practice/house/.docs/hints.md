# Hints

## General

- Each verse begins with `"This is "` and embeds phrases from verse `n` down to verse `1`, separated by a single space and ending with a period (`"."`).
- Watch the linking words at the end of each clause when chaining into the next phrase:
  - Test titles abbreviate the subject (for example, `verse two - the malt that lay` or `verse six - the cow with the crumpled horn`), but the full verse requires the linking words (`"that lay in"` before `"the house that Jack built"`, `"that tossed"` before `"the dog..."`).
  - Verse numbers `start` and `end` are 1-based (`1..12`), so check for off-by-one boundaries when indexing into a phrase list or formatting the final period.

## Diagnostic Check

To quickly isolate a missing linking word or off-by-one separator without running the full rhyme, check verse 2 alone:

```sh
gawk -f house.awk -v start=2 -v end=2
```

Expected output:

```text
This is the malt that lay in the house that Jack built.
```
