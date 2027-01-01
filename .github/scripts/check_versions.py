"""Fails when a README or YAML file has another version than versions.yaml."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NUMBER = r"v?(\d+\.\d+(?:\.\d+)?)"

# Where the versions are, in the text, the commands and the links
PATTERNS = {
    "istio": [rf"\bIstio {NUMBER}", rf"Istio\.Istio --version {NUMBER}", rf"ISTIO_VERSION={NUMBER}", rf"\bistio-{NUMBER}", rf"istio/tree/{NUMBER}", rf"istio/proxyv2:{NUMBER}"],
    "kubernetes": [rf"\bKubernetes {NUMBER}", rf"kindest/node:{NUMBER}"],
    "kind": [rf"\bkind {NUMBER}", rf"Kubernetes\.kind --version {NUMBER}", rf"kind/releases/tag/{NUMBER}"],
    "gateway-api": [rf"\bGateway API {NUMBER}", rf"gateway-api/releases/download/{NUMBER}"],
    "docker-desktop": [rf"\bDocker Desktop {NUMBER}"],
}


def main():
    text = (ROOT / "versions.yaml").read_text(encoding="utf-8")
    versions = dict(re.findall(r'^([\w-]+): "([^"]+)"$', text, re.M))
    found, problems = 0, []
    for path in sorted([ROOT / "README.md", *ROOT.glob("istio-*/*.md"), *ROOT.glob("istio-*/*.yaml")]):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            where = f"{path.relative_to(ROOT).as_posix()}:{number}"
            for tool, patterns in PATTERNS.items():
                for version in re.findall("|".join(patterns), line):
                    version = "".join(version)
                    found += 1
                    # "1.32" is right for 1.32.2
                    if not f"{versions[tool]}.".startswith(f"{version}."):
                        problems.append(f"{where}: {tool} {version}, but versions.yaml has {versions[tool]}")
            for version in re.findall(r"\bWe use (\d+\.\d+\.\d+)", line):
                found += 1
                if version not in versions.values():
                    problems.append(f"{where}: {version} isn't in versions.yaml")
    print("\n".join(problems))
    print(f"Checked {found} versions: {len(problems)} different from versions.yaml.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
