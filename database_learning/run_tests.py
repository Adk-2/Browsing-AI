"""Explicit real-local-database opt-in; configuration failure is an error, not a skip."""

import os
import sys
import unittest

from dotenv import load_dotenv


def main():
    load_dotenv(".local/database.env", override=False)
    os.environ["BROWSING_AI_RUN_DB_INTEGRATION"] = "1"
    suite = unittest.defaultTestLoader.discover("tests")
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(not result.wasSuccessful())


if __name__ == "__main__":
    main()
