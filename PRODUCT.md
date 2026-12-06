# Simulhausen

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Developers integrate a target, register fixtures and checks, and investigate unexpected behavior. QA and business authors edit and publish scenarios using those registrations. Reviewers compare runs and judge decisions. Administrators connect environments, runners, Git sources and identities.

## Product Purpose

Teams exercise AI agents against scenarios and decide whether a change is safe to release. Each attempt captures the interaction and its observable effects.

## Positioning

One declaration works in local pytest, CI and a private runner. A release decision can weigh ordinary scenarios equally while blocking on the first failure of a critical scenario.

## Operating Context

The self-hosted web admin uses Laravel Rust, Inertia.js and Flux for React. Assets and fonts ship in the application image. Developers also run Git-based scenarios through pytest without an account.

## Evidence on Hand

The duplicate-refund control in examples/refund-once.toml has two identical acknowledgments and a database check that distinguishes one transaction from two. See docs/design/acceptance.md for the runnable controls.

## Product Principles

- Trace a verdict to one attempt, its criterion and the state that justified it.
- Regrading reads saved evidence. Repeating executes against the same starting data. A new attempt can generate new data.
- Preserve project roles and the provenance of each scenario revision.
- Name product failure, missing observations and execution progress explicitly. Use the English terminology in GLOSSARY.md.
