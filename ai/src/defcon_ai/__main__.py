"""`python -m defcon_ai ...` is the command `defcon ...`.

For where the command itself is not found: after `pip install` on Windows, the folder with the commands is often not on the PATH,
while `py -m defcon_ai doctor` always works.
"""

import sys

from .cli import main

sys.exit(main())
