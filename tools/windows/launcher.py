import sys

if sys.argv[1:2] == ["--check-ytdlp"]:
    from rapidget.ytdlp_update import import_check

    sys.exit(import_check(sys.argv[2:]))

import rapidget.__main__  # noqa: E402, F401
