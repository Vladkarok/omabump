---
status: accepted
date: 2026-12-06
---

# End-to-end tests run in a disposable lab VM, not in CI

**Context.** The contract tests stub every outside program. They cannot show that the unmodified scripts work with the real pacman, sudo, gpg, makepkg and git, or that the panel loads in the real Omarchy shell.

**Decision.** `tests/e2e/lab` runs the real plugin in a lab VM: a libvirt domain with qemu-img snapshots and passwordless sudo in the guest. Inside the VM, a fake signed `[omarchy]` repo, vendor feed and omarchy-pkgs are served under the real host names. `lab shots` and `lab shell-check` drive the panel on the guest's real desktop. Every run starts from a snapshot, and the VM is shared with other projects under a host lock. Of the lab, only the harness's own unit tests (`lab-harness`) run in `tests/run` and CI. In CI, the live canary covers the real world instead: it runs mise, the feeds and Build now in a bare `archlinux:latest` container.

**Consequences.** Lab runs are started by hand, or weekly from a user timer (`tests/e2e/weekly`), and need the lab host. Run changes to Update, Build now or the panel in the lab before a release, because CI will not. The lab does not cover the vendor, mise and self routes, Switch, or a real password prompt; tests/e2e/README.md lists every gap.
