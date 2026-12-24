"""Exit 1, listing what is wrong, unless this Python has what a requirements file asks for."""

import sys
from importlib.metadata import PackageNotFoundError, version

from pip._vendor.packaging.requirements import Requirement

problems = []
for line in open(sys.argv[1]):
    line = line.split("#")[0].strip()
    if not line:
        continue
    requirement = Requirement(line)
    try:
        installed = version(requirement.name)
    except PackageNotFoundError:
        problems.append(f"{requirement} is not installed")
        continue
    if not requirement.specifier.contains(installed, prereleases=True):
        problems.append(f"{requirement} is needed, but {installed} is installed")

for problem in problems:
    print(f"  {problem}")
sys.exit(1 if problems else 0)
