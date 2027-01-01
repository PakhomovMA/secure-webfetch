"""Reduce local Grype output to the package matches relevant for a release review."""
import json
import sys
from collections import Counter
from pathlib import Path


def summarize(path):
    data = json.loads(path.read_bytes())
    findings = []
    for match in data["matches"]:
        vulnerability, package = match["vulnerability"], match["artifact"]
        findings.append({
            "id": vulnerability["id"], "severity": vulnerability["severity"],
            "package": package["name"], "installed": package["version"],
            "fix_state": vulnerability["fix"]["state"], "fixed_in": vulnerability["fix"]["versions"],
        })
    counts = Counter(item["severity"] for item in findings)
    return {
        "image": data["source"]["target"]["userInput"], "image_id": data["source"]["target"]["imageID"],
        "grype": data["descriptor"]["version"], "database_built": data["descriptor"]["db"]["status"]["built"],
        "counts": dict(sorted(counts.items())), "package_matches": findings,
    }


if __name__ == "__main__":
    print(json.dumps([summarize(Path(path)) for path in sys.argv[1:]], indent=2))
