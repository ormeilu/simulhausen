---
name: deslop-please
license: Apache-2.0
description: Check the Rust admin's module structure before and after a change, and review the result against the baseline. Use for Rust implementation, architectural refactoring and code review.
---

# Review the Rust module structure

Run from `admin-rust/`. The tested CLI is [deslop-please 0.2.0](https://github.com/deterministic-machines/deslop-please/releases/tag/v0.2.0). Verify the local prerequisites with `deslop-please --version` and `rust-analyzer --version`. The analyzer indexes the crate through Cargo, including its build scripts.

1. Before editing, run `deslop-please --lang rust`. If the workspace contains a checked-in `.deslop-please.allow`, pass `--allow .deslop-please.allow` on both runs. Save the findings and exit status outside the source tree.
2. Trace the offending dependencies to their callers. For cycles, place the shared operation where both domains can depend on it. For field leaks, look for a meaningful operation the owning type can provide. Review the existing public behavior before moving a boundary.
3. After editing, repeat the same command with the same Cargo features and compare. Exit 0 means clean, 1 means findings and 2 means the analyzer failed. A failed invocation does not establish a baseline. If the change affects the lean configuration, also check with `--no-default-features`.
4. Run the affected tests, formatting and Clippy. Give the controller the before/after module diagram, the findings, and the commands used. Preserve unrelated work and existing allow-list entries.
