# Development skills

The project copies live in `.agents/skills/`. Pick the skill for the change being reviewed. For Rust module changes, run Deslop before and after the edit from `admin-rust/`. For React changes use the client-side guidance that applies to Inertia and validate the interaction in the browser.

| Skill | Why it is here | Reviewed source |
| --- | --- | --- |
| [deslop-please](../../.agents/skills/deslop-please/SKILL.md) | Compare module boundaries against the baseline. | Project-authored instructions for the [0.2.0 CLI](https://github.com/deterministic-machines/deslop-please/releases/tag/v0.2.0). The upstream release ships the analyzer. The workspace supplies the skill and uses the installed CLI and rust-analyzer. |
| [rust-best-practices](../../.agents/skills/rust-best-practices/SKILL.md) | Ownership, errors, tests and Rust review. | [Apollo skills v1.4.12](https://github.com/apollographql/skills/tree/02e1fc572a830921a7109d34b566289d05117389/skills/rust-best-practices), skill 1.1.2, MIT. |
| [impeccable](../../.agents/skills/impeccable/SKILL.md) | Review real screens, visual hierarchy, focus and narrow viewports. | [Skill 4.13.6](https://github.com/pbakaus/impeccable/releases/tag/skill-v4.13.6), the npm latest channel on 2026-12-10; [engine 0.1.40](https://github.com/pbakaus/impeccable/releases/tag/engine-v0.1.40), Apache-2.0. GitHub marks this skill release as prerelease; npm lists 4.13.7 in its separate beta channel. |
| [vercel-react-best-practices](../../.agents/skills/vercel-react-best-practices/SKILL.md) | Review rendering, asynchronous work and bundle cost. | [Vercel Engineering](https://github.com/vercel-labs/agent-skills/tree/5a37a6329fbad3666c3207392a6a7c0110e92efb/skills/react-best-practices), skill 1.0.0, MIT. |
| [vercel-composition-patterns](../../.agents/skills/vercel-composition-patterns/SKILL.md) | Design small reusable React 19 component APIs across admin screens. | [Vercel Engineering](https://github.com/vercel-labs/agent-skills/tree/5a37a6329fbad3666c3207392a6a7c0110e92efb/skills/composition-patterns), skill 1.0.0, MIT. |

## Installation review, 2026-12-10

Each candidate was downloaded to a separate directory. Apollo and Vercel files were compared against the Git blob IDs in the pinned upstream tree. The official Impeccable universal archive matched SHA-256 `bbb211eb46ec6148ed091a1293596226258c5136ecab3c5215dde194d1d3026f`; its Ed25519 signature was verified using the release key also present in the previous installed release's source. Only its project skill directory was copied.

[Cisco Skill Scanner 2.3.3](https://github.com/cisco-ai-defense/skill-scanner) ran locally with its static and behavioral analyzers. Deslop, Apollo and both Vercel suites returned zero findings. Impeccable returned 32 findings. The high-severity rule flagged a sentence explaining that users can request design work without typing the deprecated craft command. The medium findings concern browser requests and token variable names. Inspecting their call sites showed the local edit bridge, preview data and browser resources used for rendering. The remaining findings concern a diagnostic URL and the license field. Gitleaks found no secrets in the candidate directories.

The macOS ARM64 engine matched the pinned digest `2bb2a957e75bcd359f9ae949e5a47a25144beb05c811c98a409a35a41680088d` and passed a local scan using the 43 [Elastic macOS YARA rule files](https://github.com/elastic/protections-artifacts/tree/7e5ed1dd70919e609e8a48f579406b1ba9f8fe40/yara/rules). Its launcher reported 4.13.6. Other platform executables were outside this binary scan. The Impeccable launcher can fetch its engine and the live editor can read page content and screenshots. Use disposable fixtures for UI review. A later update or a separately installed global plugin needs its own review.

For an update, resolve the release and commit on the author's repository, stage the files outside skill discovery, validate the archive or individual blobs, rerun the local scans, and inspect changed instructions and execution or network paths. Compare the installed file contents and executable bits with the reviewed staging tree.
