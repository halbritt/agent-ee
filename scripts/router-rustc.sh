#!/bin/sh
# env!("CARGO_MANIFEST_DIR") is a literal in the upstream bridge locator.
# Rust's source path remapping only affects compiler-generated locations.
# The explicit bridge path and executable-relative search still come first.
set -eu
if [ "${CARGO_PKG_NAME:-}" = kicad-route-engine ]; then
    export CARGO_MANIFEST_DIR=/opt/agent-ee/crates/kicad-route/rust-engine
fi
exec "$@"
