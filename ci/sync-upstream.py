"""Mirror upstream's tree to a fork branch without changing the CI controller."""

import argparse
import datetime as dt
import os
import re
import subprocess


def git(*args, input=None):
    return subprocess.run(
        ["git", *args], input=input, text=True, check=True,
        stdout=subprocess.PIPE,
    ).stdout.strip()


def sync(upstream_url, branch="upstream-sync", heartbeat_days=30):
    git("check-ref-format", "refs/heads/" + branch)
    git("fetch", "--no-tags", upstream_url, "refs/heads/main")
    upstream = git("rev-parse", "FETCH_HEAD^{commit}")
    tree = git("rev-parse", upstream + "^{tree}")
    remote_ref = "refs/heads/" + branch
    previous = None
    if git("ls-remote", "--heads", "origin", remote_ref):
        git("fetch", "--no-tags", "origin", remote_ref)
        previous = git("rev-parse", "FETCH_HEAD^{commit}")
        message = git("show", "-s", "--format=%B", previous)
        timestamp = int(git("show", "-s", "--format=%ct", previous))
        age = dt.datetime.now(dt.timezone.utc).timestamp() - timestamp
        recorded = re.search(r"^Upstream-SHA: ([0-9a-f]{40})$", message, re.M)
        if (recorded and recorded[1] == upstream
                and git("rev-parse", previous + "^{tree}") == tree
                and 0 <= age < heartbeat_days * 86400):
            print(f"Upstream unchanged: {upstream}; synchronization push not due.")
            return upstream, False

    # A new commit is created even if upstream has been quiet for 30 days.
    # The tree is identical to upstream; only the mirror branch is updated.
    parents = ["-p", previous] if previous else []
    if previous != upstream:
        parents.extend(["-p", upstream])
    commit = git(
        "-c", "user.name=github-actions[bot]",
        "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
        "commit-tree", tree, *parents,
        input=f"ci: synchronize upstream main\n\nUpstream-SHA: {upstream}\n",
    )
    # No force push: a concurrent update is rejected and retried next poll.
    git("push", "origin", f"{commit}:{remote_ref}")
    print(f"Synchronized {upstream} to {branch} at {commit}.")
    return upstream, True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream-url", default="https://github.com/the-dissidents/subtle.git")
    args = parser.parse_args()
    sha, pushed = sync(args.upstream_url)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            output.write(f"upstream_sha={sha}\npushed={str(pushed).lower()}\n")
