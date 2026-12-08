# proof-scripts

This directory contains scripts that prove the operation of various components of eve-argus during development. Because they are not necessarily up to date with the current code, do not assume that they represent the current direction of efforts. Proof-scritps may or may not be uodated after project code refactors.

The python scripts are expected to be run with `uv run` from the project root directory, so that the dev env settings are used.

The proof-scripts directory has the following common-use subdirectories:

- tests - Any tests that directly relate to proof-scripts. proof script tests should not go in the project tests directory, because proof scripts are used for development, and might be erased or changed.
- logging - Log files related to proof scripts.
- proof-output - a directory that can be used for proof-script output. sub directories are used to separate the output of the various scripts.
- docs - Any generated docs, plans, or expanded explainations for proof scripts can be placed here.
