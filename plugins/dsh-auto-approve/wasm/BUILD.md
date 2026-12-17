# wasm/dsh_guard.wasm — how this artifact is built

The WebAssembly judge the plugin can run instead of the pure-JS rules: the
`dsh-guard` crate of the [dsh-rs](https://github.com/jkzero87/dsh-rs) repository
(the Rust port of this plugin's rule tables), compiled to a wasm32 cdylib and
loaded by `lib/wasm-judge.js` when `DSH_AUTO_APPROVE_ENGINE=wasm`.

The JS loader and the JS engine are the reference; this artifact is an
optional engine. Rebuild it only when the Rust port changes.

## Source

- Repository: `dsh-rs`, crate `crates/dsh-guard` (C ABI in `src/wasm.rs`).
- Commit the artifact was built from: dsh-rs `b25a3d4` — "dsh-guard: wasm32
  C-ABI export for the plugin (3b part 1)"
  (https://github.com/jkzero87/dsh-rs/commit/b25a3d4c7587c024da034f2c73349b38aed89c7b).
- The Rust rules must stay 1:1 with `lib/rules.js`; the difftest in
  `crates/dsh-guard/src/bin/difftest.rs` checks that against this plugin's
  JS judge before a new artifact is shipped.

## Build

From the `dsh-rs` repository root (requires the `wasm32-unknown-unknown`
target: `rustup target add wasm32-unknown-unknown`):

```sh
cargo build -p dsh-guard --release --target wasm32-unknown-unknown
```

Then copy the artifact here:

```sh
cp target/wasm32-unknown-unknown/release/dsh_guard.wasm \
   plugins/dsh-auto-approve/wasm/dsh_guard.wasm
```

Build settings that are part of the recipe (already committed in `dsh-rs`):

- Top-level `[profile.release]`: `lto = "fat"`, `codegen-units = 1`,
  `strip = true`.
- `.cargo/config.toml` (wasm target only):
  `rustflags = ["-C", "link-arg=--strip-all"]` — drops the linker's
  name/debug sections (~158 KB here); exports and code are unaffected.

## Toolchain the artifact was built with

- rustc / cargo 1.95.0, edition 2024.
- node v24.24.0 (the loader only needs `WebAssembly`, `fs`, `os`, `path`,
  `url` — all stable).

## Size note

The artifact is ~1.4 MB: two regex engines (`regex` + `fancy-regex`) and
their Unicode tables dominate; it is well above any 500 KB target. See the
task report for the levers tried. The module reads no environment and touches
no filesystem — `homeDir` is passed in per request by the JS loader.
---

# wasm/dsh_guard_fast.wasm — the fast-judge artifact (piece 3d)

A second artifact from the same crate: the Rust-shaped fast judge
(`src/fast/`) behind a thin pointer/u32 ABI (`dsh_guard_judge_fast_raw` in
`src/wasm.rs`), loaded by `lib/wasm-fast-judge.js` when
`DSH_AUTO_APPROVE_ENGINE=wasm-fast`.

- Same build command and settings as `dsh_guard.wasm` above; the artifact is
  ~1.16 MB (the fast judge pulls fewer regex engines than the literal path).
- Commit the artifact was built from: dsh-rs `fc58989` — "dsh-guard: thin
  wasm ABI for the fast judge (3d part 1)"
  (https://github.com/jkzero87/dsh-rs/commit/fc5898931941cf59d06668a50a36f748afd673bc).
- Boundary: the five input strings go in as raw pointers into a JS-owned
  scratch buffer; one u32 comes back (RuleId u16 + allow bit; `0xffffffff` =
  error sentinel). `dsh_guard_rule_names()` hands the 28-name table over once
  at load. No JSON crosses the boundary; `lib/wasm-fast-judge.js` keeps the
  `target` field in JS with the same raw-text field scan the Rust judge uses.
- Test-only override: `DSH_AUTO_APPROVE_WASM_FAST_PATH` (see
  test/wasm-fast-fallback.test.js). Production never sets it.
