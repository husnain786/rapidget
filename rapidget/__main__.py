import sys

from .ui.xraise import prefer_x11

prefer_x11()   # must run before GTK loads

from .app import main  # noqa: E402

sys.exit(main())
