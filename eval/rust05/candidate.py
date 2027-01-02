"""Replace only the article extraction call in the unmodified runtime parser."""

import subprocess
import sys
import types
from runpy import run_path
from sys import argv

EXTRACT = "/opt/dmz/dmz/extract.py"
BINARIES = {
    "rs-trafilatura": "/experiment/bin/rs_trafilatura",
    "trafilatura": "/experiment/bin/trafilatura",
    "structured": "/experiment/bin/trafilatura",
}


def main():
    key = argv.pop(1)
    command = [BINARIES[key]]
    if key == "structured":
        command.append("--structured")
    module = types.ModuleType("trafilatura")

    def article(tree, **kwargs):
        from lxml import etree

        assert kwargs == {
            "output_format": "txt",
            "include_links": False,
            "include_images": False,
            "include_comments": False,
            "include_tables": True,
        }
        prepared = etree.tostring(tree, method="html", encoding="utf-8")
        result = subprocess.run(command, input=prepared, stdout=subprocess.PIPE, check=True)
        return result.stdout.decode("utf-8")

    module.extract = article
    sys.modules["trafilatura"] = module
    run_path(EXTRACT, run_name="__main__")


if __name__ == "__main__":
    main()
