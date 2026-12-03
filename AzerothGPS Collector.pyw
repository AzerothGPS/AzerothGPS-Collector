"""Start the AzerothGPS Collector with no console window (run with pythonw), and the .exe's entry.

Two starts load less: `--wait-for-wow` (the small helper that starts the app when WoW Forever starts: waiter.py) and
`--self-test FILE` (the build's check that the app has all its parts: selftest.py).
"""
import sys

if "--wait-for-wow" in sys.argv:
    from collector import waiter
    sys.exit(waiter.main(sys.argv[1:]))
if "--self-test" in sys.argv:
    from collector import selftest
    sys.exit(selftest.main(sys.argv[1:]))

from collector.__main__ import main  # noqa: E402

sys.exit(main())
