# Files from the specification

Copied unchanged from [home-mandate/spec](https://github.com/home-mandate/spec) at the tag
`v0.2.0` (commit `3dbd43f79ecb91725a3fa13da0926813adaa7857`), at the same paths. Apache 2.0,
like the rest of that repository except the specification text.

- `conformance/digest-v0.json`: the digest cases of the class `evaluator`.
- `conformance/invalid-v0.json`: the invalid mandates of the class `evaluator`.
- `examples/` and `conformance/mandates/`: the mandate files the cases name.
- `vocabulary/v0.json`: the vocabulary (SPEC-v0 section 5).
- `data/forbidden-codepoints-v0.json`: the code points of displayed text (SPEC-v0 section 3.1
  item 8).
- `data/timezone-names.json`: the time zone names of one release of the IANA time zone
  database in the form of SPEC-v0 section 4.2 (informative).

The tests read them so that validity and the digest are checked against the specification's
own cases and expected values. The package carries its own copies of the vocabulary and of the
code points (`src/home_mandate_spec/data/`); a test compares them with the files here, byte for
byte. Moving to a later version of the specification means copying the files of that tag, here
and there.
