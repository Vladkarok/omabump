"""Every command the installer runs as root, one function each.

Nothing else in lib/omabump runs sudo, or makepkg with an option that makes
makepkg run sudo itself: tests/sudo-surface.py holds the package to that,
and docs/sudo-surface.md lists each function here with the guard its
callers keep. A caller passes only paths it has checked as that page says;
these functions check nothing themselves, so that each guard is read in
one place, next to what it guards.

Each runs in the terminal's foreground (procs.fg): sudo may ask for the
password on the terminal, pacman asks before it installs. Each returns the
command's exit status.
"""

import subprocess

from . import procs


def make_staging_dir(staging_dir):
    """The staging directory, root's and 0755, when nothing is there."""
    return procs.fg(["sudo", "install", "-d", "-o", "root", "-g", "root", "-m", "0755", "--", staging_dir])


def make_run_dir(run_dir):
    """This run's own directory in the staging directory; mkdir fails on
    a name that is there."""
    return procs.fg(["sudo", "mkdir", "-m", "0755", "--", run_dir])


def copy_to_stage(src_fd, staged):
    """Root's copy, staged, of what root reads from src_fd: a file this run
    opened as you and checked to be a regular file."""
    return procs.fg(["sudo", "install", "-o", "root", "-g", "root", "-m", "0644", "/dev/stdin", staged],
                    stdin=src_fd)


def pacman_install(staged):
    """pacman -U on the staged copy. pacman asks before it installs."""
    return procs.fg(["sudo", "pacman", "-U", "--", staged])


def unstage(staged):
    """The staged copy, then its run directory once it is empty."""
    return procs.fg(["sudo", "rm", "-f", "-d", "--", staged, _parent(staged)])


def unstage_unattended(staged):
    """unstage, for a run that is ending: never asks for a password."""
    return procs.fg(["sudo", "-n", "rm", "-f", "-d", "--", staged, _parent(staged)],
                    stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def unstage_recorded(staged):
    """unstage, for a copy a stopped run recorded: -k, so that this sudo
    neither uses a cached credential nor caches one of its own."""
    return procs.fg(["sudo", "-k", "rm", "-f", "-d", "--", staged, _parent(staged)])


def remove_orphan_link(link):
    """A link in the bin directory that no package owns."""
    return procs.fg(["sudo", "rm", "-f", "--", link])


def forget():
    """sudo -k: the credential this terminal cached goes; never asks."""
    return procs.fg(["sudo", "-k"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL)


def makepkg_build(config, recipe_dir, env):
    """makepkg -sfC under the configuration the installer wrote: -s has
    makepkg run its PACMAN_AUTH (sudo -k) pacman -S --asdeps for missing
    build dependencies, which pacman asks before it installs."""
    return procs.fg(["makepkg", "--config", config, "-sfC"], env=env, cwd=recipe_dir)


def _parent(path):
    return path.rsplit("/", 1)[0]
